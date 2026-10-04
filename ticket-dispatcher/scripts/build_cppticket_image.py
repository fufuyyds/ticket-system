#!/usr/bin/env python3

"""制作预装 cppticket 1.0.9 运行时的阿里云自定义镜像。"""

from __future__ import annotations

import argparse
import base64
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.build_biliticket_image import (  # noqa: E402
    delete_instance_with_retry,
    prewarm_builder_package,
    wait_builder_stopped,
    wait_image_available,
)
from src.cloud import AliyunConfig, AliyunEcsClient  # noqa: E402


def builder_user_data(
    bootstrap_url: str,
    binary_sha256: str,
    blocker_sha256: str,
) -> str:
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
test "$(sha256sum /opt/ticket-system/cppticket1.0.9/analysis/reverse-current/linux/cpp.bin | awk '{{print $1}}')" = "{binary_sha256}"
test "$(sha256sum /opt/ticket-system/cppticket1.0.9/analysis/reverse-current/linux/author_domain_block.so | awk '{{print $1}}')" = "{blocker_sha256}"
cat >/opt/ticket-system/CPPTICKET_IMAGE_MANIFEST <<'EOF'
binary_sha256={binary_sha256}
blocker_sha256={blocker_sha256}
source=cppticket-1.0.9-local-linux-amd64
built_at={built_at}
EOF
chmod 644 /opt/ticket-system/CPPTICKET_IMAGE_MANIFEST
rm -f /etc/ticket-dispatcher/worker.env
sync
shutdown -h now
"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", required=True)
    parser.add_argument("--binary-sha256", required=True)
    parser.add_argument("--blocker-sha256", required=True)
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
    parser.add_argument("--instance-timeout", type=float, default=900)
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
                f"?program=cppticket&worker_id=cpp-image-builder&parallel={args.parallel}"
            ),
            args.binary_sha256,
            args.blocker_sha256,
        ).encode("utf-8")
    ).decode("ascii")

    instance_id = str(args.resume_instance_id or "").strip()
    if not instance_id:
        prewarm_builder_package(config.bootstrap_url, "cppticket")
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
                "HostName": "cppticket-image-builder",
                "InstanceName": "cppticket-image-builder",
                "UserData": user_data,
                "Tag.1.Key": "ticket-purpose",
                "Tag.1.Value": "cppticket-image-build",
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
                    "cppticket 1.0.9 embedded runtime "
                    f"{args.binary_sha256}; direct standalone runtime"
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
