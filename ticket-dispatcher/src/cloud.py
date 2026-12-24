"""Aliyun ECS helpers for one-public-task-per-cloud-worker execution.

The API process keeps credentials and scheduling state locally.  Cloud
instances only run a worker that connects back to Redis and consumes one job.
"""
from __future__ import annotations

import base64
import fcntl
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import shutil
import subprocess
import tarfile
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from .cloud_images import latest_standard_ubuntu_image
from .paths import PUBLIC_TASKS_PATH, ROOT
from .public_state_repository import PublicTaskRepository

log = logging.getLogger("cloud")
_release_retry_lock = threading.Lock()
_release_retry_jobs: set[str] = set()
_package_cache: dict[str, str] = {}
_package_cache_locks = {
    "bhyg": threading.Lock(),
    "biliticket": threading.Lock(),
    "cppticket": threading.Lock(),
}
_worker_source_cache = ""
_worker_source_cache_lock = threading.Lock()
# 下载与阶段上报使用明确的客户端标识，避免默认 urllib 标识被网关误拦。
_WORKER_HTTP_USER_AGENT = "Ticket-Dispatcher-Worker/1.0"


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


@dataclass
class AliyunConfig:
    access_key_id: str
    access_key_secret: str
    region_id: str = "cn-shanghai"
    zone_id: str = "cn-shanghai-l"
    instance_type: str = "ecs.c9i.large"
    image_id: str = ""
    biliticket_image_id: str = ""
    biliticket_image_runtime_sha256: str = ""
    cppticket_image_id: str = ""
    cppticket_image_runtime_sha256: str = ""
    cppticket_image_blocker_sha256: str = ""
    v_switch_id: str = "vsw-uf6xq2xkqmrc9ahqhiquw"
    security_group_id: str = "sg-uf6hubbhmbyxto8kjqy2"
    key_pair_name: str = "test"
    internet_bandwidth_out: int = 100
    system_disk_category: str = "cloud_essd"
    system_disk_size: int = 20
    spot_strategy: str = "NoSpot"
    spot_duration: int = 1
    redis_host: str = "101.33.78.216"
    redis_port: int = 6379
    redis_password: str = ""
    repo_url: str = ""
    repo_ref: str = ""
    bootstrap_url: str = ""
    worker_boot_timeout: int = 300
    configuration_id: str = ""

    @classmethod
    def from_env(cls, *, use_saved: bool = True) -> "AliyunConfig":
        config = cls(
            access_key_id=_env("ALIYUN_ACCESS_KEY_ID"),
            access_key_secret=_env("ALIYUN_ACCESS_KEY_SECRET"),
            region_id=_env("ALIYUN_REGION_ID", "cn-shanghai"),
            zone_id=_env("ALIYUN_ZONE_ID", "cn-shanghai-l"),
            instance_type=_env("ALIYUN_INSTANCE_TYPE", "ecs.c9i.large"),
            image_id=_env("ALIYUN_IMAGE_ID"),
            biliticket_image_id=_env("ALIYUN_IMAGE_ID_BILITICKET"),
            biliticket_image_runtime_sha256=_env("BILITICKET_IMAGE_RUNTIME_SHA256"),
            cppticket_image_id=_env("ALIYUN_IMAGE_ID_CPPTICKET"),
            cppticket_image_runtime_sha256=_env("CPPTICKET_IMAGE_RUNTIME_SHA256"),
            cppticket_image_blocker_sha256=_env("CPPTICKET_IMAGE_BLOCKER_SHA256"),
            v_switch_id=_env("ALIYUN_VSWITCH_ID", "vsw-uf6xq2xkqmrc9ahqhiquw"),
            security_group_id=_env("ALIYUN_SECURITY_GROUP_ID", "sg-uf6hubbhmbyxto8kjqy2"),
            key_pair_name=_env("ALIYUN_KEY_PAIR_NAME", "test"),
            internet_bandwidth_out=int(_env("ALIYUN_BANDWIDTH_OUT", "100")),
            system_disk_category=_env("ALIYUN_SYSTEM_DISK_CATEGORY", "cloud_essd"),
            system_disk_size=int(_env("ALIYUN_SYSTEM_DISK_SIZE", "20")),
            spot_strategy=_env("ALIYUN_SPOT_STRATEGY", "NoSpot"),
            spot_duration=int(_env("ALIYUN_SPOT_DURATION", "1")),
            redis_host=_env("CLOUD_REDIS_HOST", _env("REDIS_HOST", "101.33.78.216")),
            redis_port=int(_env("CLOUD_REDIS_PORT", _env("REDIS_PORT", "6379"))),
            redis_password=_env("CLOUD_REDIS_PASSWORD", _env("REDIS_PASSWORD")),
            repo_url=_env("CLOUD_REPO_URL"),
            repo_ref=_env("CLOUD_REPO_REF"),
            bootstrap_url=_env("CLOUD_BOOTSTRAP_URL"),
            worker_boot_timeout=int(_env("CLOUD_WORKER_BOOT_TIMEOUT", "300")),
        )
        if use_saved:
            from .cloud_settings import CloudSettingsRepository
            return CloudSettingsRepository().current(config)
        return config

    def validate_for_create(self, program: str = "bhyg") -> None:
        program = _worker_program(program)
        missing = []
        if not self.access_key_id:
            missing.append("ALIYUN_ACCESS_KEY_ID")
        if not self.access_key_secret:
            missing.append("ALIYUN_ACCESS_KEY_SECRET")
        uses_preloaded_biliticket = program == "biliticket" and bool(self.biliticket_image_id)
        uses_preloaded_cppticket = program == "cppticket" and bool(self.cppticket_image_id)
        if (uses_preloaded_biliticket or uses_preloaded_cppticket) and not self.bootstrap_url:
            missing.append("CLOUD_BOOTSTRAP_URL")
        elif not uses_preloaded_biliticket and not self.repo_url and not self.bootstrap_url:
            missing.append("CLOUD_REPO_URL 或 CLOUD_BOOTSTRAP_URL")
        if not self.redis_host:
            missing.append("CLOUD_REDIS_HOST/REDIS_HOST")
        if missing:
            raise RuntimeError("缺少云抢票配置：" + ", ".join(missing))
        if self.spot_strategy not in {"NoSpot", "SpotAsPriceGo", "SpotWithPriceLimit"}:
            raise RuntimeError(
                "ALIYUN_SPOT_STRATEGY 仅支持 NoSpot、SpotAsPriceGo、SpotWithPriceLimit"
            )
        if self.spot_strategy != "NoSpot" and self.spot_duration != 1:
            raise RuntimeError("抢占式实例的 ALIYUN_SPOT_DURATION 当前必须为 1")

    def spot_params(self) -> dict[str, Any]:
        params: dict[str, Any] = {"SpotStrategy": self.spot_strategy}
        if self.spot_strategy != "NoSpot":
            params["SpotDuration"] = self.spot_duration
        return params


