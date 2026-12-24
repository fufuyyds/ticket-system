"""闲鱼网页版单聊。每个请求单独匹配回执，超时不重发。"""
import asyncio
import base64
import hashlib
import io
import json
import re
import secrets
import time
import uuid
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import HTTPException
from PIL import Image
from websockets.asyncio.client import connect

_APP = "444e9908a51d1cb236a27862abc769c9"
_LOGIN = "mtop.taobao.idlemessage.pc.login.token"
_UPLOAD = "https://stream-upload.goofish.com/api/upload.api"
_WEB = "https://www.goofish.com"


class ChatError(Exception):
    """仅携带可对用户展示的提示。"""


def read_picture(data_url: str):
    if not data_url:
        return None
    match = re.fullmatch(r"data:image/(jpeg|png|webp);base64,(.+)", data_url)
    if not match or len(match[2]) > 7_000_000:
        raise HTTPException(400, "请选择不超过 5 MB 的 JPG、PNG 或 WebP 图片")
    try:
        raw = base64.b64decode(match[2], validate=True)
        with Image.open(io.BytesIO(raw)) as image:
            if (image.format.lower() != match[1] or len(raw) > 5 * 1024**2
                    or image.width * image.height > 20_000_000 or getattr(image, "is_animated", False)):
                raise ValueError
            image.verify()
            # JPEG 的 verify 不会检查像素流，上传前再实际解码一次。
            with Image.open(io.BytesIO(raw)) as decoded:
                decoded.load()
            return raw, match[1], image.width, image.height
    except (ValueError, SyntaxError, OSError, Image.DecompressionBombError):
        raise HTTPException(400, "图片损坏、过大或格式不受支持，请更换静态图片") from None


async def upload_picture(client, picture):
    raw, kind, width, height = picture
    response = await client.post(
        _UPLOAD, params={"floderId": 0, "appkey": "xy_chat", "_input_charset": "utf-8"},
        files={"file": ("message." + kind, raw, "image/" + kind)},
        headers={"Origin": _WEB, "Referer": _WEB + "/"}, follow_redirects=False,
    )
    response.raise_for_status()
    payload = response.json()
    for part in (payload.get("data"), payload.get("object"), payload.get("result"), payload):
        if not isinstance(part, dict):
            continue
        url = str(part.get("url") or part.get("fileUrl") or part.get("file_url") or "")
        if url.startswith("//"):
            url = "https:" + url
        parsed = urlsplit(url)
        if parsed.scheme == "https" and (parsed.hostname or "").endswith((".alicdn.com", ".goofish.com", ".taobaocdn.com")):
            return {"contentType": 2, "image": {"pics": [{"url": url, "type": 0, "width": width, "height": height}]}}
    raise ChatError("闲鱼未确认图片上传，未发送消息")


async def _login(client, device):
    from . import xianyu as xy
    data = json.dumps({"appKey": _APP, "deviceId": device}, separators=(",", ":"))
    key = xy._MERCHANT_MTOP_APP_KEY
    for attempt in range(2):
        stamp = str(int(time.time() * 1000))
        token_cookie = xy._cookie_value(client, "_m_h5_tk")
        token = token_cookie.split("_")[0]
        sign = hashlib.md5(f"{token}&{stamp}&{key}&{data}".encode()).hexdigest()
        result = await client.post(
            f"{xy._MTOP_BASE}/{_LOGIN}/1.0/",
            params={"appKey": key, "t": stamp, "sign": sign, "api": _LOGIN, "v": "1.0",
                    "type": "originaljson", "accountSite": "xianyu", "dataType": "json",
                    "sessionOption": "AutoLoginOnly", "jsv": "2.7.2"},
            headers={"Origin": _WEB, "Referer": _WEB + "/"}, data={"data": data},
        )
        result.raise_for_status()
        payload = result.json()
        access = (payload.get("data") or {}).get("accessToken")
        if access:
            return access
        if (attempt or "TOKEN" not in xy._mtop_failure(payload).upper()
                or xy._cookie_value(client, "_m_h5_tk") == token_cookie):
            break
    raise ChatError("无法登录闲鱼消息服务，请在闲鱼确认账号状态后重试")


