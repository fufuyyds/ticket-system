"""cppticket 1.0.9 cloud Worker driver."""
from __future__ import annotations

import codecs
import json
import os
import re
import signal
import subprocess
import threading
from dataclasses import dataclass, field
from typing import Optional

from src.driver._cppticket_interaction import clean_terminal_output
from src.driver._parse import parse_target_output
from src.driver._proctree import kill_process_tree, signal_process_tree
from src.driver.base import Driver, RunState
from src.models import AttemptResult, Job
from src.paths import cppticket_binary, cppticket_privacy_blocker


_COUNTDOWN_HEADER = re.compile(r"^(.*开票时间为\s*[:：][\s\S]*?[,，]\s*距离开票还有\s*[:：])\s*$")
_COUNTDOWN_VALUE = re.compile(r"^(?:\d+\s*天\s*)?\d{1,3}:\d{2}:\d{2}$")


SUCCESS_MARKERS = ("抢票成功", "创建订单成功", "请尽快支付")
FAILURE_MARKERS = (
    "登录失败", "密码错误", "验证码错误", "请求失败", "操作失败",
    "输入格式有误", "票务信息未公布",
)


def _number(value, default=0) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return int(default)


def _milliseconds(value) -> int:
    number = _number(value)
    return number if number > 10_000_000_000 else number * 1000


def cppticket_config(job: Job) -> dict:
    """把完整 CPP Job 转成 cppticket 原生可续抢配置。"""
    cookies = dict((job.account or {}).get("cookie") or {})
    ticket = dict((job.push_config or {}).get("cpp_ticket") or {})
    buyer_ids = [str(item.get("id") or "").strip() for item in job.buyers]
    buyer_ids = [item for item in buyer_ids if item]
    event_id = str(job.project_id or "").strip()
    ticket_id = str(ticket.get("ticket_id") or job.sku_id or "").strip()
    requires_buyer = ticket.get("realname_auth", True) is not False
    sale_start_ms = _milliseconds(
        ticket.get("sale_start")
        or (job.push_config or {}).get("cpp_sale_time")
        or job.deadline
    )
    if not cookies.get("JSESSIONID"):
        raise ValueError("cppticket 运行需要有效 JSESSIONID")
    if not event_id or event_id == "0":
        raise ValueError("cppticket 运行需要有效活动 ID")
    if not ticket_id or ticket_id == "0":
        raise ValueError("cppticket 运行需要有效票种 ID")
    if requires_buyer and not buyer_ids:
        raise ValueError("cppticket 运行需要有效购票人 ID")
    if not requires_buyer and _number(job.count) < 1:
        raise ValueError("cppticket 非实名票运行需要有效购票数量")
    if not sale_start_ms:
        raise ValueError("cppticket 运行需要有效开票时间")
    return {
        "cookies": cookies,
        "event_id": event_id,
        "ticket": [{
            "event_name": str(ticket.get("event_name") or job.project_name or event_id),
            "realnameAuth": requires_buyer,
            "sellStartTime_ms": sale_start_ms,
            "square": str(ticket.get("square") or ""),
            "ticket_id": _number(ticket_id),
            "ticket_name": str(ticket.get("name") or job.sku_desc or ticket_id),
            "ticket_open_time": sale_start_ms // 1000,
            "ticket_price": _number(ticket.get("price") or job.unit_price),
        }],
        # cppticket 1.0.9 原生配置复用 buyer 字段：实名票写购票人 ID，非实名票写购票数量。
        "buyer": ",".join(buyer_ids) if requires_buyer else str(_number(job.count)),
        "notice": {"noticetype": [1]},
    }


@dataclass
class _Handle:
    proc: subprocess.Popen
    job: Job
    stdout_lines: list[str] = field(default_factory=list)
    out_cursor: int = 0
    reader_done: bool = False
    lock: threading.Lock = field(default_factory=threading.Lock)
    countdown_header: str = ""