class AliyunApiError(RuntimeError):
    """保留阿里云错误代码与 HTTP 状态，供上层决定是否安全重试。"""

    def __init__(
        self,
        action: str,
        code: str | int,
        message: str,
        *,
        status_code: int = 0,
    ):
        self.action = str(action)
        self.code = str(code)
        self.message = str(message)
        self.status_code = int(status_code or 0)
        super().__init__(f"阿里云 ECS API {action} 失败：{code} {message}")


class AliyunEcsClient:
    endpoint = "https://ecs.aliyuncs.com/"
    version = "2014-05-26"

    def __init__(self, config: AliyunConfig | None = None, timeout: float = 30.0):
        self.config = config or AliyunConfig.from_env()
        self.timeout = timeout
        self._uses_saved_settings = config is None or bool(self.config.configuration_id)

    def _instance_client(self, instance_id: str):
        """已创建实例使用原配置，避免调整默认账号或地域后失去管理能力。"""
        if not self._uses_saved_settings:
            return self
        from .cloud_settings import CloudSettingsRepository
        original = CloudSettingsRepository().for_instance(instance_id)
        if original is None or original.configuration_id == self.config.configuration_id:
            return self
        return AliyunEcsClient(original, timeout=self.timeout)

    @staticmethod
    def _percent_encode(value: Any) -> str:
        return quote(str(value), safe="").replace("+", "%20").replace("*", "%2A").replace("%7E", "~")

    def _signed_params(self, action: str, params: dict[str, Any]) -> dict[str, Any]:
        cfg = self.config
        all_params: dict[str, Any] = {
            "Action": action,
            "Version": self.version,
            "Format": "JSON",
            "AccessKeyId": cfg.access_key_id,
            "SignatureMethod": "HMAC-SHA1",
            "SignatureVersion": "1.0",
            "SignatureNonce": str(uuid.uuid4()),
            "Timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            **{k: v for k, v in params.items() if v is not None and v != ""},
        }
        canonical = "&".join(
            f"{self._percent_encode(k)}={self._percent_encode(all_params[k])}"
            for k in sorted(all_params)
        )
        string_to_sign = "GET&%2F&" + self._percent_encode(canonical)
        digest = hmac.new(
            (cfg.access_key_secret + "&").encode("utf-8"),
            string_to_sign.encode("utf-8"),
            hashlib.sha1,
        ).digest()
        all_params["Signature"] = base64.b64encode(digest).decode("ascii")
        return all_params

    def request(self, action: str, params: dict[str, Any]) -> dict[str, Any]:
        signed = self._signed_params(action, params)
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.get(self.endpoint, params=signed)
        try:
            data = resp.json()
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"阿里云 ECS API 返回非 JSON：HTTP {resp.status_code}") from exc
        if resp.status_code >= 400 or "Code" in data:
            code = data.get("Code") or resp.status_code
            msg = data.get("Message") or data.get("Recommend") or resp.text[:500]
            raise AliyunApiError(
                action,
                code,
                msg,
                status_code=resp.status_code,
            )
        return data

    def resolve_image_id(self, program: str = "bhyg") -> str:
        program = _worker_program(program)
        if program == "biliticket" and self.config.biliticket_image_id:
            return self.config.biliticket_image_id
        if program == "cppticket" and self.config.cppticket_image_id:
            return self.config.cppticket_image_id
        if self.config.image_id:
            return self.config.image_id
        return self.resolve_public_image_id()

    def resolve_public_image_id(self) -> str:
        """只查询系统公共镜像，供新账号冷启动和制镜使用。"""
        data = self.request("DescribeImages", {
            "RegionId": self.config.region_id,
            "ImageOwnerAlias": "system",
            "OSType": "linux",
            "Architecture": "x86_64",
            "PageSize": 100,
        })
        images = ((data.get("Images") or {}).get("Image") or [])
        image = latest_standard_ubuntu_image(images)
        if image is None:
            raise RuntimeError("没有查询到 Ubuntu 24.04 公共镜像，请设置 ALIYUN_IMAGE_ID")
        return str(image["ImageId"])

    def run_worker_instance(
        self,
        *,
        task_id: str,
        worker_id: str,
        program: str = "bhyg",
    ) -> dict[str, Any]:
        cfg = self.config
        program = _worker_program(program)
        cfg.validate_for_create(program)
        image_id = self.resolve_image_id(program)
        bootstrap_mode = (
            "image"
            if (
                (program == "biliticket" and bool(cfg.biliticket_image_id))
                or (program == "cppticket" and bool(cfg.cppticket_image_id))
            )
            else ("package" if cfg.bootstrap_url else "repository")
        )
        name = _ecs_name(task_id)
        client_token = hashlib.sha256(
            f"ticket-dispatcher:{task_id}:{worker_id}".encode("utf-8")
        ).hexdigest()
        user_data = base64.b64encode(
            _worker_bootstrap_script(cfg, worker_id, program).encode("utf-8")
        ).decode("ascii")
        data = self.request("RunInstances", {
            "RegionId": cfg.region_id,
            "ZoneId": cfg.zone_id,
            "ImageId": image_id,
            "InstanceType": cfg.instance_type,
            "SecurityGroupId": cfg.security_group_id,
            "VSwitchId": cfg.v_switch_id,
            "InstanceChargeType": "PostPaid",
            "Amount": 1,
            "MinAmount": 1,
            "IoOptimized": "optimized",
            "SystemDisk.Category": cfg.system_disk_category,
            "SystemDisk.Size": cfg.system_disk_size,
            "SystemDisk.DeleteWithInstance": "true",
            "InternetChargeType": "PayByTraffic",
            "InternetMaxBandwidthOut": cfg.internet_bandwidth_out,
            **cfg.spot_params(),
            "KeyPairName": cfg.key_pair_name,
            "HostName": name,
            "InstanceName": name,
            "UserData": user_data,
            "Tag.1.Key": "ticket-task-id",
            "Tag.1.Value": task_id,
            "Tag.2.Key": "ticket-worker-id",
            "Tag.2.Value": worker_id,
            "ClientToken": client_token,
        })
        instance_ids = ((data.get("InstanceIdSets") or {}).get("InstanceIdSet") or [])
        if not instance_ids:
            raise RuntimeError(f"阿里云未返回 InstanceId：{data}")
        if cfg.configuration_id:
            from .cloud_settings import CloudSettingsRepository
            try:
                CloudSettingsRepository().bind_instance(str(instance_ids[0]), cfg)
            except Exception:
                # 不能持久化实例身份时立即回收，避免留下无法管理的付费实例。
                try:
                    self.request("DeleteInstance", {"InstanceId": instance_ids[0], "Force": "true"})
                except Exception:
                    log.exception("服务器配置绑定失败且回收失败: instance=%s", instance_ids[0])
                raise
        return {
            "instance_id": instance_ids[0],
            "image_id": image_id,
            "instance_name": name,
            "region_id": cfg.region_id,
            "zone_id": cfg.zone_id,
            "program": program,
            "bootstrap_mode": bootstrap_mode,
            **({"configuration_id": cfg.configuration_id} if cfg.configuration_id else {}),
        }

    def describe_instance_network(self, instance_id: str) -> dict[str, Any]:
        client = self._instance_client(instance_id)
        if client is not self:
            return client.describe_instance_network(instance_id)
        data = self.request("DescribeInstanceAttribute", {
            "RegionId": self.config.region_id,
            "InstanceId": instance_id,
        })
        public_ips = ((data.get("PublicIpAddress") or {}).get("IpAddress") or [])
        private_ips = (((data.get("VpcAttributes") or {}).get("PrivateIpAddress") or {}).get("IpAddress") or [])
        eip = (data.get("EipAddress") or {}).get("IpAddress") or ""
        return {
            "instance_id": data.get("InstanceId") or instance_id,
            "instance_status": data.get("Status", ""),
            "stopped_mode": data.get("StoppedMode", ""),
            "public_ip": eip or (public_ips[0] if public_ips else ""),
            "private_ip": private_ips[0] if private_ips else "",
            "internet_max_bandwidth_out": data.get("InternetMaxBandwidthOut", 0),
            "internet_max_bandwidth_in": data.get("InternetMaxBandwidthIn", 0),
        }

    def wait_instance_network(self, instance_id: str, timeout: float = 90.0) -> dict[str, Any]:
        deadline = time.time() + max(1.0, timeout)
        last = {}
        while time.time() <= deadline:
            last = self.describe_instance_network(instance_id)
            if last.get("public_ip"):
                return last
            time.sleep(2)
        return last

    def wait_instance_status(
        self,
        instance_id: str,
        expected: set[str],
        timeout: float = 180.0,
    ) -> dict[str, Any]:
        """轮询 ECS 状态，供停止/启动这类异步操作收口。"""
        wanted = {str(value).lower() for value in expected}
        deadline = time.time() + max(1.0, timeout)
        last: dict[str, Any] = {}
        while time.time() <= deadline:
            last = self.describe_instance_network(instance_id)
            if str(last.get("instance_status") or "").lower() in wanted:
                return last
            time.sleep(2)
        return last

    def stop_instance(
        self,
        instance_id: str,
        *,
        economical: bool = True,
        force: bool = False,
    ) -> dict[str, Any]:
        """停止 ECS；默认使用节省停机模式释放计算资源。"""
        if not instance_id:
            return {"skipped": True}
        client = self._instance_client(instance_id)
        if client is not self:
            return client.stop_instance(instance_id, economical=economical, force=force)
        if not self.config.access_key_id or not self.config.access_key_secret:
            raise RuntimeError("缺少 ALIYUN_ACCESS_KEY_ID/ALIYUN_ACCESS_KEY_SECRET，不能停止 ECS")
        return self.request("StopInstance", {
            "RegionId": self.config.region_id,
            "InstanceId": instance_id,
            "ForceStop": str(bool(force)).lower(),
            "StoppedMode": "StopCharging" if economical else "KeepCharging",
        })

    def start_instance(self, instance_id: str) -> dict[str, Any]:
        """启动一台已停止的 ECS 实例。"""
        if not instance_id:
            return {"skipped": True}
        client = self._instance_client(instance_id)
        if client is not self:
            return client.start_instance(instance_id)
        if not self.config.access_key_id or not self.config.access_key_secret:
            raise RuntimeError("缺少 ALIYUN_ACCESS_KEY_ID/ALIYUN_ACCESS_KEY_SECRET，不能启动 ECS")
        return self.request("StartInstance", {
            "RegionId": self.config.region_id,
            "InstanceId": instance_id,
        })

    def delete_instance(self, instance_id: str, *, force: bool = True) -> dict[str, Any]:
        if not instance_id:
            return {"skipped": True}
        client = self._instance_client(instance_id)
        if client is not self:
            return client.delete_instance(instance_id, force=force)
        if not self.config.access_key_id or not self.config.access_key_secret:
            raise RuntimeError("缺少 ALIYUN_ACCESS_KEY_ID/ALIYUN_ACCESS_KEY_SECRET，不能释放 ECS")
        return self.request("DeleteInstance", {"InstanceId": instance_id, "Force": str(bool(force)).lower()})

    def delete_instances(
        self,
        instance_ids: list[str] | tuple[str, ...],
        *,
        force: bool = True,
    ) -> dict[str, Any]:
        """一次请求批量释放 ECS，用于管理端「一键释放」。"""
        unique_ids = list(dict.fromkeys(
            str(instance_id).strip()
            for instance_id in instance_ids
            if str(instance_id).strip()
        ))
        if not unique_ids:
            return {"skipped": True}
        groups: dict[str, tuple[Any, list[str]]] = {}
        for instance_id in unique_ids:
            client = self._instance_client(instance_id)
            key = client.config.configuration_id
            if key not in groups:
                groups[key] = (client, [])
            groups[key][1].append(instance_id)
        if len(groups) > 1 or next(iter(groups.values()))[0] is not self:
            return {"groups": [client.delete_instances(ids, force=force) for client, ids in groups.values()]}
        if not self.config.access_key_id or not self.config.access_key_secret:
            raise RuntimeError("缺少 ALIYUN_ACCESS_KEY_ID/ALIYUN_ACCESS_KEY_SECRET，不能批量释放 ECS")
        client_token = hashlib.sha256(
            ("ticket-dispatcher:delete:" + ",".join(sorted(unique_ids))).encode("utf-8")
        ).hexdigest()
        params: dict[str, Any] = {
            "RegionId": self.config.region_id,
            "Force": str(bool(force)).lower(),
            "ClientToken": client_token,
        }
        for index, instance_id in enumerate(unique_ids, start=1):
            params[f"InstanceId.{index}"] = instance_id
        return self.request("DeleteInstances", params)