def _conversation_id(body):
    if isinstance(body, list):
        body = body[0] if body else None
    if not isinstance(body, dict):
        return None
    cid = body.get("cid")
    if cid and re.fullmatch(r"[\w-]+(?:@goofish)?", str(cid)):
        return str(cid).split("@")[0] + "@goofish"
    for field in ("singleChatConversation", "singleChatUserConversation", "data"):
        if field in body:
            found = _conversation_id(body[field])
            if found:
                return found
    return None


def _sent_text(model, seller, cid):
    """只识别当前卖家在指定单聊中发出的文字，不搜索买家回复和系统卡片。"""
    msg = model["message"]
    if str(msg.get("cid", cid)).split("@")[0] != cid.split("@")[0]:
        raise ChatError("会话不匹配")
    extra = msg.get("extension") or {}
    if isinstance(extra, str):
        extra = json.loads(extra)
    sender = str(extra.get("senderUserId") or msg.get("sender") or "").split("@")[0]
    if sender != seller:
        return None
    content = msg.get("content") or {}
    data = (content.get("custom") or {}).get("data")
    if data:
        content = json.loads(base64.b64decode(data))
    if str(content.get("contentType")) != "1":
        return None
    stamp = int(msg.get("createAt") or msg.get("time") or 0)
    # 闲鱼原生文字使用 text.content，网页版自定义消息使用 text.text。
    payload = content["text"]
    text = payload.get("text", payload.get("content"))
    if not isinstance(text, str):
        raise ValueError("消息文字无法解析")
    return text, stamp // 1000 if stamp > 10**12 else stamp


