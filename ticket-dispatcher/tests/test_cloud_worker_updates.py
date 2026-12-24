"""执行真实云初始化脚本的更新保护段，隔离系统目录和 systemd。"""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from src.cloud import AliyunConfig, AliyunEcsClient, _worker_bootstrap_script


@pytest.mark.parametrize("program,mode", [
    ("bhyg", "repository"), ("bhyg", "package"),
    ("biliticket", "repository"), ("biliticket", "package"), ("biliticket", "image"),
    ("cppticket", "repository"), ("cppticket", "package"), ("cppticket", "image"),
])
def test_cloud_worker_pauses_updates_before_downloading_or_starting(program, mode):
    config = AliyunConfig(
        "test", "test", repo_url="https://example.test/repo.git",
        bootstrap_url="https://example.test/public/cloud/bootstrap/token.sh" if mode != "repository" else "",
        biliticket_image_id="bili-image" if mode == "image" else "",
        cppticket_image_id="cpp-image" if mode == "image" else "",
    )
    script = _worker_bootstrap_script(config, "test-worker", program)
    prefix = script.split("mkdir -p /opt\n", 1)[0]

    assert 'APT::Periodic::Unattended-Upgrade "0";' in prefix
    assert 'Unattended-Upgrade::Automatic-Reboot "false";' in prefix
    assert "apt-daily-upgrade.timer" in prefix
    assert "apt-daily-upgrade.service" in prefix
    assert "systemctl restart ticket-worker" not in prefix
    assert subprocess.run(["bash", "-n"], input=script, text=True, capture_output=True).returncode == 0


@pytest.mark.parametrize("program", ["biliticket", "cppticket"])
def test_created_instance_receives_update_pause_in_user_data(program):
    config = AliyunConfig(
        "test", "test", image_id="ubuntu-test", redis_host="192.0.2.1",
        bootstrap_url="https://example.test/public/cloud/bootstrap/token.sh",
    )
    client = AliyunEcsClient(config)
    calls = []

    def request(action, params):
        calls.append((action, params))
        return {"InstanceIdSets": {"InstanceIdSet": ["test-instance"]}}

    client.request = request
    client.run_worker_instance(task_id="test-task", worker_id="test-worker", program=program)
    assert len(calls) == 1 and calls[0][0] == "RunInstances"
    script = base64.b64decode(calls[0][1]["UserData"]).decode()
    assert 'APT::Periodic::Unattended-Upgrade "0";' in script.split("mkdir -p /opt\n", 1)[0]
    assert f"WORKER_PROGRAM={program}" in script


def _isolated_prefix(root: Path, *, wait_timeout: int = 300) -> str:
    script = _worker_bootstrap_script(AliyunConfig("test", "test", worker_boot_timeout=wait_timeout), "test-worker")
    prefix = script.split("mkdir -p /opt\n", 1)[0]
    assert 'APT::Periodic::Unattended-Upgrade "0";' in prefix
    return prefix.replace("/etc/apt/apt.conf.d", str(root / "etc/apt/apt.conf.d"))


@pytest.fixture
def update_sandbox(tmp_path):
    root = tmp_path / "root"
    config = root / "etc/apt/apt.conf.d"
    config.mkdir(parents=True)
    (config / "20auto-upgrades").write_text('APT::Periodic::Enable "1";\nAPT::Periodic::Unattended-Upgrade "1";\nUnattended-Upgrade::Automatic-Reboot "true";\n')
    apt_config = tmp_path / "apt.conf"
    apt_config.write_text(f'Dir::Etc "{root / "etc/apt"}";\nDir::Etc::parts "apt.conf.d";\nDir::Etc::main "absent";\n')
    units = root / "usr/lib/systemd/system"
    units.mkdir(parents=True)
    for unit in ["apt-daily.timer", "apt-daily-upgrade.timer", "apt-daily.service", "apt-daily-upgrade.service"]:
        (units / unit).write_text("[Unit]\nDescription=测试自动更新\n")
    commands = tmp_path / "commands.jsonl"
    state = tmp_path / "state.json"
    state.write_text(json.dumps({"index": 0, "states": ["inactive"]}))
    binary_dir = tmp_path / "bin"
    binary_dir.mkdir()
    systemctl = binary_dir / "systemctl"
    systemctl.write_text(f"#!{sys.executable}\n" + '''import json,os,subprocess,sys
from pathlib import Path
args = sys.argv[1:]
with open(os.environ["UPDATE_COMMANDS"], "a") as stream:
    stream.write(json.dumps(args) + "\\n")
if args[0] == "mask":
    if os.environ.get("UPDATE_MASK_FAIL"):
        raise SystemExit(1)
    # 真正的 systemctl 只操作隔离根目录；--now 的运行时调用单独核对。
    raise SystemExit(subprocess.run(["/usr/bin/systemctl", "--root=" + os.environ["UPDATE_ROOT"], *[arg for arg in args if arg != "--now"]], capture_output=True).returncode)
if args[0] == "show":
    path = Path(os.environ["UPDATE_STATE"])
    state = json.loads(path.read_text())
    values = state["states"]
    print(values[min(state["index"], len(values) - 1)])
    print("inactive")
    state["index"] += 1
    path.write_text(json.dumps(state))
    raise SystemExit(0)
raise SystemExit("不允许额外操作: " + str(args))
''')
    systemctl.chmod(0o755)
    sleep = binary_dir / "sleep"
    sleep.write_text(f"#!{sys.executable}\n" + '''import json,os
with open(os.environ["UPDATE_COMMANDS"], "a") as stream:
    stream.write(json.dumps(["wait-for-existing-upgrade"]) + "\\n")
''')
    sleep.chmod(0o755)
    env = {**os.environ, "PATH": f"{binary_dir}:{os.environ['PATH']}", "UPDATE_ROOT": str(root),
           "UPDATE_STATE": str(state), "UPDATE_COMMANDS": str(commands), "APT_CONFIG": str(apt_config)}
    return root, state, commands, env, _isolated_prefix(root)