def _ecs_name(task_id: str) -> str:
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in task_id)[-32:]
    return f"ticket-{safe or int(time.time())}"


def _sh_single(value: str) -> str:
    return "'" + str(value).replace("'", "'\"'\"'") + "'"


def _valid_ip(ip: str) -> str:
    value = str(ip or "").strip()
    ipaddress.ip_address(value)
    return value


def _ufw_rule(action: str, ip: str, port: int) -> dict[str, Any]:
    ip = _valid_ip(ip)
    if not shutil.which("ufw"):
        return {"ok": False, "skipped": True, "reason": "ufw_not_found", "ip": ip, "port": port}
    cmd = ["ufw"]
    if action == "delete":
        cmd.append("--force")
        cmd.extend(["delete", "allow"])
    else:
        cmd.append("allow")
    cmd.extend(["from", ip, "to", "any", "port", str(int(port)), "proto", "tcp"])
    try:
        # API 与独立 provisioner 共用同一把锁，避免大量 ufw 进程争用 iptables。
        fd = os.open("/run/ticket-dispatcher-ufw.lock", os.O_CREAT | os.O_RDWR, 0o600)
        with os.fdopen(fd) as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=20, check=False)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "ip": ip, "port": port, "error": str(exc)}
    return {
        "ok": result.returncode == 0,
        "ip": ip,
        "port": int(port),
        "returncode": result.returncode,
        "stdout": (result.stdout or "").strip(),
        "stderr": (result.stderr or "").strip(),
    }


