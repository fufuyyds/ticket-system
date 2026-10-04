"""BHYG Converter：把 dispatcher Job 转成 BHYG 可直接运行的配置。"""
from __future__ import annotations

import json
import logging
import os
import textwrap

log = logging.getLogger("converter.bhyg")


RUNNER_FILENAME = "run_bhyg_job.py"
CONFIG_FILENAME = "bhyg_job.json"


def _normalize_cookie(cookie: dict) -> dict:
    """兼容前端扫码/手填保存的 cookie 字段名。"""
    return {
        "SESSDATA": cookie.get("SESSDATA") or cookie.get("sess_data") or "",
        "bili_jct": cookie.get("bili_jct") or cookie.get("csrf") or "",
        "DedeUserID": str(cookie.get("DedeUserID") or cookie.get("dede_user_id") or ""),
    }


class BhygConverter:
    """生成 BHYG runner 所需的 JSON 配置和启动脚本。"""

    def convert(self, job, output_dir: str) -> None:
        account = job.account or {}
        buyers = [dict(b) for b in job.buyers]
        cookie = _normalize_cookie(account.get("cookie") or {})
        uid = int(account.get("uid") or cookie.get("DedeUserID") or 0)
        if uid and not cookie["DedeUserID"]:
            cookie["DedeUserID"] = str(uid)
        for buyer in buyers:
            if uid and not buyer.get("uid"):
                buyer["uid"] = uid

        # BHYG 的 pay_money 是单张票价格；dispatcher 里同字段由前端按票档价格传入。
        config = {
            "job_id": job.job_id,
            "task_id": job.task_id,
            "account": {
                "uid": uid,
                "username": account.get("username") or "",
                "cookie": cookie,
                "proxy": account.get("proxy") or "",
            },
            "target": {
                "project_id": int(job.project_id),
                "screen_id": int(job.screen_id),
                "sku_id": int(job.sku_id),
                "count": int(job.count),
                "pay_money": int(job.pay_money),
                "sale_start_time": int(float(job.deadline or 0)),
                "ticket_name": " ".join(
                    p for p in [job.task_id, job.screen_name, job.sku_desc] if p
                ) or f"project-{job.project_id}",
            },
            "buyers": buyers,
            "action": job.action,
            "id_bind": int(job.id_bind),
            "contact": {
                "name": job.contact_name,
                "tel": job.contact_tel,
            },
            "prefill_phone": job.prefill_phone,
            "push_config": job.push_config or {"push_actions": []},
            "options": {
                "order_interval": float(job.retry_interval),
                "check_stock_interval": float(job.check_interval),
                "enable_check_stock": bool(job.enable_check_stock),
                "stock_check_available_dalay": float(job.stock_check_available_delay),
                "after_sale_begin_delay": float(job.after_sale_begin_delay),
                "delta": float(job.delta),
                "debug": bool(job.debug),
            },
        }

        config_path = os.path.join(output_dir, CONFIG_FILENAME)
        with open(config_path, "w", encoding="utf-8") as f:
            json.dump(config, f, ensure_ascii=False, indent=2)

        runner_path = os.path.join(output_dir, RUNNER_FILENAME)
        with open(runner_path, "w", encoding="utf-8") as f:
            f.write(_runner_source())

        log.info("[%s] BHYG 配置已生成 -> %s", job.job_id, config_path)


