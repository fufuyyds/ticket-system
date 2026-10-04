import os
import subprocess
import sys

from src.paths import cppticket_binary, cppticket_privacy_blocker


def test_config_directory_can_be_isolated_for_load_tests(tmp_path):
    env = {
        **os.environ,
        "TICKET_DISPATCHER_CONFIG_DIR": str(tmp_path / "isolated-config"),
    }
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from src.paths import CONFIG_DIR; print(CONFIG_DIR)",
        ],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )

    assert result.stdout.strip() == str(tmp_path / "isolated-config")


def test_cppticket_defaults_to_unpacked_core_and_matching_privacy_blocker(monkeypatch):
    monkeypatch.delenv("CPPTICKET_BINARY", raising=False)
    monkeypatch.delenv("CPPTICKET_PRIVACY_BLOCKER", raising=False)

    assert cppticket_binary().endswith(
        "/cppticket1.0.9/analysis/reverse-current/linux/cpp.bin"
    )
    assert cppticket_privacy_blocker().endswith(
        "/cppticket1.0.9/analysis/reverse-current/linux/author_domain_block.so"
    )
