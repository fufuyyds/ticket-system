"""Biliticket Converter：把 dispatcher Job 转成独立的 bili_config.json。"""
from __future__ import annotations

import json
import logging
import os

log = logging.getLogger("converter.biliticket")


CONFIG_FILENAME = "bili_config.json"

_COOKIE_ALIASES = {
    "sess_data": "SESSDATA",
    "csrf": "bili_jct",
    "dede_user_id": "DedeUserID",
}


def _normalize_cookies(account: dict) -> dict[str, str]:
    """保留已有 B 站 Cookie，并补齐扫码登录保存时使用的别名。"""
    source = account.get("cookie") or {}
    cookies = {
        str(key): str(value)
        for key, value in source.items()
        if value is not None and str(value) != ""
    }
    for alias, canonical in _COOKIE_ALIASES.items():
        if not cookies.get(canonical) and cookies.get(alias):
            cookies[canonical] = cookies[alias]
    uid = account.get("uid") or cookies.get("DedeUserID")
    if uid and not cookies.get("DedeUserID"):
        cookies["DedeUserID"] = str(uid)
    return cookies


class BiliticketConverter:
    """生成 Biliticket 1.3.1 可直接读取的单票配置。"""

    def convert(self, job, output_dir: str) -> None:
        if int(job.id_bind) not in (1, 2):
            raise ValueError("Biliticket 1.3.1 仅支持实名非邮寄票，请改用 BHYG")
        if not job.buyers:
            raise ValueError("Biliticket 任务至少需要一位实名购票人")
        if int(job.count) != len(job.buyers):
            raise ValueError("Biliticket 的购票数量必须与实名购票人数一致")

        account = job.account or {}
        cookies = _normalize_cookies(account)
        if not cookies.get("SESSDATA"):
            raise ValueError("Biliticket 运行需要 SESSDATA")
        if not cookies.get("bili_jct"):
            raise ValueError("Biliticket 运行需要 bili_jct")

        uid = int(account.get("uid") or cookies.get("DedeUserID") or 0)
        buyers = []
        for raw in job.buyers:
            buyer = dict(raw)
            if uid and not buyer.get("uid"):
                buyer["uid"] = uid
            buyers.append(buyer)

        count = int(job.count)
        total_price = int(job.pay_money)
        unit_price = int(getattr(job, "unit_price", 0) or 0)
        if unit_price <= 0:
            if total_price <= 0 or total_price % count:
                raise ValueError("Biliticket 无法从任务总价推导单张票价")
            unit_price = total_price // count

        config = {
            "uid": uid,
            "cookies": cookies,
            "x_risk_header": str(getattr(job, "x_risk_header", "") or ""),
            "activity_choice": job.task_id or f"项目 {job.project_id}",
            "project_id": int(job.project_id),
            "tickets": [
                {
                    "priority": 1,
                    "project_id": int(job.project_id),
                    "screen_id": int(job.screen_id),
                    "screen_name": job.screen_name or f"场次 {job.screen_id}",
                    "sku_id": int(job.sku_id),
                    "ticket_desc": job.sku_desc or f"票档 {job.sku_id}",
                    "pay_money": unit_price,
                    "hot_project": bool(getattr(job, "hot_project", False)),
                    "buyer_info": str(getattr(job, "buyer_info", "") or ""),
                    "sale_open_time": float(job.deadline),
                }
            ],
            "buyers": buyers,
            "user_count": count,
            "notice": {"noticetype": ["none"]},
        }

        path = os.path.join(output_dir, CONFIG_FILENAME)
        with open(path, "w", encoding="utf-8") as stream:
            json.dump(config, stream, ensure_ascii=False, indent=2)
        os.chmod(path, 0o600)
        log.info("[%s] Biliticket 配置已生成 -> %s", job.job_id, path)
