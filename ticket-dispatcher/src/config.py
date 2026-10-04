"""配置加载。"""
from __future__ import annotations
import os
from typing import Optional

from .models import Account, Buyer, WorkerConfig
from .paths import ACCOUNTS_PATH, SETTINGS_PATH
from .timeutil import parse_deadline
from .yaml_store import load_yaml_file, update_yaml_file



def _parse_time(t) -> float:
    """解析时间为 Unix 时间戳。无 offset 的字符串默认北京时间（Bilibili 开票时间 = CST）。"""
    return parse_deadline(t)


def load_settings(path: Optional[str] = None) -> dict:
    """加载全局设置。"""
    path = path or SETTINGS_PATH
    return load_yaml_file(path, _default_settings())


def _default_settings() -> dict:
    # 降级后只剩 Worker 静态配置 + 可选代理池（无调度参数）+ 购票后推送。
    return {
        "workers": [],
        "proxy_pools": {},
        "bhyg": {
            "order_interval": 0.3,
            "after_sale_begin_delay": 0.0,
            "debug": True,
            "push_config": {"push_actions": []},
        },
        # 购票后统一推送（Collector 读取，见 src/notify.py）。默认关闭，填 sendkey 后开 enabled。
        "push": {
            "enabled": False,
            "on_success": True,    # 抢到推送
            "on_failure": False,   # 失败也推（cookie 失效等即时知道）
            "fetch_pay_url": True,  # 成功时取真实付款码链接
            "channels": [],        # [{type: serverchan, sendkey: "SCTxxxx"}]
        },
    }


def _account_from_data(acc_data: dict) -> Account:
    buyers = []
    for b in acc_data.get("buyers", []):
        buyers.append(Buyer(
                id=b["id"],
                name=b.get("name", ""),
                tel=b.get("tel", ""),
                personal_id=b.get("personal_id", ""),
                id_type=b.get("id_type", 0),
                uid=b.get("uid", ""),
        ))
    return Account(
            account_id=acc_data["account_id"],
            program=acc_data["program"],
            uid=acc_data["uid"],
            username=acc_data.get("username", ""),
            cookie=acc_data.get("cookie", {}),
            phone=acc_data.get("phone", ""),
            phone_status=acc_data.get("phone_status", "unknown"),
            buyers=buyers,
            proxy=acc_data.get("proxy", ""),
            vip_status=acc_data.get("vip_status", 0),
            vip_type=acc_data.get("vip_type", 0),
            vip_label=acc_data.get("vip_label", ""),
            vip_due_date=acc_data.get("vip_due_date", 0),
            level=int(acc_data.get("level") or 0),
            level_info=acc_data.get("level_info") or {},
            profile_known=bool(acc_data.get("profile_known", True)),
            cookie_status=acc_data.get("cookie_status", "unknown"),
            cookie_error=acc_data.get("cookie_error", ""),
            cookie_checked_at=acc_data.get("cookie_checked_at", 0.0),
            buyers_checked_at=acc_data.get("buyers_checked_at", 0.0),
            last_login_at=acc_data.get("last_login_at", 0.0),
            owner_admin_id=int(acc_data.get("owner_admin_id") or 0),
            activity_project_id=int(acc_data.get("activity_project_id") or 0),
        )


def load_accounts(path: Optional[str] = None) -> dict[str, Account]:
    """加载账号池。"""
    path = path or ACCOUNTS_PATH
    from .account_repository import AccountRepository

    accounts = {}
    for acc_data in AccountRepository(path).all_records():
        account = _account_from_data(acc_data)
        accounts[account.account_id] = account
    return accounts


def load_account(account_id: str, path: Optional[str] = None) -> Account | None:
    """按账号标识读取单条记录，避免公开请求复制和构造整个账号池。"""
    explicit_path = path
    path = path or ACCOUNTS_PATH
    from .state_backend import postgres_enabled

    # 文件 Adapter 保持原有 load_accounts seam，兼容调用方测试替身；生产
    # PostgreSQL Adapter 才走真正的主键单行查询。
    if not postgres_enabled():
        accounts = load_accounts(path) if explicit_path is not None else load_accounts()
        return accounts.get(str(account_id or ""))
    from .account_repository import AccountRepository

    selected = AccountRepository(path).get(account_id)
    return _account_from_data(selected) if isinstance(selected, dict) else None