def allow_redis_from_ip(ip: str, port: int = 6379) -> dict[str, Any]:
    return _ufw_rule("allow", ip, port)


def delete_redis_firewall_for_ip(ip: str, port: int = 6379) -> dict[str, Any]:
    return _ufw_rule("delete", ip, port)


def _worker_program(value: str) -> str:
    program = str(value or "bhyg").strip().lower()
    if program not in {"bhyg", "biliticket", "cppticket"}:
        raise ValueError(f"不支持的 Worker program: {program}")
    return program


def _pause_worker_auto_updates_script(wait_timeout: int = 300) -> str:
    """一次性抢票实例在启动 Worker 前暂停自动更新，保留手动维护能力。"""
    return f"""# 抢票实例通过更新基础镜像维护，运行期间不自动升级或重启。
install -d -m 0755 /etc/apt/apt.conf.d
cat >/etc/apt/apt.conf.d/99-ticket-worker-no-auto-updates <<'APTCONF'
APT::Periodic::Enable "0";
APT::Periodic::Update-Package-Lists "0";
APT::Periodic::Download-Upgradeable-Packages "0";
APT::Periodic::Unattended-Upgrade "0";
Unattended-Upgrade::Automatic-Reboot "false";
Unattended-Upgrade::Automatic-Reboot-WithUsers "false";
APTCONF
# 只立即停止定时器；禁止新更新，但不强杀已开始的 apt/dpkg 事务。
systemctl mask --now apt-daily.timer apt-daily-upgrade.timer
systemctl mask apt-daily.service apt-daily-upgrade.service
worker_update_wait_deadline=$((SECONDS + {max(1, int(wait_timeout))}))
while :; do
  worker_update_states="$(systemctl show --property=ActiveState --value apt-daily.service apt-daily-upgrade.service)"
  if ! printf '%s\\n' "$worker_update_states" | grep -Eq '^(activating|active|deactivating)$'; then
    break
  fi
  if [ "$SECONDS" -ge "$worker_update_wait_deadline" ]; then
    echo '已有系统自动更新尚未结束，暂不启动抢票 Worker。' >&2
    exit 1
  fi
  sleep 2
done
"""


