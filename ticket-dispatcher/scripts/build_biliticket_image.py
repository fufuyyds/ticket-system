#!/usr/bin/env python3

"""从当前 Biliticket 镜像制作预装最终核心的新镜像。"""

from __future__ import annotations

import argparse
import base64
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.cloud import AliyunConfig, AliyunEcsClient  # noqa: E402


def builder_package_url(bootstrap_url: str, program: str) -> str:
    """从公开 bootstrap 地址得到同 token 的离线包地址。"""
    parts = urllib.parse.urlsplit(bootstrap_url)
    marker = "/public/cloud/bootstrap/"
    if marker not in parts.path:
        raise ValueError("CLOUD_BOOTSTRAP_URL 不是受支持的云初始化地址")
    path = parts.path.replace(marker, "/public/cloud/package/", 1)
    extension = ".tar.xz" if program in {"biliticket", "cppticket"} else ".tar.gz"
    if path.endswith(".sh"):
        path = path[:-3] + extension
    query = urllib.parse.urlencode({"program": program})
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, path, query, ""))


def prewarm_builder_package(
    bootstrap_url: str,
    program: str,
    timeout: float = 600,
) -> None:
    """先让本机 API 完成压缩与 Nginx 缓存，再创建计费制镜机。"""
    url = builder_package_url(bootstrap_url, program)
    deadline = time.time() + timeout
    last_error: Exception | None = None
    while time.time() < deadline:
        try:
            request = urllib.request.Request(url, headers={"Range": "bytes=0-0"})
            with urllib.request.urlopen(request, timeout=90) as response:
                if response.status not in {200, 206}:
                    raise RuntimeError(f"预热返回 HTTP {response.status}")
                response.read(1)
                return
        except Exception as error:
            last_error = error
            time.sleep(5)
    raise TimeoutError(f"制镜离线包未在 {timeout:.0f}s 内预热完成：{last_error}")


def wait_instance_status(
    client: AliyunEcsClient,
    instance_id: str,
    expected: str,
    timeout: float,
) -> dict:
    deadline = time.time() + timeout
    last: dict = {}
    while time.time() < deadline:
        response = client.request(
            "DescribeInstances",
            {
                "RegionId": client.config.region_id,
                "InstanceIds": json.dumps([instance_id]),
            },
        )
        instances = ((response.get("Instances") or {}).get("Instance") or [])
        if instances:
            last = instances[0]
            if str(last.get("Status")) == expected:
                return last
        time.sleep(5)
    raise TimeoutError(
        f"实例 {instance_id} 未在 {timeout:.0f}s 内进入 {expected}，"
        f"最后状态={last.get('Status', 'unknown')}"
    )


def wait_image_available(
    client: AliyunEcsClient,
    image_id: str,
    timeout: float,
) -> dict:
    deadline = time.time() + timeout
    last: dict = {}
    while time.time() < deadline:
        response = client.request(
            "DescribeImages",
            {
                "RegionId": client.config.region_id,
                "ImageId": image_id,
            },
        )
        images = ((response.get("Images") or {}).get("Image") or [])
        if images:
            last = images[0]
            if str(last.get("Status")) == "Available":
                return last
            if str(last.get("Status")) == "CreatingFailed":
                raise RuntimeError(f"镜像创建失败：{last}")
        time.sleep(10)
    raise TimeoutError(
        f"镜像 {image_id} 未在 {timeout:.0f}s 内可用，"
        f"最后状态={last.get('Status', 'unknown')}"
    )


def wait_builder_stopped(
    client: AliyunEcsClient,
    instance_id: str,
    timeout: float,
    *,
    already_running: bool = False,
) -> dict:
    deadline = time.time() + timeout
    observed_running = already_running
    last: dict = {}
    while time.time() < deadline:
        response = client.request(
            "DescribeInstances",
            {
                "RegionId": client.config.region_id,
                "InstanceIds": json.dumps([instance_id]),
            },
        )
        instances = ((response.get("Instances") or {}).get("Instance") or [])
        if instances:
            last = instances[0]
            status = str(last.get("Status"))
            if status == "Running":
                observed_running = True
            elif status == "Stopped" and observed_running:
                return last
        time.sleep(5)
    raise TimeoutError(
        f"实例 {instance_id} 未在 {timeout:.0f}s 内完成启动和关机，"
        f"最后状态={last.get('Status', 'unknown')}"
    )


def delete_instance_with_retry(
    client: AliyunEcsClient,
    instance_id: str,
    timeout: float = 180,
) -> None:
    deadline = time.time() + timeout
    last_error: Exception | None = None
    while time.time() < deadline:
        try:
            client.delete_instance(instance_id, force=True)
            return
        except Exception as error:
            last_error = error
            if "IncorrectInstanceStatus" not in str(error):
                raise
            time.sleep(5)
    raise TimeoutError(f"删除制镜实例超时：{last_error}")