class Chat:
    def __init__(self, ws, seller):
        self.ws = ws
        self.sender = seller + "@goofish"
        self._pending = {}
        self._reader = None
        self._sequence = secrets.randbelow(1000)
        self._versions = {}
        self.history = {}
        self.routes = {}

    async def _read_replies(self):
        # 同一个 WebSocket 只允许一个接收者，按 mid 分发乱序回执。
        try:
            while self._pending:
                reply = json.loads(await self.ws.recv())
                mid = (reply.get("headers") or {}).get("mid")
                waiting = self._pending.pop(mid, None)
                if waiting is not None and not waiting.done():
                    waiting.set_result(reply)
        except Exception as exc:
            for waiting in self._pending.values():
                if not waiting.done():
                    waiting.set_exception(exc)
            self._pending.clear()

    async def _rpc(self, path, body=None, headers=None):
        self._sequence = (self._sequence + 1) % 1000
        mid = f"{self._sequence}{int(time.time() * 1000)} 0"
        frame = {"lwp": path, "headers": {**(headers or {}), "mid": mid}}
        if body is not None:
            frame["body"] = body
        waiting = asyncio.get_running_loop().create_future()
        self._pending[mid] = waiting
        try:
            async with asyncio.timeout(12):
                await self.ws.send(json.dumps(frame))
                if self._reader is None or self._reader.done():
                    self._reader = asyncio.create_task(self._read_replies())
                reply = await waiting
        finally:
            self._pending.pop(mid, None)
            if not waiting.done():
                waiting.cancel()
            if not self._pending and self._reader and not self._reader.done():
                self._reader.cancel()
                self._reader = None
        if str(reply.get("code")) != "200":
            raise ChatError("闲鱼未接受请求，请检查账号消息权限及发送结果")
        return reply.get("body")

    async def _history_pages(self, cid=None):
        cursor = 9007199254740991
        for _ in range(10 if cid else 40):
            if cid:
                data = await self._rpc("/r/MessageManager/listUserMessages",
                                  [cid, False, cursor, 50, False])
                key = "userMessageModels"
            else:
                data = await self._rpc("/r/Conversation/listNewestPagination", [cursor, 50])
                key = "userConvs"
            if (not isinstance(data, dict) or not isinstance(data.get(key), list)
                    or data.get("reason") or data.get("degradeFailover") in (True, "true")):
                raise ChatError("闲鱼未返回完整记录")
            more = data.get("hasMore") not in (False, 0, "0", "false")
            yield data[key], more
            if not more:
                return
            previous, cursor = cursor, data.get("nextCursor")
            if not cursor or previous == cursor:
                break
        raise ChatError("历史记录未查完")

    async def existing_chats(self, buyers):
        # 仅列出已有的双人会话。查询时绝不调用创建会话或标记已读的接口。
        found = {}
        seller = self.sender.split("@")[0]
        async for page, _ in self._history_pages():
            for entry in page:
                user_conv = entry.get("singleChatUserConversation", entry)
                conv = user_conv.get("singleChatConversation") or {}
                peers = {str(conv.get(k) or "").split("@")[0] for k in ("pairFirst", "pairSecond")}
                if seller not in peers or len(peers) != 2:
                    continue
                peer = (peers - {seller}).pop()
                cid = _conversation_id(conv)
                if peer in buyers and cid:
                    found.setdefault(peer, set()).add(cid)
                    latest = (user_conv.get("lastMessage") or {}).get("message") or {}
                    if latest.get("messageId") and user_conv.get("modifyTime"):
                        self._versions[cid] = (peer, latest["messageId"], user_conv["modifyTime"])
                    ext = conv.get("extension") or {}
                    if isinstance(ext, dict) and str(ext.get("itemSellerId")) == seller and ext.get("itemId"):
                        self.routes[peer, str(ext["itemId"])] = cid
            if len(found) == len(buyers):
                break
        return found

    async def find_sent(self, cid, keyword):
        version = self._versions.get(cid)
        cached = self.history.get(cid)
        needle = keyword.casefold()
        if version and cached and version == cached[0]:
            return next((sent for sent in cached[1] if needle in sent[0].casefold()), None)
        messages = []
        hit = None
        async for page, more in self._history_pages(cid):
            for model in page:
                sent = _sent_text(model, self.sender.split("@")[0], cid)
                if sent:
                    messages.append(sent)
                    if not hit and needle in sent[0].casefold():
                        hit = sent
            if hit and more:
                return hit
        # 只复用完整会话中的卖家文字。不缓存买家发言、图片和查询失败的结果。
        if version and sum(len(text) for text, _ in messages) <= 32000:
            if len(self.history) >= 256:
                self.history.pop(next(iter(self.history)))
            self.history[cid] = (version, messages)
        return hit

    async def conversation(self, buyer, item):
        peer = buyer + "@goofish"
        reply = await self._rpc("/r/SingleChatConversation/create", [{
            "pairFirst": peer, "pairSecond": self.sender, "bizType": "1",
            "extension": {"itemId": item}, "ctx": {"platform": "web", "appVersion": "1.0"},
        }])
        cid = _conversation_id(reply)
        if not cid:
            raise ChatError("无法确认买家会话，已停止发送")
        return cid

    async def send(self, buyer, cid, content):
        data = base64.b64encode(json.dumps(content, ensure_ascii=False).encode()).decode()
        envelope = {
            "uuid": f"-{time.time_ns() // 1_000_000}{secrets.randbelow(1000)}",
            "cid": cid, "conversationType": 1,
            "content": {"contentType": 101, "custom": {"type": 1, "data": data}},
            "redPointPolicy": 0, "extension": {"extJson": "{}"}, "mtags": {},
            "ctx": {"platform": "web", "appVersion": "1.0"}, "msgReadStatusSetting": 1,
        }
        await self._rpc("/r/MessageSend/sendByReceiverScope", [
            envelope, {"actualReceivers": [buyer + "@goofish", self.sender]},
        ])


@asynccontextmanager
async def open_chat(client, seller):
    from .xianyu import _UA
    device = f"{uuid.uuid4()}-{seller}"
    access = await _login(client, device)
    async with connect("wss://wss-goofish.dingtalk.com/", origin=_WEB,
                       user_agent_header=_UA, open_timeout=12, close_timeout=3) as ws:
        chat = Chat(ws, seller)
        await chat._rpc("/reg", headers={
            "app-key": _APP, "token": access, "did": device, "dt": "j", "ua": _UA,
            "wv": "im:3,au:3,sy:6", "sync": "0,0;0;0;", "cache-header": "app-key token ua wv",
        })
        yield chat