def _worker_bootstrap_script(
    cfg: AliyunConfig,
    worker_id: str,
    program: str = "bhyg",
) -> str:
    program = _worker_program(program)
    preloaded_biliticket = program == "biliticket" and bool(cfg.biliticket_image_id)
    preloaded_cppticket = program == "cppticket" and bool(cfg.cppticket_image_id)
    if program == "bhyg":
        tool_setup_block = "test -f ../BHYG-main/main.py"
    elif program == "biliticket":
        tool_setup_block = """test -x ../biliticket1.3.1/analysis/reverse-current/linux/bili.bin || \
  chmod 700 ../biliticket1.3.1/analysis/reverse-current/linux/bili.bin"""
    else:
        tool_setup_block = """test -x ../cppticket1.0.9/analysis/reverse-current/linux/cpp.bin || \
  chmod 700 ../cppticket1.0.9/analysis/reverse-current/linux/cpp.bin
test -f ../cppticket1.0.9/analysis/reverse-current/linux/author_domain_block.so"""
    redis_password_line = f"REDIS_PASSWORD={_sh_single(cfg.redis_password)}" if cfg.redis_password else "REDIS_PASSWORD="
    repo_ref_block = ""
    if cfg.repo_ref:
        repo_ref_block = f"\ngit -C /opt/ticket-system fetch --all --tags\ngit -C /opt/ticket-system checkout {_sh_single(cfg.repo_ref)}\n"
    source_block = ""
    if preloaded_biliticket:
        expected_binary_sha = str(cfg.biliticket_image_runtime_sha256 or "").strip()
        checksum_block = ""
        if expected_binary_sha:
            checksum_block = (
                f"grep -Fxq 'binary_sha256={expected_binary_sha}' "
                "/opt/ticket-system/BILITICKET_IMAGE_MANIFEST\n"
            )
        bootstrap_marker = "/public/cloud/bootstrap/"
        if bootstrap_marker not in cfg.bootstrap_url:
            raise ValueError("CLOUD_BOOTSTRAP_URL 不是受支持的云初始化地址")
        source_url = cfg.bootstrap_url.replace(
            bootstrap_marker,
            "/public/cloud/source/",
            1,
        )
        if source_url.endswith(".sh"):
            source_url = source_url[:-3] + ".tar.gz"
        source_block = (
            "test -f /opt/ticket-system/BILITICKET_IMAGE_MANIFEST\n"
            "test -d /opt/ticket-system/worker-deps\n"
            f"{checksum_block}"
            f"python3 - {_sh_single(source_url)} <<'PY'\n"
            "import io\n"
            "import sys\n"
            "import tarfile\n"
            "import urllib.request\n"
            f"request = urllib.request.Request(sys.argv[1], headers={{'User-Agent': {_WORKER_HTTP_USER_AGENT!r}}})\n"
            "with urllib.request.urlopen(request, timeout=30) as response:\n"
            "    payload = response.read()\n"
            "with tarfile.open(fileobj=io.BytesIO(payload), mode='r:gz') as archive:\n"
            "    archive.extractall('/opt/ticket-system')\n"
            "PY\n"
        )
    elif preloaded_cppticket:
        expected_binary_sha = str(cfg.cppticket_image_runtime_sha256 or "").strip()
        expected_blocker_sha = str(cfg.cppticket_image_blocker_sha256 or "").strip()
        checksum_block = ""
        if expected_binary_sha:
            checksum_block += (
                f"grep -Fxq 'binary_sha256={expected_binary_sha}' "
                "/opt/ticket-system/CPPTICKET_IMAGE_MANIFEST\n"
            )
        if expected_blocker_sha:
            checksum_block += (
                f"grep -Fxq 'blocker_sha256={expected_blocker_sha}' "
                "/opt/ticket-system/CPPTICKET_IMAGE_MANIFEST\n"
            )
        bootstrap_marker = "/public/cloud/bootstrap/"
        if bootstrap_marker not in cfg.bootstrap_url:
            raise ValueError("CLOUD_BOOTSTRAP_URL 不是受支持的云初始化地址")
        source_url = cfg.bootstrap_url.replace(
            bootstrap_marker,
            "/public/cloud/source/",
            1,
        )
        if source_url.endswith(".sh"):
            source_url = source_url[:-3] + ".tar.gz"
        source_block = (
            "test -f /opt/ticket-system/CPPTICKET_IMAGE_MANIFEST\n"
            "test -d /opt/ticket-system/worker-deps\n"
            f"{checksum_block}"
            f"python3 - {_sh_single(source_url)} <<'PY'\n"
            "import io\n"
            "import sys\n"
            "import tarfile\n"
            "import urllib.request\n"
            f"request = urllib.request.Request(sys.argv[1], headers={{'User-Agent': {_WORKER_HTTP_USER_AGENT!r}}})\n"
            "with urllib.request.urlopen(request, timeout=30) as response:\n"
            "    payload = response.read()\n"
            "with tarfile.open(fileobj=io.BytesIO(payload), mode='r:gz') as archive:\n"
            "    archive.extractall('/opt/ticket-system')\n"
            "PY\n"
        )
    elif cfg.bootstrap_url:
        separator = "&" if "?" in cfg.bootstrap_url else "?"
        bootstrap_url = (
            f"{cfg.bootstrap_url}{separator}program={quote(program)}"
            f"&worker_id={quote(worker_id)}"
        )
        source_block = f"""python3 - {_sh_single(bootstrap_url)} <<'PY' | bash
import sys
import urllib.request
request = urllib.request.Request(sys.argv[1], headers={{"User-Agent": {_WORKER_HTTP_USER_AGENT!r}}})
with urllib.request.urlopen(request, timeout=30) as response:
    sys.stdout.buffer.write(response.read())
PY
"""
    else:
        source_block = (
            "export DEBIAN_FRONTEND=noninteractive\n"
            "apt-get update\n"
            "apt-get install -y git ca-certificates python3 python3-venv python3-pip\n"
            "if [ ! -d /opt/ticket-system/.git ]; then\n"
            f"  git clone {_sh_single(cfg.repo_url)} /opt/ticket-system\n"
            "fi\n"
            f"{repo_ref_block}"
            "cd /opt/ticket-system/ticket-dispatcher\n"
            "python3 -m venv .venv\n"
            ".venv/bin/pip install -r requirements.txt\n"
        )
    online_bhyg_dependencies = ""
    if program == "bhyg" and cfg.bootstrap_url:
        online_bhyg_dependencies = (
            "cd /opt/ticket-system/ticket-dispatcher\n"
            "python3 -m venv .venv\n"
            ".venv/bin/pip install --upgrade pip\n"
            ".venv/bin/pip install -r requirements.txt\n"
            "if [ -f ../BHYG-main/requirements.txt ]; then\n"
            "  .venv/bin/pip install -r ../BHYG-main/requirements.txt || true\n"
            "fi\n"
        )
    python_path = (
        "/opt/ticket-system/ticket-dispatcher/.venv/bin/python"
        if program == "bhyg"
        else "/usr/bin/python3"
    )
    return f"""#!/usr/bin/env bash
set -euxo pipefail
{_pause_worker_auto_updates_script(cfg.worker_boot_timeout)}
mkdir -p /opt
{source_block}
{online_bhyg_dependencies}
cd /opt/ticket-system/ticket-dispatcher
{tool_setup_block}
mkdir -p /etc/ticket-dispatcher
cat >/etc/ticket-dispatcher/worker.env <<'EOF'
WORKER_ID={worker_id}
WORKER_PROGRAM={program}
MAX_SLOTS=1
REDIS_HOST={cfg.redis_host}
REDIS_PORT={cfg.redis_port}
{redis_password_line}
BHYG_ROOT=/opt/ticket-system/BHYG-main
BILITICKET_BINARY=/opt/ticket-system/biliticket1.3.1/analysis/reverse-current/linux/bili.bin
CPPTICKET_BINARY=/opt/ticket-system/cppticket1.0.9/analysis/reverse-current/linux/cpp.bin
CPPTICKET_PRIVACY_BLOCKER=/opt/ticket-system/cppticket1.0.9/analysis/reverse-current/linux/author_domain_block.so
PYTHONPATH=/opt/ticket-system/worker-deps
EOF
PUBLIC_IP="$(python3 - <<'PY'
import urllib.request
for url in (
    "http://100.100.100.200/latest/meta-data/eipv4",
    "http://100.100.100.200/latest/meta-data/public-ipv4",
):
    try:
        with urllib.request.urlopen(url, timeout=2) as response:
            print(response.read().decode().strip())
        break
    except Exception:
        pass
PY
)"
printf 'PUBLIC_IP=%s\n' "$PUBLIC_IP" >>/etc/ticket-dispatcher/worker.env
chmod 600 /etc/ticket-dispatcher/worker.env
cat >/etc/systemd/system/ticket-worker.service <<'EOF'
[Unit]
Description=ticket-dispatcher cloud worker
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
EnvironmentFile=/etc/ticket-dispatcher/worker.env
WorkingDirectory=/opt/ticket-system/ticket-dispatcher
ExecStart={python_path} main.py worker
Restart=always
RestartSec=3
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable ticket-worker
systemctl restart ticket-worker
"""


def package_token() -> str:
    return _env("CLOUD_PACKAGE_TOKEN")


def require_package_token(token: str) -> None:
    expected = package_token()
    if not expected or not token or not hmac.compare_digest(token, expected):
        raise PermissionError("invalid cloud package token")