def builder_user_data(bootstrap_url: str, expected_sha256: str) -> str:
    built_at = datetime.now(timezone.utc).isoformat()
    return f"""#!/usr/bin/env bash
set -euxo pipefail
systemctl stop ticket-worker.service 2>/dev/null || true
systemctl disable ticket-worker.service 2>/dev/null || true
python3 - {bootstrap_url!r} <<'PY' | bash
import sys
import urllib.request
with urllib.request.urlopen(sys.argv[1], timeout=60) as response:
    sys.stdout.buffer.write(response.read())
PY
test "$(sha256sum /opt/ticket-system/biliticket1.3.1/analysis/reverse-current/linux/bili.bin | awk '{{print $1}}')" = "{expected_sha256}"
cat >/opt/ticket-system/BILITICKET_IMAGE_MANIFEST <<'EOF'
binary_sha256={expected_sha256}
source=biliticket-1.3.1-local-linux-amd64
built_at={built_at}
EOF
chmod 644 /opt/ticket-system/BILITICKET_IMAGE_MANIFEST
rm -f /etc/ticket-dispatcher/worker.env
sync
shutdown -h now
"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument(
        "--base-image-id",
        default="",
        help="基础镜像 ID；留空时自动选择当前账号的 Ubuntu 24.04 公共镜像",
    )
    parser.add_argument(
        "--resume-instance-id",
        default="",
        help="继续使用已经启动并执行相同制镜 user-data 的实例",
    )
    parser.add_argument("--instance-timeout", type=float, default=600)
    parser.add_argument("--image-timeout", type=float, default=1200)
    parser.add_argument(
        "--parallel",
        type=int,
        default=16,
        help="制镜包下载分片数；默认 16 路",
    )
    args = parser.parse_args()
    if args.parallel < 1 or args.parallel > 16:
        raise ValueError("--parallel 必须在 1 到 16 之间")

    config = AliyunConfig.from_env()
    if not config.bootstrap_url:
        raise RuntimeError("CLOUD_BOOTSTRAP_URL 未配置")

    client = AliyunEcsClient(config, timeout=60)
    user_data = base64.b64encode(
        builder_user_data(
            (
                f"{config.bootstrap_url}"
                f"?program=biliticket&worker_id=image-builder&parallel={args.parallel}"
            ),
            args.sha256,
        ).encode("utf-8")
    ).decode("ascii")

    instance_id = str(args.resume_instance_id or "").strip()
    if not instance_id:
        prewarm_builder_package(config.bootstrap_url, "biliticket")
        print("package_prewarm=ready", flush=True)
        base_image_id = str(args.base_image_id or "").strip() or client.resolve_public_image_id()
        print(f"base_image_id={base_image_id}", flush=True)
        response = client.request(
            "RunInstances",
            {
                "RegionId": config.region_id,
                "ZoneId": config.zone_id,
                "ImageId": base_image_id,
                "InstanceType": config.instance_type,
                "SecurityGroupId": config.security_group_id,
                "VSwitchId": config.v_switch_id,
                "InstanceChargeType": "PostPaid",
                "Amount": 1,
                "MinAmount": 1,
                "IoOptimized": "optimized",
                "SystemDisk.Category": config.system_disk_category,
                "SystemDisk.Size": config.system_disk_size,
                "SystemDisk.DeleteWithInstance": "true",
                "InternetChargeType": "PayByTraffic",
                "InternetMaxBandwidthOut": config.internet_bandwidth_out,
                "SpotStrategy": "NoSpot",
                "KeyPairName": config.key_pair_name,
                "HostName": "biliticket-image-builder",
                "InstanceName": "biliticket-image-builder",
                "UserData": user_data,
                "Tag.1.Key": "ticket-purpose",
                "Tag.1.Value": "biliticket-image-build",
            },
        )
        instance_ids = ((response.get("InstanceIdSets") or {}).get("InstanceIdSet") or [])
        if not instance_ids:
            raise RuntimeError(f"阿里云未返回制镜实例 ID：{response}")
        instance_id = str(instance_ids[0])
    image_id = ""
    print(f"builder_instance_id={instance_id}", flush=True)

    try:
        wait_builder_stopped(
            client,
            instance_id,
            args.instance_timeout,
            already_running=bool(args.resume_instance_id),
        )
        print("builder_status=Stopped", flush=True)
        image_response = client.request(
            "CreateImage",
            {
                "RegionId": config.region_id,
                "InstanceId": instance_id,
                "ImageName": args.name,
                "Description": (
                    "Biliticket final embedded core "
                    f"{args.sha256}; direct standalone runtime"
                ),
            },
        )
        image_id = str(image_response.get("ImageId") or "")
        if not image_id:
            raise RuntimeError(f"阿里云未返回镜像 ID：{image_response}")
        print(f"image_id={image_id}", flush=True)
        image = wait_image_available(client, image_id, args.image_timeout)
        print(f"image_status={image.get('Status')}", flush=True)
        print(f"image_name={image.get('ImageName')}", flush=True)
    finally:
        try:
            delete_instance_with_retry(client, instance_id)
            print(f"builder_deleted={instance_id}", flush=True)
        except Exception as error:
            print(f"builder_delete_error={error}", flush=True)

    if not image_id:
        raise RuntimeError("镜像创建未完成")


if __name__ == "__main__":
    main()
