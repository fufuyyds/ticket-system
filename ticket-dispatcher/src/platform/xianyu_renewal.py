"""闲鱼网页登录续期协议；凭据只通过受域名约束的 Cookie jar 发送。"""
from __future__ import annotations

import secrets
import time
from http.cookies import CookieError, SimpleCookie

import httpx


_PASSPORT = "https://passport.goofish.com"


def _value(client: httpx.AsyncClient, name: str) -> str:
    for cookie in client.cookies.jar:
        if cookie.name == name and not cookie.is_expired() and (
            cookie.domain.lstrip(".") == "goofish.com"
            or cookie.domain.lstrip(".") == "passport.goofish.com"
        ):
            return str(cookie.value or "")
    return ""


async def renew_web_session(client: httpx.AsyncClient) -> bool:
    """依次续期网页登录 Cookie；返回是否确实收到了长登录凭据。

    每步的 Set-Cookie 由 httpx 按域、路径及删除指令合并；临时网络异常不会
    阻止后续恢复步骤。调用方必须另行校验账号，不能仅凭 HTTP 200 标记已连接。
    """
    if not _value(client, "unb"):
        return False
    common_headers = {
        "Accept": "application/json, text/plain, */*",
        "Origin": "https://www.goofish.com",
        "Referer": "https://www.goofish.com/",
    }
    steps = (
        ("/newlogin/hasLogin.do", {"appName": "xianyu", "fromSite": "77"}),
        ("/newlogin/silentHasLogin.do", {
            "documentReferer": "https://www.goofish.com/", "appName": "xianyu",
            "appEntrance": "xianyu_sdkSilent", "fromSite": "0", "ltl": "true",
        }),
        ("/ac/account/setLoginSettings.do", {
            "fromSite": "77", "appName": "xianyu", "bizEntrance": "web",
        }),
    )
    for path, params in steps:
        headers = dict(common_headers)
        data = {}
        if path.endswith("/hasLogin.do"):
            data = {
                "hid": _value(client, "unb"), "hsiz": _value(client, "cookie2"),
                "ltl": "true", "appName": "xianyu", "appEntrance": "web",
                "_csrf_token": _value(client, "_tb_token_"),
                "umidToken": _value(client, "_uab_collina") or _value(client, "cna"),
                "bizParams": "taobaoBizLoginFrom=web&renderRefer=https%3A%2F%2Fwww.goofish.com%2F",
                "mainPage": "false", "isMobile": "false", "lang": "zh_CN",
                "returnUrl": "", "fromSite": "77", "isIframe": "true",
                "documentReferer": "https://www.goofish.com/", "defaultView": "hasLogin",
                "umidTag": "SERVER", "deviceId": "",
                "pageTraceId": f"21504{int(time.time() * 1000)}{secrets.randbelow(900000) + 100000}",
            }
            xsrf = _value(client, "XSRF-TOKEN")
            if xsrf:
                headers["x-xsrf-token"] = xsrf
        elif path.endswith("/setLoginSettings.do"):
            data = {"status": "0"}
        try:
            response = await client.post(
                f"{_PASSPORT}{path}", params=params, data=data, headers=headers,
                follow_redirects=False,
            )
            if response.status_code in {403, 412, 429}:
                return False
            response.raise_for_status()
        except httpx.HTTPError:
            continue
        if path.endswith("/setLoginSettings.do"):
            # 收到删除指令或只有其他 Cookie 更新时，不冒充长登录续期成功。
            for header in response.headers.get_list("set-cookie"):
                parsed = SimpleCookie()
                try:
                    parsed.load(header)
                except CookieError:
                    continue
                token = parsed.get("havana_lgc2_77")
                if token and token.value and token["max-age"] != "0" and _value(client, "havana_lgc2_77") == token.value:
                    return True
            return False
    return False