def _package_download_block(
    archive_url: str,
    archive_path: str,
    parallel_parts: int,
) -> str:
    parallel_parts = max(1, min(int(parallel_parts), 16))
    if parallel_parts == 1:
        return f"""python3 - {_sh_single(archive_url)} {_sh_single(archive_path)} <<'PY'
import sys
import time
import urllib.request
request = urllib.request.Request(sys.argv[1], headers={{"User-Agent": {_WORKER_HTTP_USER_AGENT!r}}})
last_error = None
for attempt in range(3):
    try:
        with urllib.request.urlopen(request, timeout=180) as response, open(sys.argv[2], "wb") as output:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                output.write(chunk)
        break
    except Exception as exc:
        last_error = exc
        if attempt == 2:
            raise
        time.sleep(2)
PY"""

    return f"""python3 - {_sh_single(archive_url)} {_sh_single(archive_path)} {parallel_parts} <<'PY'
import concurrent.futures
import os
import re
import sys
import time
import urllib.request

url, destination, requested_parts = sys.argv[1], sys.argv[2], int(sys.argv[3])
headers = {{"User-Agent": {_WORKER_HTTP_USER_AGENT!r}}}

def download_single():
    last_error = None
    for attempt in range(3):
        try:
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=180) as response, open(destination, "wb") as output:
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    output.write(chunk)
            return
        except Exception as exc:
            last_error = exc
            if attempt == 2:
                raise
            time.sleep(2)

probe = urllib.request.Request(url, headers={{**headers, "Range": "bytes=0-0"}})
try:
    with urllib.request.urlopen(probe, timeout=180) as response:
        content_range = response.headers.get("Content-Range", "")
        match = re.fullmatch(r"bytes 0-0/(\\d+)", content_range)
        if response.status != 206 or not match:
            raise ValueError("range requests are not supported")
        total_size = int(match.group(1))
except Exception:
    download_single()
    raise SystemExit(0)

part_count = max(1, min(requested_parts, total_size))
part_size = (total_size + part_count - 1) // part_count
ranges = []
for index in range(part_count):
    start = index * part_size
    end = min(total_size - 1, start + part_size - 1)
    if start <= end:
        ranges.append((index, start, end))

def download_part(part):
    index, start, end = part
    part_path = f"{{destination}}.part{{index:02d}}"
    expected_size = end - start + 1
    last_error = None
    for attempt in range(3):
        try:
            request = urllib.request.Request(
                url,
                headers={{**headers, "Range": f"bytes={{start}}-{{end}}"}},
            )
            with urllib.request.urlopen(request, timeout=180) as response, open(part_path, "wb") as output:
                if response.status != 206:
                    raise RuntimeError(f"part {{index}} returned HTTP {{response.status}}")
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    output.write(chunk)
            actual_size = os.path.getsize(part_path)
            if actual_size != expected_size:
                raise RuntimeError(
                    f"part {{index}} size mismatch: expected {{expected_size}}, got {{actual_size}}"
                )
            return part_path
        except Exception as exc:
            last_error = exc
            try:
                os.unlink(part_path)
            except FileNotFoundError:
                pass
            if attempt == 2:
                raise
            time.sleep(2)

part_paths = []
try:
    with concurrent.futures.ThreadPoolExecutor(max_workers=part_count) as executor:
        part_paths = list(executor.map(download_part, ranges))
    with open(destination, "wb") as output:
        for part_path in part_paths:
            with open(part_path, "rb") as source:
                while True:
                    chunk = source.read(1024 * 1024)
                    if not chunk:
                        break
                    output.write(chunk)
    actual_size = os.path.getsize(destination)
    if actual_size != total_size:
        raise RuntimeError(
            f"archive size mismatch: expected {{total_size}}, got {{actual_size}}"
        )
finally:
    for index in range(part_count):
        try:
            os.unlink(f"{{destination}}.part{{index:02d}}")
        except FileNotFoundError:
            pass
PY"""


def local_bootstrap_script(
    token: str,
    base_url: str,
    program: str = "bhyg",
    worker_id: str = "",
    parallel_parts: int = 1,
) -> str:
    program = _worker_program(program)
    archive_extension = "tar.xz" if program in {"biliticket", "cppticket"} else "tar.gz"
    archive_url = (
        base_url.rstrip("/")
        + f"/public/cloud/package/{token}.{archive_extension}?program={quote(program)}"
    )
    archive_path = f"/tmp/ticket-system.{archive_extension}"
    report_url = (
        base_url.rstrip("/")
        + f"/public/cloud/report/{token}"
        + f"?program={quote(program)}&worker_id={quote(worker_id)}"
    )
    system_dependencies = ""
    worker_dependencies_check = "test -d /opt/ticket-system/worker-deps\n"
    if program == "bhyg":
        system_dependencies = """export DEBIAN_FRONTEND=noninteractive
report_stage system_dependencies_started
apt-get update
apt-get install -y curl ca-certificates tar python3 python3-venv python3-pip
report_stage system_dependencies_ready
"""
        worker_dependencies_check = ""
    download_block = _package_download_block(
        archive_url,
        archive_path,
        parallel_parts if program in {"biliticket", "cppticket"} else 1,
    )
    return f"""#!/usr/bin/env bash
set -euxo pipefail
REPORT_URL={_sh_single(report_url)}
report_stage() {{
  python3 - "$REPORT_URL" "$1" <<'PY' || true
import sys
import urllib.parse
import urllib.request
url = sys.argv[1] + "&stage=" + urllib.parse.quote(sys.argv[2])
request = urllib.request.Request(url, headers={{"User-Agent": {_WORKER_HTTP_USER_AGENT!r}}})
with urllib.request.urlopen(request, timeout=5):
    pass
PY
}}
trap 'code=$?; report_stage "bootstrap_exit_${{code}}"' EXIT
report_stage bootstrap_started
{system_dependencies}
rm -rf /opt/ticket-system
mkdir -p /opt/ticket-system
report_stage package_download_started
{download_block}
report_stage package_downloaded
python3 - {_sh_single(archive_path)} /opt/ticket-system <<'PY'
import sys
import tarfile
with tarfile.open(sys.argv[1], "r:*") as archive:
    archive.extractall(sys.argv[2])
PY
{worker_dependencies_check}
rm -f {_sh_single(archive_path)}
report_stage package_unpacked
"""


_COMMON_WORKER_DISTRIBUTIONS = (
    "pydantic",
    "redis",
    "PyYAML",
)
_BHYG_WORKER_DISTRIBUTIONS = (
    "httpx",
    "loguru",
    "prompt-toolkit",
    "qrcode",
    "questionary",
    "cryptography",
    "pillow",
    "notify-py",
    "pycryptodome",
    "playsound3",
    "py-machineid",
)
_BILITICKET_DUPLICATE_EXECUTABLES = {
    "bili-no-anti-hook.bin",
}
_BILITICKET_CLOUD_ONLY_FILES = {"README.md"}


def _normalise_distribution_name(value: str) -> str:
    return str(value or "").lower().replace("-", "_").replace(".", "_")


def _worker_site_packages() -> Path:
    candidates = sorted(Path(ROOT, ".venv", "lib").glob("python*/site-packages"))
    if not candidates:
        raise RuntimeError("缺少 ticket-dispatcher/.venv，不能构建云 worker 离线依赖包")
    return candidates[-1].resolve()