def load_workers(settings: dict) -> list[WorkerConfig]:
    """加载 Worker 静态声明列表（降级后无 Worker 状态机；worker 自注册，本列表只给默认值）。"""
    workers = []
    for w_data in settings.get("workers", []):
        workers.append(WorkerConfig(
            worker_id=w_data["worker_id"],
            public_ip=w_data.get("public_ip", ""),
            max_slots=w_data.get("max_slots", 3),
            program=w_data.get("program", ""),
            proxy=w_data.get("proxy", ""),
            owner_admin_id=int(w_data.get("owner_admin_id") or 0),
        ))
    return workers


def save_worker_decl(decl: dict, path: Optional[str] = None) -> None:
    """新增/更新一条 worker 声明到 settings.yaml（前端「创建 worker」用）。

    声明只是「离线占位 + program/max_slots 默认值」——worker 能否被指派最终看 bus 心跳。
    decl: {worker_id, program?, max_slots?, public_ip?}
    """
    path = path or SETTINGS_PATH

    def update(settings: dict) -> dict:
        workers = settings.get("workers") or []
        wid = decl["worker_id"]
        for index, worker in enumerate(workers):
            if worker.get("worker_id") == wid:
                workers[index] = {**worker, **decl}
                break
        else:
            workers.append(decl)
        settings["workers"] = workers
        return settings

    update_yaml_file(path, _default_settings(), update)


def delete_worker_decl(worker_id: str, path: Optional[str] = None) -> bool:
    """从 settings.yaml 移除一条 worker 声明。返回是否真的删到了（不存在返回 False）。"""
    path = path or SETTINGS_PATH
    removed = False

    def update(settings: dict) -> dict:
        nonlocal removed
        workers = settings.get("workers") or []
        kept = [
            worker for worker in workers
            if worker.get("worker_id") != worker_id
        ]
        removed = len(kept) != len(workers)
        settings["workers"] = kept
        return settings

    update_yaml_file(path, _default_settings(), update)
    return removed


def load_bhyg_settings(path: Optional[str] = None) -> dict:
    """读取全局 BHYG 抢票参数。单位与 BHYG 配置一致：秒。"""
    settings = load_settings(path)
    cfg = settings.get("bhyg") or {}
    return {
        "order_interval": float(cfg.get("order_interval", 0.3)),
        "after_sale_begin_delay": float(cfg.get("after_sale_begin_delay", 0.0)),
        "debug": bool(cfg.get("debug", True)),
        "push_config": cfg.get("push_config") or {"push_actions": []},
    }


def save_bhyg_settings(params: dict, path: Optional[str] = None) -> dict:
    """保存全局 BHYG 抢票参数。单位：秒。"""
    path = path or SETTINGS_PATH

    def update(settings: dict) -> dict:
        current = settings.get("bhyg") or {}
        if "order_interval" in params:
            current["order_interval"] = max(
                0.05,
                float(params["order_interval"]),
            )
        if "after_sale_begin_delay" in params:
            current["after_sale_begin_delay"] = max(
                0.0,
                float(params["after_sale_begin_delay"]),
            )
        if "debug" in params:
            current["debug"] = bool(params["debug"])
        if "push_config" in params:
            push_config = params.get("push_config") or {
                "push_actions": [],
            }
            if (
                not isinstance(push_config, dict)
                or not isinstance(push_config.get("push_actions", []), list)
            ):
                raise ValueError(
                    "push_config 必须是 BHYG 兼容 JSON，且包含 push_actions 数组"
                )
            current["push_config"] = push_config
        settings["bhyg"] = current
        return settings

    update_yaml_file(path, _default_settings(), update)
    return load_bhyg_settings(path)
