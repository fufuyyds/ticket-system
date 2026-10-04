"""Biliticket Driver：独立拉起 Biliticket 1.3.1 Linux 黑盒进程。"""
from __future__ import annotations

import logging
import os
import re
import signal
import subprocess
import threading
import time
from typing import Optional

from src.converters.biliticket import CONFIG_FILENAME, BiliticketConverter
from src.driver._parse import SUCCESS_KEYWORDS, parse_target_output
from src.driver._proctree import kill_process_tree, signal_process_tree
from src.driver.base import Driver, RunState
from src.models import AttemptResult, Job
from src.paths import biliticket_binary

log = logging.getLogger("driver.biliticket")

_OSC_SEQUENCE = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
_CSI_SEQUENCE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_SINGLE_ESCAPE = re.compile(r"\x1b(?:[()][0-2A-Z]|[>=<]|[78DEHMNOZc])")
_ANIMATED_VERSION_LINE = re.compile(r"^bili-\d+\.\d+\.\d+$")
BILITICKET_SUCCESS_MARKERS = (
    "Biliticket order_create_success",
    "抢票成功",
    "创建订单成功",
    "请尽快支付",
    "肘击成功",
)
# Biliticket 成功后通常还会继续输出支付提示和终端二维码。这里不是从
# “成功首行”起固定等待，而是要求最后一条原始输出之后连续静默；每来一条新
# 输出都会重新计时。确认静默后才收尾黑盒，随后 API 节点才允许查订单列表。
_SUCCESS_OUTPUT_QUIET_SECONDS = 5.0


def clean_terminal_output(value: str) -> str:
    """移除真实终端会消费、但网页日志会显示成 ESC 的控制序列。"""
    value = str(value or "")
    if "\r" in value:
        segments = value.split("\r")
        value = segments[-1] if segments[-1] else segments[-2]
    value = _OSC_SEQUENCE.sub("", value)
    value = _CSI_SEQUENCE.sub("", value)
    value = _SINGLE_ESCAPE.sub("", value)
    # 回车表示回到本行开头覆盖。只保留最后一帧，避免启动动画被摊平成多行。
    value = value.replace("\x1b", "").strip()
    if _ANIMATED_VERSION_LINE.fullmatch(value):
        return ""
    return value


def is_biliticket_success_text(value: str) -> bool:
    return any(marker in str(value or "") for marker in BILITICKET_SUCCESS_MARKERS)


class _Handle:
    def __init__(self, proc: subprocess.Popen, job: Job):
        self.proc = proc
        self.job = job
        self.stdout_lines: list[str] = []
        self.out_cursor = 0
        self._reader_done = False
        self.success_seen_at = 0.0
        self.last_output_at = time.monotonic()
        self.completion_stop_requested = False
        self.reader_thread: threading.Thread | None = None
        self._lock = threading.Lock()