class CppTicketDriver(Driver):
    """按 Biliticket 模式生成完整配置，启动后选择“继续抢票”。"""

    program = "cppticket"

    def __init__(self):
        self.binary = cppticket_binary()
        self.privacy_blocker = cppticket_privacy_blocker()

    def prepare(self, job: Job) -> str:
        workdir = self.workdir(job)
        if not os.path.isfile(self.binary) or not os.access(self.binary, os.X_OK):
            raise FileNotFoundError(f"CPPTICKET_BINARY 不可执行: {self.binary}")
        if not os.path.isfile(self.privacy_blocker):
            raise FileNotFoundError(f"CPPTICKET_PRIVACY_BLOCKER 不存在: {self.privacy_blocker}")
        config_path = os.path.join(workdir, "cpp_config.json")
        with open(config_path, "w", encoding="utf-8") as stream:
            json.dump(cppticket_config(job), stream, ensure_ascii=False)
        os.chmod(config_path, 0o600)
        return workdir

    def start(self, job: Job, slot_idx: int = 0) -> object:
        workdir = self.workdir(job)
        env = os.environ.copy()
        inherited = str(env.get("LD_PRELOAD") or "").strip()
        env["LD_PRELOAD"] = f"{self.privacy_blocker}:{inherited}" if inherited else self.privacy_blocker
        proc = subprocess.Popen(
            [self.binary], cwd=workdir, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=False,
            bufsize=-1, env=env, start_new_session=True,
        )
        handle = _Handle(proc=proc, job=job)
        threading.Thread(target=self._read_stdout, args=(handle,), daemon=True).start()
        if proc.stdin:
            try:
                proc.stdin.write(b"1\n")
                proc.stdin.flush()
            except (BrokenPipeError, OSError):
                pass
        return handle

    @staticmethod
    def _read_stdout(handle: _Handle) -> None:
        try:
            if handle.proc.stdout:
                decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
                pending = ""
                read_chunk = getattr(handle.proc.stdout, "read1", handle.proc.stdout.read)
                while True:
                    raw = read_chunk(4096)
                    if not raw:
                        break
                    pending += decoder.decode(raw)
                    pending = CppTicketDriver._drain_terminal_frames(handle, pending)
                pending += decoder.decode(b"", final=True)
                if pending:
                    CppTicketDriver._record_terminal_frame(handle, pending)
                CppTicketDriver._flush_countdown_header(handle)
        finally:
            handle.reader_done = True

    @staticmethod
    def _drain_terminal_frames(handle: _Handle, pending: str) -> str:
        """保留 cppticket 的 \r 覆盖帧，不让 TextIO 把它翻译成独立换行。"""
        while True:
            positions = [position for position in (pending.find("\r"), pending.find("\n")) if position >= 0]
            if not positions:
                return pending
            position = min(positions)
            frame, pending = pending[:position], pending[position + 1:]
            CppTicketDriver._record_terminal_frame(handle, frame)

    @staticmethod
    def _record_terminal_frame(handle: _Handle, frame: str) -> None:
        text = clean_terminal_output(frame)
        if not text:
            return
        header = _COUNTDOWN_HEADER.fullmatch(text)
        with handle.lock:
            if header:
                handle.countdown_header = header.group(1).strip()
                return
            if handle.countdown_header:
                if _COUNTDOWN_VALUE.fullmatch(text):
                    handle.stdout_lines.append(f"{handle.countdown_header}\r{text}")
                    return
                handle.stdout_lines.append(handle.countdown_header)
                handle.countdown_header = ""
            handle.stdout_lines.append(text)

    @staticmethod
    def _flush_countdown_header(handle: _Handle) -> None:
        with handle.lock:
            if handle.countdown_header:
                handle.stdout_lines.append(handle.countdown_header)
                handle.countdown_header = ""

    @staticmethod
    def _text(handle: _Handle) -> str:
        with handle.lock:
            return "\n".join(handle.stdout_lines)

    def poll(self, handle: object) -> tuple[RunState, Optional[AttemptResult]]:
        h: _Handle = handle  # type: ignore[assignment]
        text = self._text(h)
        if any(marker in text for marker in SUCCESS_MARKERS):
            if h.proc.poll() is None:
                kill_process_tree([h.proc.pid], graceful=True)
            return RunState.DONE, parse_target_output(
                text, h.proc.poll() or 0, h.job, success_keywords=SUCCESS_MARKERS,
            )
        if any(marker in text for marker in FAILURE_MARKERS):
            if h.proc.poll() is None:
                kill_process_tree([h.proc.pid], graceful=True)
            return RunState.DONE, parse_target_output(
                text, h.proc.poll() or 1, h.job, success_keywords=SUCCESS_MARKERS,
            )
        if h.proc.poll() is None:
            return RunState.RUNNING, None
        return RunState.DONE, parse_target_output(
            text, h.proc.returncode or 1, h.job, success_keywords=SUCCESS_MARKERS,
        )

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
        self.cancel(handle, graceful=False)

    def new_output(self, handle: object) -> list:
        h: _Handle = handle  # type: ignore[assignment]
        with h.lock:
            lines = h.stdout_lines[h.out_cursor:]
            h.out_cursor = len(h.stdout_lines)
        return lines