def _worker_distributions(program: str) -> tuple[Path, list[Any]]:
    """Resolve the runtime wheels and their transitive dependencies."""
    from importlib import metadata

    from packaging.requirements import Requirement

    site_packages = _worker_site_packages()
    available = {
        _normalise_distribution_name(dist.metadata.get("Name") or ""): dist
        for dist in metadata.distributions(path=[str(site_packages)])
    }
    pending = list(_COMMON_WORKER_DISTRIBUTIONS)
    if program == "bhyg":
        pending.extend(_BHYG_WORKER_DISTRIBUTIONS)
    resolved: dict[str, Any] = {}
    while pending:
        requested = pending.pop()
        key = _normalise_distribution_name(requested)
        if key in resolved:
            continue
        dist = available.get(key)
        if dist is None:
            raise RuntimeError(f"云 worker 离线依赖缺失: {requested}")
        resolved[key] = dist
        for requirement_text in dist.requires or ():
            requirement = Requirement(requirement_text)
            if requirement.marker and not requirement.marker.evaluate():
                continue
            dependency_key = _normalise_distribution_name(requirement.name)
            if dependency_key not in resolved:
                pending.append(requirement.name)
    return site_packages, [resolved[key] for key in sorted(resolved)]


def _add_worker_dependencies(tar: tarfile.TarFile, program: str) -> None:
    site_packages, distributions = _worker_distributions(program)
    added: set[str] = set()
    for dist in distributions:
        for item in dist.files or ():
            source = Path(dist.locate_file(item)).resolve()
            try:
                relative = source.relative_to(site_packages)
            except ValueError:
                continue
            arcname = str(Path("worker-deps", relative))
            if arcname in added or not source.exists():
                continue
            added.add(arcname)
            tar.add(source, arcname=arcname, recursive=False)


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_biliticket_cloud_runtime(root: str | None = None) -> dict[str, Any]:
    """Prove the cloud runtime matches the original, except duplicate binaries."""
    system_root = Path(root or os.path.abspath(os.path.join(ROOT, "..")))
    original = system_root / "biliticket1.3.1" / "analysis" / "reverse-current" / "linux"
    cloud = system_root / "biliticket1.3.1" / "analysis" / "reverse-current" / "linux-cloud"
    if not original.is_dir() or not cloud.is_dir():
        raise RuntimeError("Biliticket 原始或云端运行目录不存在")

    original_files = {
        str(path.relative_to(original)): path
        for path in original.rglob("*")
        if path.is_file() and path.name not in _BILITICKET_DUPLICATE_EXECUTABLES
    }
    cloud_files = {
        str(path.relative_to(cloud)): path
        for path in cloud.rglob("*")
        if path.is_file() and str(path.relative_to(cloud)) not in _BILITICKET_CLOUD_ONLY_FILES
    }
    missing = sorted(set(original_files) - set(cloud_files))
    unexpected = sorted(set(cloud_files) - set(original_files))
    if missing or unexpected:
        raise RuntimeError(
            f"Biliticket 云端运行目录文件不一致: missing={missing}, unexpected={unexpected}"
        )

    content_mismatch = []
    mode_mismatch = []
    for relative in sorted(original_files):
        source = original_files[relative]
        target = cloud_files[relative]
        if source.stat().st_size != target.stat().st_size or _file_sha256(source) != _file_sha256(target):
            content_mismatch.append(relative)
        if (source.stat().st_mode & 0o777) != (target.stat().st_mode & 0o777):
            mode_mismatch.append(relative)
    if content_mismatch or mode_mismatch:
        raise RuntimeError(
            "Biliticket 云端运行目录校验失败: "
            f"content_mismatch={content_mismatch}, mode_mismatch={mode_mismatch}"
        )
    return {
        "files": len(original_files),
        "bytes": sum(path.stat().st_size for path in cloud_files.values()),
        "excluded_duplicates": sorted(_BILITICKET_DUPLICATE_EXECUTABLES),
    }


def build_local_source_archive(program: str = "bhyg") -> str:
    """Create a tool-specific tarball.

    The archive layout matches the normal checkout:
      /opt/ticket-system/ticket-dispatcher
      /opt/ticket-system/worker-deps (Biliticket fallback package only)
      /opt/ticket-system/BHYG-main (BHYG only)
      /opt/ticket-system/biliticket1.3.1/.../linux (Biliticket only)
    """
    program = _worker_program(program)
    archive_extension = "tar.xz" if program in {"biliticket", "cppticket"} else "tar.gz"
    tmp = tempfile.NamedTemporaryFile(
        prefix=f"ticket-cloud-{program}-",
        suffix=f".{archive_extension}",
        delete=False,
    )
    tmp.close()
    root = os.path.abspath(os.path.join(ROOT, ".."))
    includes = [
        ("ticket-dispatcher/main.py", "ticket-dispatcher/main.py"),
        ("ticket-dispatcher/requirements.txt", "ticket-dispatcher/requirements.txt"),
        ("ticket-dispatcher/src", "ticket-dispatcher/src"),
    ]
    if program == "bhyg":
        includes.append(("BHYG-main", "BHYG-main"))
    elif program == "biliticket":
        validate_biliticket_cloud_runtime(root)
        includes.append((
            "biliticket1.3.1/analysis/reverse-current/linux-cloud",
            "biliticket1.3.1/analysis/reverse-current/linux",
        ))
    else:
        includes.append((
            "cppticket1.0.9/analysis/reverse-current/linux",
            "cppticket1.0.9/analysis/reverse-current/linux",
        ))
    excluded_dirs = {
        ".git", ".github", ".venv", "__pycache__", ".pytest_cache", "node_modules",
        "dist", "config", "runtime", "logs",
    }
    excluded_files = {
        ".DS_Store",
        "bili-no-anti-hook.bin",
    }

    def should_include(path: str) -> bool:
        rel = os.path.relpath(path, root)
        parts = set(rel.split(os.sep))
        if parts & excluded_dirs:
            return False
        name = os.path.basename(path)
        if name in excluded_files or name.endswith((".pyc", ".pyo", ".log", ".db")):
            return False
        return True

    write_mode = "w:xz" if program in {"biliticket", "cppticket"} else "w:gz"
    compression_options = {"preset": 9} if program in {"biliticket", "cppticket"} else {}
    with tarfile.open(tmp.name, write_mode, **compression_options) as tar:
        for item, arcname in includes:
            src = os.path.join(root, item)
            if not os.path.exists(src):
                os.unlink(tmp.name)
                raise RuntimeError(f"云 worker 打包源不存在: {src}")
            tar.add(src, arcname=arcname, filter=lambda info: info if should_include(os.path.join(root, info.name)) else None)
        if program in {"biliticket", "cppticket"}:
            _add_worker_dependencies(tar, program)
    return tmp.name


