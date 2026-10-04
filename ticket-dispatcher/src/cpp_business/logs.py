"""CPP 黑盒日志的终端覆盖语义。"""
from __future__ import annotations

import re


_COUNTDOWN_VALUE = re.compile(r"^(?:\d+\s*天\s*)?\d{1,3}:\d{2}:\d{2}$")
_COUNTDOWN_LINE = re.compile(
    r"^(.*开票时间为\s*[:：][\s\S]*?[,，]\s*距离开票还有\s*[:：])"
    r"(?:\s*((?:\d+\s*天\s*)?\d{1,3}:\d{2}:\d{2}))?\s*$"
)


def countdown_parts(value: str) -> tuple[str, str] | None:
    """返回 cppticket 原生倒计时的提示和当前值，不改写原始文案。"""
    match = _COUNTDOWN_LINE.match(str(value or "").strip())
    if not match:
        return None
    return match.group(1).strip(), str(match.group(2) or "").strip()


def is_countdown_value(value: str) -> bool:
    return bool(_COUNTDOWN_VALUE.fullmatch(str(value or "").strip()))


def collapse_cpp_countdown_lines(lines: list[str]) -> list[str]:
    """模拟直接终端覆盖：连续倒计时只保留最新一帧。"""
    source = [str(line).strip() for line in lines if str(line).strip()]
    result: list[str] = []
    countdown_index = -1
    index = 0
    while index < len(source):
        line = source[index]
        parts = countdown_parts(line)
        if not parts:
            countdown_index = -1
            result.append(line)
            index += 1
            continue
        header, countdown = parts
        if not countdown and index + 1 < len(source) and is_countdown_value(source[index + 1]):
            countdown = source[index + 1].strip()
            index += 1
        # 原生终端在一行内用回车覆盖倒计时值；Web 端也保留同一行。
        collapsed = f"{header} {countdown}" if countdown else header
        if countdown_index >= 0:
            result[countdown_index] = collapsed
        else:
            countdown_index = len(result)
            result.append(collapsed)
        index += 1
    return result
