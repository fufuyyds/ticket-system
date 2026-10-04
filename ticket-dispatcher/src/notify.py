"""任务完成后统一推送（Server酱 / ft07）。

挂在 Collector：所有 worker 的结果都流经 collector，这里一处发推送 = 统一、与黑盒无关。
同步发 + 短超时 + 吞异常：推送故障**绝不**影响 collector 主链路。
Collector 已是后台线程，同步调用阻塞几百 ms 可接受。

配置在 config/settings.yaml 的 push 段：
  push:
    enabled: true
    on_success: true
    on_failure: false
    channels:
      - type: sct                    # Server酱 Turbo（GET 请求，URL 自带 key）
        url: "https://xxx.push.ft07.com/send/sctpxxx.send"
      - type: serverchan             # Server酱 经典（POST 请求，需 sendkey）
        sendkey: "SCTxxxxx"
"""
from __future__ import annotations
import logging
from urllib.parse import quote

import httpx

from .config import load_settings

log = logging.getLogger("notify")

_SCT_URL = "https://sctapi.ftqq.com/{key}.send"
_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/117.0.0.0 Safari/537.36")


class Notifier:
    """任务完成后推送器；可按任务归属动态读取管理员自己的配置。"""

    def __init__(self, cfg: dict | None = None, *, config_resolver=None):
        self.config_resolver = config_resolver
        self.cfg = cfg if cfg is not None else (
            {} if config_resolver else (load_settings().get("push") or {})
        )
        # 保留旧属性，兼容既有监控和离线测试。
        self.enabled = bool(self.cfg.get("enabled", False))
        self.on_success = bool(self.cfg.get("on_success", True))
        self.on_failure = bool(self.cfg.get("on_failure", False))
        self.channels = self.cfg.get("channels") or []

    def _config_for(self, ctx: dict | None = None) -> dict:
        if not self.config_resolver:
            return self.cfg
        owner_id = int((ctx or {}).get("owner_admin_id") or 0)
        try:
            return self.config_resolver(owner_id) or {"push_actions": []}
        except Exception as exc:  # noqa: BLE001
            log.warning("读取管理员推送配置失败: owner=%s error=%s", owner_id, exc)
            return {"push_actions": []}

    @staticmethod
    def _wants_config(cfg: dict, success: bool) -> bool:
        if "push_actions" in cfg:
            return bool(success and cfg.get("push_actions"))
        if not cfg.get("enabled", False) or not cfg.get("channels"):
            return False
        return bool(cfg.get("on_success", True) if success else cfg.get("on_failure", False))

    def wants(self, success: bool, ctx: dict | None = None) -> bool:
        """管理员推送只在抢票成功时发送；旧版全局配置继续兼容失败开关。"""
        return self._wants_config(self._config_for(ctx), success)

    def notify_result(self, result, ctx: dict | None = None) -> bool:
        """同步推送；Collector 已在后台线程，推送异常不会影响结果落库。"""
        context = dict(ctx or {})
        if result.success and not str(result.order_id or "").strip():
            log.info("成功结果尚无订单号，暂不推送: job=%s", result.job_id)
            return False
        cfg = self._config_for(context)
        if not self._wants_config(cfg, result.success):
            return False
        log.info(
            "准备推送: job=%s owner=%s success=%s order=%s",
            result.job_id,
            context.get("owner_admin_id") or 0,
            result.success,
            result.order_id,
        )
        return self._run(result, context, cfg)

    def _run(self, result, ctx: dict, cfg: dict | None = None) -> bool:
        config = cfg if cfg is not None else self._config_for(ctx)
        try:
            title, desp = self._format(result, ctx)
            actions = config.get("push_actions") if "push_actions" in config else None
            if actions is not None:
                log.info("推送消息: title=%s (channels=%d)", title[:60], len(actions))
                outcomes = []
                for action in actions:
                    try:
                        outcomes.append(self._send_action(action, config.get(action) or {}, title, desp, result))
                    except Exception as exc:  # noqa: BLE001
                        outcomes.append(False)
                        log.warning("推送失败 (%s): %s", action, exc, exc_info=True)
                return bool(outcomes) and all(outcomes)

            channels = config.get("channels") or []
            log.info("推送消息: title=%s (channels=%d)", title[:60], len(channels))
            outcomes = []
            for channel in channels:
                try:
                    outcomes.append(self._send_one(channel, title, desp))
                except Exception as exc:  # noqa: BLE001
                    outcomes.append(False)
                    log.warning("推送失败 (%s): %s", (channel or {}).get("type"), exc, exc_info=True)
            return bool(outcomes) and all(outcomes)
        except Exception as exc:  # noqa: BLE001
            log.warning("推送处理异常: %s", exc, exc_info=True)
            return False

    def _format(self, result, ctx: dict) -> tuple[str, str]:
        buyers = ctx.get("buyer_names") or []
        if isinstance(buyers, list):
            buyers = "、".join(str(b) for b in buyers)
        activity = ctx.get("task_id") or result.task_id or "-"
        acct = ctx.get("account_label") or "-"
        program = str(ctx.get("program") or "bhyg").strip().lower()
        tool_name = "Biliticket" if program == "biliticket" else "BHYG"
        if result.success:
            title = f"【{tool_name}】锁票成功，尽快支付"
            lines = [
                f"活动：{activity}",
                f"账号：{acct}",
                f"购票人：{buyers or '-'}",
                f"订单号：{result.order_id}",
            ]
        else:
            title = f"【{tool_name}】抢票失败"
            lines = [
                f"活动：{activity}",
                f"账号：{acct}",
                f"购票人：{buyers or '-'}",
                f"原因：{result.reason or '-'}",
            ]
        return title, "\n".join(lines)

    @staticmethod
    def _plain_message(desp: str) -> str:
        return str(desp or "").replace("**", "").replace("`", "")

    @staticmethod
    def _endpoint(server: str, path: str) -> str:
        server = str(server or "").strip().rstrip("/")
        if not server.startswith(("http://", "https://")):
            raise ValueError("推送 Server 必须使用 http:// 或 https://")
        return f"{server}/{path.lstrip('/')}"

    @staticmethod
    def _payment_url(result) -> str:
        order_id = str(getattr(result, "order_id", "") or "").strip()
        if not order_id:
            return ""
        return f"https://mall.bilibili.com/neul-next/ticket/orderDetail.html?order_id={quote(order_id)}"

    def _send_action(self, action: str, cfg: dict, title: str, desp: str, result) -> bool:
        message = self._plain_message(desp)
        payment_url = self._payment_url(result)
        if action == "server_chan":
            key = str(cfg.get("send_key") or "").strip()
            if not key:
                raise ValueError("Server 酱 SendKey 不能为空")
            if key.startswith("sctp"):
                import re
                match = re.match(r"sctp(\d+)t", key)
                if not match:
                    raise ValueError("Server 酱 SendKey 格式不正确")
                url = f"https://{match.group(1)}.push.ft07.com/send/{key}.send"
            else:
                url = _SCT_URL.format(key=key)
            response = httpx.get(url, params={"title": title[:100], "desp": desp}, timeout=8)
            response.raise_for_status()
            body = response.json()
            return body.get("code", -1) == 0 or body.get("errno", -1) == 0
        if action == "pushplus":
            response = httpx.post(
                "https://www.pushplus.plus/send",
                json={"token": str(cfg.get("token") or "").strip(), "title": title[:100], "content": desp},
                timeout=8,
            )
            response.raise_for_status()
            return response.json().get("code") == 200
        if action == "bark":
            payload = {
                "title": title[:100],
                "body": message,
                "device_key": str(cfg.get("key") or "").strip(),
            }
            if payment_url:
                payload["url"] = payment_url
            if cfg.get("enhanced"):
                payload.update({"level": "critical", "call": "1", "volume": 10})
            response = httpx.post(self._endpoint(cfg.get("server"), "/push"), json=payload, timeout=8)
            response.raise_for_status()
            return True
        if action == "ntfy":
            payload = {
                "topic": str(cfg.get("topic") or "").strip(),
                "title": title[:100],
                "message": message,
                "tags": ["tada", "loudspeaker"],
                "priority": 5,
            }
            if payment_url:
                payload["click"] = payment_url
                payload["actions"] = [{"action": "view", "label": "付款", "url": payment_url}]
            response = httpx.post(self._endpoint(cfg.get("server"), "/"), json=payload, timeout=8)
            response.raise_for_status()
            return True
        if action == "gotify":
            headers = {"Authorization": f"Bearer {str(cfg.get('token') or '').strip()}"}
            payload = {"title": title[:100], "message": message}
            if payment_url:
                payload["extras"] = {"client::notification": {"click": {"url": payment_url}}}
            response = httpx.post(self._endpoint(cfg.get("server"), "/message"), headers=headers, json=payload, timeout=8)
            response.raise_for_status()
            return True
        if action in {"ob11", "milky"}:
            send_type = "group" if cfg.get("send_type") == "group" else "private"
            target_key = "group_id" if send_type == "group" else "user_id"
            headers = {"Content-Type": "application/json"}
            token = str(cfg.get("token") or "").strip()
            if token:
                headers["Authorization"] = f"Bearer {token}"
            path = (
                f"/send_{send_type}_msg"
                if action == "ob11"
                else f"/api/send_{send_type}_message"
            )
            payload = {target_key: cfg.get("send_target"), "message": message}
            response = httpx.post(self._endpoint(cfg.get("server"), path), headers=headers, json=payload, timeout=8)
            response.raise_for_status()
            try:
                return response.json().get("retcode", 0) == 0
            except Exception:  # noqa: BLE001
                return True
        raise ValueError(f"不支持的推送渠道：{action}")

    def _send_one(self, ch: dict, title: str, desp: str) -> bool:
        ctype = (ch or {}).get("type")
        if ctype == "sct":
            base_url = (ch.get("url") or "").strip()
            if not base_url:
                log.warning("sct 渠道缺 url，跳过")
                return False
            sep = "&" if "?" in base_url else "?"
            url = f"{base_url}{sep}title={quote(title[:100])}&desp={quote(desp)}"
            r = httpx.get(url, timeout=8)
            ok = False
            try:
                body = r.json()
                ok = body.get("code", -1) == 0 or body.get("errno", -1) == 0
                if not ok:
                    log.warning("sct 返回非0: code=%s errno=%s msg=%s",
                                body.get("code"), body.get("errno"), body.get("message"))
            except Exception:  # noqa: BLE001
                ok = r.status_code == 200
                if not ok:
                    log.warning("sct 响应非JSON: status=%d body=%s", r.status_code, r.text[:200])
            log.info("sct 推送 -> HTTP %s ok=%s", r.status_code, ok)
            return ok
        elif ctype == "serverchan":
            key = (ch.get("sendkey") or "").strip()
            if not key:
                log.warning("Server酱 渠道缺 sendkey，跳过")
                return False
            r = httpx.post(_SCT_URL.format(key=key),
                           data={"title": title[:100], "desp": desp}, timeout=8)
            ok = False
            try:
                body = r.json()
                ok = body.get("code", -1) == 0
                if not ok:
                    log.warning("Server酱 返回非0: code=%s errno=%s msg=%s",
                                body.get("code"), body.get("errno"), body.get("message"))
            except Exception:  # noqa: BLE001
                log.warning("Server酱 响应非JSON: status=%d body=%s", r.status_code, r.text[:200])
            log.info("Server酱 推送 -> HTTP %s ok=%s", r.status_code, ok)
            return ok
        else:
            log.warning("未知推送渠道 type=%r，跳过", ctype)
            return False
