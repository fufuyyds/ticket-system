"""cppticket 1.0.9 终端文本与选项匹配工具。"""
from __future__ import annotations

import re


_OSC_SEQUENCE = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
_CSI_SEQUENCE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_MOJIBAKE_CSI_SEQUENCE = re.compile(r"\ufffd\[[0-?]*[ -/]*[@-~]")
_SINGLE_ESCAPE = re.compile(r"\x1b(?:[()][0-2A-Z]|[>=<]|[78DEHMNOZc])")
_TICKET_OPTION = re.compile(r"^\s*(\d+)\.\s*(.+?)(?:\s+￥|\s+开票时间|$)")
_BUYER_OPTION = re.compile(r"^\s*(\d+)\.\s*姓名：\s*(.+?)(?:\s+身份证：|$)")


def clean_terminal_output(value: str) -> str:
    """移除网页终端无法消费的 ANSI/OSC 控制序列。"""
    value = str(value or "")
    if "\r" in value:
        segments = value.split("\r")
        value = segments[-1] if segments[-1] else segments[-2]
    value = _OSC_SEQUENCE.sub("", value)
    value = _CSI_SEQUENCE.sub("", value)
    # 兼容旧 Worker 在错误字符集解码后把 ESC 保存成 U+FFFD 的历史日志。
    value = _MOJIBAKE_CSI_SEQUENCE.sub("", value)
    value = _SINGLE_ESCAPE.sub("", value)
    return value.replace("\x1b", "").strip()


def clean_terminal_text(value: str) -> str:
    """清洗完整输出，同时保留正常换行。"""
    return "\n".join(
        cleaned
        for line in str(value or "").splitlines()
        if (cleaned := clean_terminal_output(line))
    )


def _compact(value: str) -> str:
    return re.sub(r"[\s·・._\-/—－]+", "", str(value or "")).casefold()


def choose_ticket_option(output: str, ticket_name: str) -> str:
    """从 cppticket 打印的票种菜单中匹配申请票档，返回菜单编号。"""
    desired = _compact(ticket_name)
    if not desired:
        raise ValueError("CPP 申请缺少票种名称")
    candidates: list[tuple[str, str]] = []
    for line in clean_terminal_text(output).splitlines():
        match = _TICKET_OPTION.match(line)
        if match:
            candidates.append((match.group(1), _compact(match.group(2))))
    exact = [option for option, label in candidates if label == desired]
    if len(exact) == 1:
        return exact[0]
    contains = [option for option, label in candidates if desired in label or label in desired]
    if len(contains) == 1:
        return contains[0]
    raise ValueError(f"cppticket 票种菜单中无法唯一匹配：{ticket_name}")


def choose_buyer_options(output: str, buyer_names: list[str]) -> str:
    """按姓名匹配 cppticket 购票人菜单，返回逗号分隔的编号。"""
    requested = [_compact(name) for name in buyer_names if _compact(name)]
    if not requested:
        raise ValueError("CPP 申请缺少购票人")
    available: dict[str, list[str]] = {}
    for line in clean_terminal_text(output).splitlines():
        match = _BUYER_OPTION.match(line)
        if match:
            available.setdefault(_compact(match.group(2)), []).append(match.group(1))
    selected: list[str] = []
    for name in requested:
        options = available.get(name) or []
        if len(options) != 1:
            raise ValueError("cppticket 购票人菜单与申请不一致，请刷新 CPP 账号购票人")
        selected.append(options[0])
    return ",".join(selected)
