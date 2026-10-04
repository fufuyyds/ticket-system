"""Driver 工厂。

内置 DryRunDriver（端到端验证用），并注册 BHYG、Biliticket 生产适配器。
其他 Driver 仍可通过 register_driver() 注册：
  from src.driver import register_driver
  from .my_driver import MyDriver
  register_driver("my_program", MyDriver)

详见 docs/driver_development.md。
"""
from __future__ import annotations
import logging
from typing import Type

from .base import Driver
from .bhyg import BhygDriver
from .biliticket import BiliticketDriver
from .cppticket import CppTicketDriver
from .dryrun import DryRunDriver

_DRIVERS: dict[str, Type[Driver]] = {
    "dryrun": DryRunDriver,
    "bhyg": BhygDriver,
    "biliticket": BiliticketDriver,
    "cppticket": CppTicketDriver,
}


def register_driver(program: str, cls: Type[Driver]) -> None:
    """注册自定义 Driver。program 名称全局唯一，后注册覆盖先注册。"""
    _DRIVERS[program.lower()] = cls


def has_driver(program: str) -> bool:
    """判断 program 是否已注册。"""
    return (program or "").lower() in _DRIVERS


def list_drivers() -> list[str]:
    """返回已注册 Driver 名称。"""
    return sorted(_DRIVERS)


def get_driver(program: str, force_dryrun: bool = False) -> Driver:
    """获取驱动实例。DRYRUN=1 环境变量或 force_dryrun=True 时强制用 DryRunDriver。"""
    import os
    if force_dryrun or os.environ.get("DRYRUN") == "1":
        return DryRunDriver()
    cls = _DRIVERS.get((program or "").lower())
    if cls is None:
        logging.getLogger("driver").error("未知 program=%s，拒绝回退 dryrun", program)
        raise ValueError(f"未知 Driver program={program!r}，请使用已注册 Driver：{', '.join(list_drivers())}")
    return cls()
