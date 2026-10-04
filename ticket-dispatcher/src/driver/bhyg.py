"""BHYG Driver：拉起 BHYG-main 作为黑盒抢票进程。"""
from __future__ import annotations

import logging
import os
import signal
import subprocess
import sys
import threading
from typing import Optional

from src.converters.bhyg import CONFIG_FILENAME, RUNNER_FILENAME, BhygConverter
from src.driver._parse import add_success_keywords, parse_target_output
from src.driver._proctree import kill_process_tree, signal_process_tree
from src.driver.base import Driver, RunState
from src.models import AttemptResult, Job
from src.paths import bhyg_root

log = logging.getLogger("driver.bhyg")


class _Handle:
    def __init__(self, proc: subprocess.Popen, job: Job):
        self.proc = proc
        self.job = job
        self.stdout_lines: list[str] = []
        self.out_cursor = 0
        self._reader_done = False
        self._lock = threading.Lock()


class BhygDriver(Driver):
    """将 dispatcher Job 映射为 BHYG-main 的一次非交互式 rush_mode。"""

    program = "bhyg"

    def __init__(self):
        add_success_keywords(
            "order_create_success",
            "Order create success",
            "BHYG order_create_success",
            "锁票成功",
        )
        self.bhyg_root = bhyg_root()
        self.python = os.environ.get("BHYG_PYTHON") or sys.executable
        self.converter = BhygConverter()

    def prepare(self, job: Job) -> str:
        wd = self.workdir(job)
        self.converter.convert(job, wd)
        if not os.path.exists(os.path.join(wd, CONFIG_FILENAME)):
            raise FileNotFoundError(f"未生成 {CONFIG_FILENAME}")
        if not os.path.exists(os.path.join(wd, RUNNER_FILENAME)):
            raise FileNotFoundError(f"未生成 {RUNNER_FILENAME}")
        if not os.path.isdir(self.bhyg_root):
            raise FileNotFoundError(
                f"BHYG_ROOT 不存在: {self.bhyg_root}；可通过环境变量 BHYG_ROOT 指定 BHYG-main 路径"
            )
        return wd

    def start(self, job: Job, slot_idx: int = 0) -> object:
        wd = self.workdir(job)
        runner = os.path.join(wd, RUNNER_FILENAME)
        env = os.environ.copy()
        env["BHYG_ROOT"] = self.bhyg_root
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONPATH"] = self.bhyg_root + os.pathsep + env.get("PYTHONPATH", "")

        proc = subprocess.Popen(
            [self.python, "-u", runner],
            cwd=wd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=env,
        )
        handle = _Handle(proc, job)
        thread = threading.Thread(target=self._read_stdout, args=(handle,), daemon=True)
        thread.start()
        log.info("[%s] BHYG 已启动 pid=%d slot=%d wd=%s", job.job_id, proc.pid, slot_idx, wd)
        return handle

    @staticmethod
    def _read_stdout(handle: _Handle) -> None:
        try:
            if handle.proc.stdout:
                for line in handle.proc.stdout:
                    with handle._lock:
                        handle.stdout_lines.append(line.rstrip("\n"))
        finally:
            handle._reader_done = True

    def poll(self, handle: object) -> tuple[RunState, Optional[AttemptResult]]:
        h: _Handle = handle  # type: ignore[assignment]
        retcode = h.proc.poll()
        if retcode is None:
            return RunState.RUNNING, None

        text = self._full_text(h)
        result = parse_target_output(text, retcode, h.job)
        return RunState.DONE, result

    def cancel(self, handle: object, graceful: bool = True) -> None:
        h: _Handle = handle  # type: ignore[assignment]
        if h.proc.poll() is None:
            kill_process_tree([h.proc.pid], graceful=graceful)

    def suspend(self, handle: object) -> None:
        h: _Handle = handle  # type: ignore[assignment]
        if h.proc.poll() is None:
            sent = signal_process_tree([h.proc.pid], signal.SIGSTOP)
            log.info("[%s] BHYG 已暂停 pid=%d affected=%d", h.job.job_id, h.proc.pid, sent)

    def resume(self, handle: object) -> None:
        h: _Handle = handle  # type: ignore[assignment]
        if h.proc.poll() is None:
            sent = signal_process_tree([h.proc.pid], signal.SIGCONT)
            log.info("[%s] BHYG 已恢复 pid=%d affected=%d", h.job.job_id, h.proc.pid, sent)

    def cleanup(self, handle: object) -> None:
        h: _Handle = handle  # type: ignore[assignment]
        if h.proc.poll() is None:
            try:
                kill_process_tree([h.proc.pid], graceful=False)
            except Exception:
                pass
        try:
            if h.proc.stdout:
                h.proc.stdout.close()
        except Exception:
            pass

    def new_output(self, handle: object) -> list:
        h: _Handle = handle  # type: ignore[assignment]
        with h._lock:
            new = h.stdout_lines[h.out_cursor:]
            h.out_cursor = len(h.stdout_lines)
        return new

    @staticmethod
    def _full_text(handle: _Handle) -> str:
        with handle._lock:
            return "\n".join(handle.stdout_lines)