class BiliticketDriver(Driver):
    """将 dispatcher Job 映射为 Biliticket 的独立本地配置和进程。"""

    program = "biliticket"

    def __init__(self):
        self.binary = biliticket_binary()
        self.converter = BiliticketConverter()

    def prepare(self, job: Job) -> str:
        wd = self.workdir(job)
        self.converter.convert(job, wd)
        config_path = os.path.join(wd, CONFIG_FILENAME)
        if not os.path.isfile(config_path):
            raise FileNotFoundError(f"未生成 {CONFIG_FILENAME}")
        if not os.path.isfile(self.binary):
            raise FileNotFoundError(
                f"BILITICKET_BINARY 不存在: {self.binary}；"
                "可通过环境变量 BILITICKET_BINARY 指定 Linux 文件"
            )
        if not os.access(self.binary, os.X_OK):
            raise PermissionError(f"Biliticket Linux 文件不可执行: {self.binary}")
        return wd

    def start(self, job: Job, slot_idx: int = 0) -> object:
        wd = self.workdir(job)
        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"

        proc = subprocess.Popen(
            [self.binary],
            cwd=wd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=env,
            start_new_session=True,
        )
        handle = _Handle(proc, job)
        handle.reader_thread = threading.Thread(
            target=self._read_stdout,
            args=(handle,),
            daemon=True,
        )
        handle.reader_thread.start()

        # 完整配置下只需选择“使用已有配置开始抢票”。保留环境变量覆盖，
        # 便于上游版本菜单变化时显式调整，而不影响 BHYG。
        answers = os.environ.get("BILITICKET_STDIN", "1\n")
        if proc.stdin:
            try:
                proc.stdin.write(answers)
                proc.stdin.flush()
            except (BrokenPipeError, OSError):
                pass

        log.info(
            "[%s] Biliticket 已启动 pid=%d slot=%d wd=%s",
            job.job_id,
            proc.pid,
            slot_idx,
            wd,
        )
        return handle

    @staticmethod
    def _read_stdout(handle: _Handle) -> None:
        try:
            if handle.proc.stdout:
                for line in handle.proc.stdout:
                    line = clean_terminal_output(line.rstrip("\r\n"))
                    if not line:
                        continue
                    with handle._lock:
                        handle.stdout_lines.append(line)
                        handle.last_output_at = time.monotonic()
        finally:
            handle._reader_done = True

    def poll(self, handle: object) -> tuple[RunState, Optional[AttemptResult]]:
        h: _Handle = handle  # type: ignore[assignment]
        text = self._full_text(h)
        retcode = h.proc.poll()

        # 成功首行之后 Biliticket 还会继续输出支付提示/二维码。必须从最后一条
        # 原始输出起连续静默，不能从成功首行起固定倒计时；否则持续输出较慢时仍
        # 会被提前 cleanup。静默后先收尾黑盒并等 stdout reader 读到 EOF，确保
        # Executor 最后一轮 drain 拿到全部原始行，再由 API 节点核对订单列表。
        if self._looks_successful(text):
            now = time.monotonic()
            if not h.success_seen_at:
                h.success_seen_at = now
            with h._lock:
                last_output_at = float(
                    getattr(h, "last_output_at", h.success_seen_at) or h.success_seen_at
                )
            if retcode is None:
                if now - last_output_at < _SUCCESS_OUTPUT_QUIET_SECONDS:
                    return RunState.RUNNING, None
                if not getattr(h, "completion_stop_requested", False):
                    h.completion_stop_requested = True
                    kill_process_tree([h.proc.pid], graceful=True)
                reader_thread = getattr(h, "reader_thread", None)
                if reader_thread is not None:
                    reader_thread.join(timeout=2.0)
            if retcode is not None and not getattr(h, "_reader_done", True):
                return RunState.RUNNING, None
            if not getattr(h, "_reader_done", True):
                return RunState.RUNNING, None
            text = self._full_text(h)
            return RunState.DONE, parse_target_output(
                text,
                h.proc.poll() or retcode or 0,
                h.job,
                success_keywords=BILITICKET_SUCCESS_MARKERS,
            )
        if retcode is None:
            return RunState.RUNNING, None
        return RunState.DONE, parse_target_output(
            text,
            retcode,
            h.job,
            success_keywords=BILITICKET_SUCCESS_MARKERS,
        )

    @staticmethod
    def _looks_successful(text: str) -> bool:
        if any(keyword in text for keyword in SUCCESS_KEYWORDS):
            return True
        if is_biliticket_success_text(text):
            return True
        return bool(re.search(r"订单号[：:\s]*\d{10,}", text))

    def cancel(self, handle: object, graceful: bool = True) -> None:
        h: _Handle = handle  # type: ignore[assignment]
        if h.proc.poll() is None:
            kill_process_tree([h.proc.pid], graceful=graceful)

    def suspend(self, handle: object) -> None:
        h: _Handle = handle  # type: ignore[assignment]
        if h.proc.poll() is None:
            signal_process_tree([h.proc.pid], signal.SIGSTOP)

    def resume(self, handle: object) -> None:
        h: _Handle = handle  # type: ignore[assignment]
        if h.proc.poll() is None:
            signal_process_tree([h.proc.pid], signal.SIGCONT)

    def cleanup(self, handle: object) -> None:
        h: _Handle = handle  # type: ignore[assignment]
        if h.proc.poll() is None:
            try:
                kill_process_tree([h.proc.pid], graceful=False)
            except Exception:
                pass
        for stream in (h.proc.stdin, h.proc.stdout):
            try:
                if stream:
                    stream.close()
            except Exception:
                pass

    def new_output(self, handle: object) -> list:
        h: _Handle = handle  # type: ignore[assignment]
        with h._lock:
            lines = h.stdout_lines[h.out_cursor:]
            h.out_cursor = len(h.stdout_lines)
        return lines

    @staticmethod
    def _full_text(handle: _Handle) -> str:
        with handle._lock:
            return "\n".join(handle.stdout_lines)