def build_local_worker_source_archive() -> str:
    """只打包调度器源码，供预装 Biliticket 镜像启动时覆盖到最新版。"""
    tmp = tempfile.NamedTemporaryFile(
        prefix="ticket-cloud-worker-source-",
        suffix=".tar.gz",
        delete=False,
    )
    tmp.close()
    root = os.path.abspath(os.path.join(ROOT, ".."))
    includes = [
        ("ticket-dispatcher/main.py", "ticket-dispatcher/main.py"),
        ("ticket-dispatcher/requirements.txt", "ticket-dispatcher/requirements.txt"),
        ("ticket-dispatcher/src", "ticket-dispatcher/src"),
    ]
    excluded_dirs = {"__pycache__", ".pytest_cache", "config", "runtime", "logs"}

    def should_include(path: str) -> bool:
        rel = os.path.relpath(path, root)
        if set(rel.split(os.sep)) & excluded_dirs:
            return False
        return not os.path.basename(path).endswith((".pyc", ".pyo", ".log", ".db"))

    with tarfile.open(tmp.name, "w:gz") as archive:
        for item, arcname in includes:
            source = os.path.join(root, item)
            if not os.path.exists(source):
                os.unlink(tmp.name)
                raise RuntimeError(f"云 Worker 源码不存在: {source}")
            archive.add(
                source,
                arcname=arcname,
                filter=lambda info: (
                    info if should_include(os.path.join(root, info.name)) else None
                ),
            )
    return tmp.name


def cached_local_worker_source_archive() -> str:
    """为预装镜像缓存轻量 Worker 源码覆盖包。"""
    global _worker_source_cache
    with _worker_source_cache_lock:
        if _worker_source_cache and os.path.isfile(_worker_source_cache):
            return _worker_source_cache
        archive = build_local_worker_source_archive()
        previous = _worker_source_cache
        _worker_source_cache = archive
        if previous and previous != archive and os.path.isfile(previous):
            os.unlink(previous)
        log.info(
            "云 Worker 源码覆盖包已就绪: size=%.1f MiB",
            os.path.getsize(archive) / 1024 / 1024,
        )
        return archive


def cached_local_source_archive(program: str = "bhyg") -> str:
    """Build each tool archive once per API process and reuse it."""
    program = _worker_program(program)
    lock = _package_cache_locks[program]
    with lock:
        current = _package_cache.get(program, "")
        if current and os.path.isfile(current):
            return current
        archive = build_local_source_archive(program)
        previous = _package_cache.get(program, "")
        _package_cache[program] = archive
        if previous and previous != archive and os.path.isfile(previous):
            os.unlink(previous)
        log.info(
            "云 worker 离线包已就绪: program=%s size=%.1f MiB",
            program,
            os.path.getsize(archive) / 1024 / 1024,
        )
        return archive


def prewarm_local_source_archives() -> None:
    """Warm both isolated packages concurrently without blocking API startup."""
    if not package_token():
        return

    def _build(program: str) -> None:
        try:
            cached_local_source_archive(program)
        except Exception:
            log.exception("预热云 worker 离线包失败: program=%s", program)

    def _build_worker_source() -> None:
        try:
            cached_local_worker_source_archive()
        except Exception:
            log.exception("预热云 Worker 源码覆盖包失败")

    # 没有预装镜像时，CPP 整包仍按首次审批懒构建，避免 API 启动时占用 B 站业务的 CPU/IO。
    config = AliyunConfig.from_env()
    programs = ["bhyg"]
    if not config.biliticket_image_id:
        programs.append("biliticket")
    if config.biliticket_image_id or config.cppticket_image_id:
        threading.Thread(
            target=_build_worker_source,
            name="cloud-worker-source-package",
            daemon=True,
        ).start()
    for program in programs:
        threading.Thread(
            target=_build,
            args=(program,),
            name=f"cloud-package-{program}",
            daemon=True,
        ).start()


def _merge_job_cloud_state(job_id: str, instance_id: str, cloud_fields: dict[str, Any]) -> None:
    def update(task: dict) -> bool:
        current = dict(task.get("cloud") or {})
        if current.get("instance_id") != instance_id:
            return False
        if current.get("released_at") and not cloud_fields.get("released_at"):
            return False
        current.update(cloud_fields)
        task["cloud"] = current
        task["updated_at"] = time.time()
        return True

    PublicTaskRepository(PUBLIC_TASKS_PATH).mutate_job(job_id, update)


def _schedule_job_cloud_release_retry(job_id: str, reason: str, timeout: float = 180.0) -> None:
    def _runner() -> None:
        deadline = time.time() + max(5.0, timeout)
        try:
            while time.time() <= deadline:
                time.sleep(3)
                result = release_cloud_for_job(job_id, reason=reason, _schedule_retry=False)
                if result.get("released") or result.get("reason") in {
                    "already_released",
                    "no_instance",
                    "task_not_found",
                }:
                    return
        finally:
            with _release_retry_lock:
                _release_retry_jobs.discard(job_id)

    with _release_retry_lock:
        if job_id in _release_retry_jobs:
            return
        _release_retry_jobs.add(job_id)
    threading.Thread(target=_runner, name=f"cloud-release-job-{job_id}", daemon=True).start()


def release_cloud_for_job(
    job_id: str,
    *,
    reason: str = "job_success",
    _schedule_retry: bool = True,
) -> dict[str, Any]:
    """Release the ECS instance bound to a successful job result.

    This is called from Collector, so it deliberately uses only JSON task state
    and the ECS API helper to avoid importing FastAPI route functions.
    """
    if not job_id:
        return {"released": False, "reason": "missing_job_id"}
    target = PublicTaskRepository(PUBLIC_TASKS_PATH).find_job(job_id)
    if not target:
        return {"released": False, "reason": "task_not_found"}
    cloud = target.get("cloud") or {}
    instance_id = cloud.get("instance_id", "")
    if not instance_id:
        return {"released": False, "reason": "no_instance"}
    if cloud.get("released_at"):
        return {"released": False, "reason": "already_released", "instance_id": instance_id}
    try:
        resp = AliyunEcsClient().delete_instance(instance_id, force=True)
        public_ip = cloud.get("public_ip", "")
        if public_ip:
            cloud["redis_firewall_delete"] = delete_redis_firewall_for_ip(public_ip)
            cloud["redis_firewall_deleted_at"] = time.time()
        fields = {
            **cloud,
            "released_at": time.time(),
            "release_reason": reason,
            "release_response": resp,
            "release_state": "released",
        }
        _merge_job_cloud_state(job_id, instance_id, fields)
        log.info("已释放云抢票 ECS: job=%s instance=%s reason=%s", job_id, instance_id, reason)
        return {"released": True, "instance_id": instance_id}
    except Exception as exc:  # noqa: BLE001
        fields = {
            "release_error": str(exc),
            "release_error_at": time.time(),
            "release_state": "retrying" if "IncorrectInstanceStatus" in str(exc) else "failed",
        }
        _merge_job_cloud_state(job_id, instance_id, fields)
        if _schedule_retry and "IncorrectInstanceStatus" in str(exc):
            _schedule_job_cloud_release_retry(job_id, reason)
        log.error("释放云抢票 ECS 失败: job=%s instance=%s error=%s", job_id, instance_id, exc)
        return {"released": False, "instance_id": instance_id, "error": str(exc)}