def _commands(path: Path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_update_pause_disables_effective_apt_settings_and_masks_units_idempotently(update_sandbox):
    root, _state, commands, env, prefix = update_sandbox
    for _ in range(2):
        subprocess.run(["bash"], input=prefix, env=env, text=True, capture_output=True, check=True, timeout=5)
    effective = subprocess.run(["apt-config", "dump"], env=env, text=True, capture_output=True, check=True).stdout
    for key in ["Enable", "Update-Package-Lists", "Download-Upgradeable-Packages", "Unattended-Upgrade"]:
        assert f'APT::Periodic::{key} "0";' in effective
    assert 'Unattended-Upgrade::Automatic-Reboot "false";' in effective
    assert 'Unattended-Upgrade::Automatic-Reboot-WithUsers "false";' in effective
    for unit in ["apt-daily.timer", "apt-daily-upgrade.timer", "apt-daily.service", "apt-daily-upgrade.service"]:
        assert (root / "etc/systemd/system" / unit).readlink() == Path("/dev/null")
    calls = _commands(commands)
    service_masks = [call for call in calls if call[0] == "mask" and "apt-daily-upgrade.service" in call]
    assert service_masks and all("--now" not in call for call in service_masks)
    assert all(call[0] in {"mask", "show"} for call in calls)


def test_update_pause_waits_for_existing_upgrade_without_stopping_it(update_sandbox):
    _root, state, commands, env, prefix = update_sandbox
    state.write_text(json.dumps({"index": 0, "states": ["activating", "active", "deactivating", "inactive"]}))
    subprocess.run(["bash"], input=prefix, env=env, text=True, capture_output=True, check=True, timeout=5)
    calls = _commands(commands)
    assert calls.count(["wait-for-existing-upgrade"]) == 3
    assert calls[0][0] == calls[1][0] == "mask"
    assert json.loads(state.read_text())["index"] == 4
    assert all(call[0] in {"mask", "show", "wait-for-existing-upgrade"} for call in calls)


def test_existing_upgrade_timeout_keeps_worker_from_starting(update_sandbox):
    root, state, commands, env, _prefix = update_sandbox
    state.write_text(json.dumps({"index": 0, "states": ["active"]}))
    prefix = _isolated_prefix(root, wait_timeout=1)
    result = subprocess.run(["bash"], input=prefix + "\necho WORKER-WOULD-START\n", env=env, text=True, capture_output=True, timeout=5)
    assert result.returncode != 0
    assert "WORKER-WOULD-START" not in result.stdout
    assert "已有系统自动更新尚未结束" in result.stderr
    assert all(call[0] in {"mask", "show", "wait-for-existing-upgrade"} for call in _commands(commands))


def test_failed_update_pause_prevents_worker_bootstrap_from_continuing(update_sandbox):
    _root, _state, commands, env, prefix = update_sandbox
    env["UPDATE_MASK_FAIL"] = "1"
    result = subprocess.run(["bash"], input=prefix + "\necho WORKER-WOULD-START\n", env=env, text=True, capture_output=True, timeout=5)
    assert result.returncode != 0
    assert "WORKER-WOULD-START" not in result.stdout
    assert len(_commands(commands)) == 1