def _runner_source() -> str:
    """返回在 per-job workdir 内执行的 BHYG 启动器源码。"""
    return textwrap.dedent(
        r'''
        #!/usr/bin/env python3
        """由 ticket-dispatcher 生成：非交互式启动 BHYG。"""
        from __future__ import annotations

        import base64
        import json
        import os
        import sys
        import time

        from Crypto.Cipher import AES
        from Crypto.Util.Padding import pad


        WORKDIR = os.path.abspath(os.path.dirname(__file__))
        CONFIG_PATH = os.path.join(WORKDIR, "bhyg_job.json")


        def _load_job_config() -> dict:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                return json.load(f)


        def _encrypt_aes(machine_id: str, data: str) -> str:
            import hashlib

            key = hashlib.md5(machine_id.encode()).hexdigest().encode()[:16]
            cipher = AES.new(key, AES.MODE_CBC, key)
            encrypted = cipher.encrypt(pad(data.encode(), AES.block_size))
            return "BHYGENC" + base64.b64encode(encrypted).decode()


        def _set_cookie(client, name: str, value: str, domain: str = ".bilibili.com") -> None:
            if value:
                client.session.cookies.set(name, value, domain=domain, path="/")


        def _write_bhyg_state(job_cfg: dict, bhyg_root: str) -> None:
            sys.path.insert(0, bhyg_root)
            import security
            from bilibili_util import BilibiliClient

            os.chdir(WORKDIR)
            os.makedirs("bhyg_config", exist_ok=True)

            account = job_cfg["account"]
            target = job_cfg["target"]
            options = job_cfg.get("options", {})
            cookie = account.get("cookie") or {}
            uid = int(account.get("uid") or cookie.get("DedeUserID") or 0)
            if uid <= 0:
                raise RuntimeError("BHYG 运行需要账号 uid 或 DedeUserID")
            if not cookie.get("SESSDATA"):
                raise RuntimeError("BHYG 运行需要 SESSDATA")

            client = BilibiliClient()
            client.init_show_cookies()
            _set_cookie(client, "SESSDATA", cookie.get("SESSDATA", ""))
            _set_cookie(client, "bili_jct", cookie.get("bili_jct", ""))
            _set_cookie(client, "DedeUserID", str(uid))
            client.uid = str(uid)
            is_login, login_data = client.check_login()
            if not is_login:
                raise RuntimeError("BHYG 登录态校验失败，请刷新账号 cookie")
            client.username = (login_data or {}).get("uname", account.get("username", ""))

            machine_id = security.get_machine_id()
            session = _encrypt_aes(machine_id, client.save())
            with open(f"bhyg_config/bhyg_user_{uid}.sba", "w", encoding="utf-8") as f:
                f.write(session)

            buyer_list = job_cfg.get("buyers") or []
            for buyer in buyer_list:
                if uid and not buyer.get("uid"):
                    buyer["uid"] = uid
            id_bind = int(job_cfg.get("id_bind", 1))
            contact_cfg = job_cfg.get("contact") or {}
            contact = buyer_list[0] if buyer_list else {}
            contact_name = contact_cfg.get("name") or contact.get("name", "")
            contact_tel = contact_cfg.get("tel") or contact.get("tel", "")
            bhyg_config = {
                "uid": uid,
                "project_id": int(target["project_id"]),
                "screen_id": int(target["screen_id"]),
                "sku_id": int(target["sku_id"]),
                "count": int(target["count"]),
                "pay_money": int(target["pay_money"]),
                "sale_start_time": int(target.get("sale_start_time") or 0),
                "ticket_name": target.get("ticket_name") or f"project-{target['project_id']}",
                "order_type": 1,
                "id_bind": id_bind,
                "id_buyer": buyer_list if id_bind in (1, 2) else [],
                "uid_buyer": {str(b.get("id")): int(b.get("uid") or uid) for b in buyer_list} if id_bind in (1, 2) else {},
                "buyer": contact_name if id_bind == 0 else (contact_cfg.get("name") or ""),
                "tel": contact_tel if id_bind == 0 else (contact_cfg.get("tel") or ""),
                "hotProject": bool(job_cfg.get("hotProject", False)),
                "project_buyer_info": job_cfg.get("project_buyer_info", ""),
                "is_changfan": bool(job_cfg.get("is_changfan", False)),
                "enable_check_stock": bool(options.get("enable_check_stock", False)),
                "order_interval": float(options.get("order_interval", 0.3)),
                "check_stock_interval": float(options.get("check_stock_interval", 3.0)),
                "stock_check_available_dalay": float(options.get("stock_check_available_dalay", 0)),
                "after_sale_begin_delay": float(options.get("after_sale_begin_delay", 0)),
                "delta": float(options.get("delta", 0.05)),
                "push_config": job_cfg.get("push_config") or {"push_actions": []},
                "lang": "zh_CN",
            }
            if job_cfg.get("prefill_phone"):
                bhyg_config["phone"] = str(job_cfg["prefill_phone"])
            proxy = account.get("proxy")
            if proxy:
                bhyg_config["ip"] = proxy
            if job_cfg.get("linkgood_id"):
                bhyg_config["linkgood_id"] = int(job_cfg["linkgood_id"])
                bhyg_config["is_changfan"] = True

            with open("bhyg_config/config.sba", "w", encoding="utf-8") as f:
                f.write(_encrypt_aes(machine_id, json.dumps(bhyg_config, ensure_ascii=False)))


        class _AutoAnswer:
            def __init__(self, value):
                self.value = value

            def ask(self):
                return self.value


        def _patch_questionary(uid: int) -> None:
            import questionary

            questionary.select = lambda *args, **kwargs: _AutoAnswer(str(uid))
            questionary.confirm = lambda *args, **kwargs: _AutoAnswer(True)


        def _patch_success_exit(client) -> None:
            original = client.do_order_create

            def wrapped_do_order_create(*args, **kwargs):
                ok = original(*args, **kwargs)
                if ok:
                    print("[ticket-dispatcher] BHYG order_create_success", flush=True)
                    sys.exit(0)
                return ok

            client.do_order_create = wrapped_do_order_create


        def _set_debug_mode(client, enabled: bool) -> None:
            from loguru import logger

            client.DEBUG = bool(enabled)
            logger.remove()
            logger.add(
                "bhyg_logs/BHYG_{time:YYYY-MM-DD_HH-mm-ss}.log",
                level="DEBUG",
                format="<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | <cyan>{function}</cyan> | <level>{level: <8}</level> | <level>{message}</level>",
            )
            if client.DEBUG:
                logger.add(
                    sys.stdout,
                    level="DEBUG",
                    format="<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | <cyan>"
                    + client.machine_id[:7]
                    + "</cyan> | <magenta>本地调试模式</magenta> | <cyan>{function}</cyan> | <level>{level: <8}</level> | <level>{message}</level>",
                )
                logger.success("Debug mode is ON")
            else:
                logger.add(
                    sys.stdout,
                    level="INFO",
                    format="<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | <cyan>"
                    + client.machine_id[:7]
                    + "</cyan> | <magenta>云抢票</magenta> | <level>{level: <8}</level> | <level>{message}</level>",
                )


        def _hydrate_project_flags(client, job_cfg: dict) -> None:
            try:
                cfg = client.config
                resp = client.client.get(
                    "https://show.bilibili.com/api/ticket/project/getV2?version=134&id={}".format(
                        cfg["project_id"]
                    )
                )
                if resp.get("code") == 0:
                    data = resp.get("data") or {}
                    cfg["hotProject"] = data.get("hotProject", cfg.get("hotProject", False))
                    cfg["project_buyer_info"] = data.get("buyer_info", cfg.get("project_buyer_info", ""))
                    cfg["id_bind"] = data.get("id_bind", cfg.get("id_bind", 1))
                    if int(cfg.get("id_bind", 1)) == 0:
                        contact = job_cfg.get("contact") or {}
                        cfg["id_buyer"] = []
                        cfg["uid_buyer"] = {}
                        cfg["buyer"] = contact.get("name") or cfg.get("buyer", "")
                        cfg["tel"] = contact.get("tel") or cfg.get("tel", "")
                    elif not cfg.get("id_buyer"):
                        cfg["id_buyer"] = job_cfg.get("buyers") or []
                    client.save_config()
            except Exception as exc:
                print(f"[ticket-dispatcher] 获取项目扩展信息失败，使用已生成配置: {exc}", flush=True)


        def main() -> None:
            job_cfg = _load_job_config()
            bhyg_root = os.path.abspath(
                os.environ.get(
                    "BHYG_ROOT",
                    os.path.join(os.path.dirname(WORKDIR), "..", "..", "..", "..", "BHYG-main"),
                )
            )
            if not os.path.isdir(bhyg_root):
                raise RuntimeError(f"BHYG_ROOT 不存在: {bhyg_root}")

            _write_bhyg_state(job_cfg, bhyg_root)
            uid = int(job_cfg["account"]["uid"] or job_cfg["account"]["cookie"].get("DedeUserID") or 0)
            _patch_questionary(uid)

            sys.path.insert(0, bhyg_root)
            from api import BHYG

            os.chdir(WORKDIR)
            debug_enabled = bool(job_cfg.get("options", {}).get("debug", True))
            original_argv0 = sys.argv[0]
            if not debug_enabled:
                sys.argv[0] = "bhyg"
            try:
                client = BHYG()
            finally:
                sys.argv[0] = original_argv0
            _set_debug_mode(client, debug_enabled)
            _patch_success_exit(client)
            _hydrate_project_flags(client, job_cfg)
            print(
                "[ticket-dispatcher] 启动 BHYG job={job} action={action} project={project} screen={screen} sku={sku} buyers={buyers}".format(
                    job=job_cfg.get("job_id"),
                    action=job_cfg.get("action", "rush"),
                    project=job_cfg["target"]["project_id"],
                    screen=job_cfg["target"]["screen_id"],
                    sku=job_cfg["target"]["sku_id"],
                    buyers=",".join(str(b.get("id")) for b in job_cfg.get("buyers", [])),
                ),
                flush=True,
            )
            action = job_cfg.get("action", "rush")
            if action == "single_order":
                client.order_base = "https://show.bilibili.com"
                ok = client.do_order_create()
                if ok:
                    sys.exit(0)
                print("[ticket-dispatcher] BHYG single_order 结束但未返回订单", flush=True)
                sys.exit(1)
            client.rush_mode()
            print("[ticket-dispatcher] BHYG rush_mode 结束但未返回订单", flush=True)
            sys.exit(1)


        if __name__ == "__main__":
            main()
        '''
    ).lstrip()
