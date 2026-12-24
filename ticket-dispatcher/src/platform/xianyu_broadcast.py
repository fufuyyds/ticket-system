"""按商品规格群发。买家原始标识仅在服务端内存中使用，已发文字加密存储。"""
import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
import hashlib
import hmac
import json
import logging
import secrets
import time

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .xianyu_chat import ChatError, open_chat, read_picture, upload_picture

broadcast_router = APIRouter(prefix="/broadcast")
log = logging.getLogger(__name__)
_tasks = set()
_searches = {}
_caches = {}


@dataclass
class _SellerCache:
    session: tuple[str, str]
    orders: dict = field(default_factory=dict)
    history: dict = field(default_factory=dict)
    routes: dict = field(default_factory=dict)
    refreshed: float = 0
    full_refresh: float = 0
    preview: list[dict] | None = None
    preview_at: float = 0
    preview_full_at: float = 0
    preview_page_size: int = 100
    preview_dirty: set[str] = field(default_factory=set)


def _seller_cache(repo, owner, seller, revision):
    key = (repo, owner)
    session = (seller, revision)
    cache = _caches.get(key)
    if not cache or cache.session != session:
        cache = _caches[key] = _SellerCache(session)

        def expire():
            if _caches.get(key) is cache:
                _caches.pop(key)

        asyncio.get_running_loop().call_later(300, expire)
    return cache


def _parse_order(item):
    from . import xianyu as xy

    row = xy._parse_merchant_order(item)
    if not row:
        return None
    product = item.get("itemVO") or {}
    lines = [str(line.get("value") or "").strip() for line in product.get("itemInfoLines") or []
             if isinstance(line, dict) and line.get("key") in ("规格", "商品规格", "票类")]
    spec = " / ".join(filter(None, lines)) or row["spec_value"]
    return {**row, "title": str(product.get("title") or row["item_id"]),
            "nickname": str((item.get("buyerInfoVO") or {}).get("userNick") or "").strip(),
            "buyer": str((item.get("buyerInfoVO") or {}).get("buyerId") or "").strip(),
            "spec": spec}


def _groups(orders, seller):
    products = {}
    skipped = 0
    for row in orders:
        item, buyer, spec = row["item_id"], row["buyer"], row["spec"]
        if row["status"] != "pending_ship":
            continue
        if not (item.isdigit() and buyer.isdigit() and buyer not in ("0", seller) and spec):
            skipped += 1
            continue
        product = products.setdefault(item, {"title": row["title"], "groups": {}, "names": {}})
        product["names"].setdefault(buyer, row["nickname"] or "买家尾号 " + buyer[-4:])
        buyers = product["groups"].setdefault(spec, {})
        buyers.setdefault(buyer, set()).add(row["order_id"])
    return products, skipped


@asynccontextmanager
async def _seller_session(repo, owner):
    from . import xianyu as xy

    async with xy._session_operation_lock(repo, owner):
        try:
            cookies, revision = repo.load_session_cookies(owner)
            if not cookies:
                raise HTTPException(409, "请先在「闲鱼账号」扫码登录本人账号")
            async with xy._client_from_cookie_records(cookies) as client:
                seller = xy._cookie_value(client, "unb")
                if not seller.isdigit():
                    raise HTTPException(409, "无法识别闲鱼卖家，请重新扫码")
                yield client, seller, _seller_cache(repo, owner, seller, revision)
        except xy.XianyuSessionExpired:
            raise HTTPException(409, "闲鱼登录已失效，请重新扫码") from None
        except (xy.XianyuUpstreamError, httpx.HTTPError):
            raise HTTPException(502, "读取闲鱼订单失败，请检查登录状态后重试") from None


async def _catalog(client, seller, cache, *, force=False, retry_read=False):
    from . import xianyu as xy
    from .xianyu_order_preview import _read_preview_page

    now = time.monotonic()
    request_page = _read_preview_page if retry_read else None
    result = None
    try:
        if not force and cache.refreshed and now - cache.full_refresh < 120:
            if now - cache.refreshed < 30:
                return _groups(cache.orders.values(), seller)
            # 增量更新最新订单。总数或分页边界对不上时回退到完整读取。
            page = await xy._fetch_merchant_orders(
                client, "all", max_pages=1, page_size=100,
                parse_order=_parse_order, request_page=request_page,
            )
            recent = {row["order_id"]: row for row in page["orders"]}
            merged = recent | {k: v for k, v in cache.orders.items() if k not in recent}
            if recent and len(merged) == page["total_count"] and recent.keys() & cache.orders.keys():
                cache.orders = merged
                cache.refreshed = now
                return _groups(merged.values(), seller)
        result = await xy._fetch_merchant_orders(
            client, "all", max_pages=100, page_size=100,
            parse_order=_parse_order, request_page=request_page,
        )
    except xy.XianyuMerchantSystemError:
        cache.refreshed = 0
        if not retry_read:
            raise
        log.warning("闲鱼群发目录读取重试失败，改用默认分页重新读取")

    if result is None or (not result["truncated"] and result["total_count"] > len(result["orders"])):
        # 降级时重新翻页，避免混合不同分页结果。
        result = await xy._fetch_merchant_orders(client, "all", max_pages=100, parse_order=_parse_order)
    if result["truncated"] or result["total_count"] > len(result["orders"]):
        cache.refreshed = 0
        raise HTTPException(409, "卖家订单列表不完整，请稍后刷新")
    cache.orders = {row["order_id"]: row for row in result["orders"]}
    cache.refreshed = cache.full_refresh = time.monotonic()
    return _groups(cache.orders.values(), seller)


def _signature(repo, owner, seller, item, spec, buyers, stamp):
    rows = sorted((key, sorted(ids)) for key, ids in buyers.items())
    data = json.dumps(["broadcast-v1", owner, seller, item, spec, rows, stamp]).encode()
    return hmac.digest(repo.secret, data, "sha256").hex()


@broadcast_router.get("/catalog")
async def catalog(request: Request, force: bool = False):
    from . import xianyu as xy

    user = xy._request_admin(request)
    repo, owner = xy._repository_for(user), int(user["id"])
    async with _seller_session(repo, owner) as (client, seller, cache):
        products, skipped = await _catalog(client, seller, cache, force=force, retry_read=True)
        stamp = int(time.time())
        items = []
        for item, product in products.items():
            specs = [{
                "label": spec, "orders": sum(map(len, buyers.values())), "count": len(buyers),
                "token": _signature(repo, owner, seller, item, spec, buyers, stamp),
            } for spec, buyers in product["groups"].items()]
            items.append({"item_id": item, "title": product["title"], "specs": specs})
        return {"items": items, "skipped": skipped, "stamp": stamp,
                "account": repo.status(owner)["account_name"]}


class Audience(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    item_id: str = Field(pattern=r"^[0-9]{1,32}$")
    spec: str = Field(min_length=1, max_length=512)
    stamp: int
    token: str = Field(pattern=r"^[0-9a-f]{64}$")


class Search(Audience):
    keyword: str = Field(min_length=1, max_length=80)


class Broadcast(Audience):
    exclude: set[str] = Field(default_factory=set, max_length=10000)
    text: str = Field(default="", max_length=1000)
    image: str = Field(default="", max_length=7_000_100)


def _latest(db, owner):
    row = db.execute(
        "SELECT id,title,spec,created,state,total,sent,note FROM xianyu_broadcasts "
        "WHERE owner=? ORDER BY created DESC,rowid DESC LIMIT 1", (owner,),
    ).fetchone()
    return dict(row) if row else None


def _expire(db, owner):
    db.execute(
        "UPDATE xianyu_broadcasts SET state='stopped',note='群发中断，请核对闲鱼聊天记录后再操作' "
        "WHERE owner=? AND state='running' AND updated<?", (owner, int(time.time()) - 180),
    )


@broadcast_router.get("/latest")
def latest(request: Request):
    from . import xianyu as xy

    user = xy._request_admin(request)
    repo, owner = xy._repository_for(user), int(user["id"])
    with repo._connect() as db:
        _expire(db, owner)
        return {"job": _latest(db, owner)}


def _reserve(repo, owner, seller, body, product, count):
    # 同一份预览只能使用一次。刷新名单后仍保护近期重复点击。
    now = int(time.time())
    fingerprint = hashlib.sha256(json.dumps([
        owner, seller, body.item_id, body.spec, body.text, body.image,
    ]).encode()).hexdigest()
    with repo._connect() as db:
        db.execute("BEGIN IMMEDIATE")
        _expire(db, owner)
        if db.execute("SELECT 1 FROM xianyu_broadcasts WHERE owner=? AND state='running'", (owner,)).fetchone():
            raise HTTPException(409, "当前已有群发任务，请等待完成")
        if db.execute(
            "SELECT 1 FROM xianyu_broadcasts WHERE id=? OR (fingerprint=? AND created>?)",
            (body.token, fingerprint, now - 300),
        ).fetchone():
            raise HTTPException(409, "该名单已提交或 5 分钟内已发送相同内容，请先核对群发结果")
        db.execute(
            "INSERT INTO xianyu_broadcasts(id,owner,fingerprint,created,updated,state,title,spec,total) "
            "VALUES(?,?,?,?,?,'running',?,?,?)",
            (body.token, owner, fingerprint, now, now, product["title"], body.spec, count),
        )
        return _latest(db, owner)


def _progress(repo, token, sent, state, note=""):
    with repo._connect() as db:
        return db.execute(
            "UPDATE xianyu_broadcasts SET sent=?,state=?,note=?,updated=? WHERE id=? AND state='running'",
            (sent, state, note, int(time.time()), token),
        ).rowcount


async def _has_pending_order(client, body, buyer, order_ids):
    from . import xianyu as xy

    for order_id in sorted(order_ids):
        result = await xy._merchant_mtop_request(client, {
            "pageNumber": 1, "rowsPerPage": 30, "orderIds": order_id,
            "queryCode": "ALL", "orderSearchParam": "{}",
        })
        module = (result.get("data") or {}).get("module") or {}
        for item in module.get("items") or []:
            order = _parse_order(item)
            if order and (order["order_id"], order["status"], order["buyer"], order["item_id"], order["spec"]) == (
                order_id, "pending_ship", buyer, body.item_id, body.spec,
            ):
                return True
    return False


async def _deliver(repo, owner, seller, recipients, body, picture, credentials, routes):
    from . import xianyu as xy

    sent = 0
    skipped = 0
    note = "群发中断，请核对聊天记录"
    stage = "连接闲鱼"
    try:
        async with xy._client_from_cookie_records(credentials) as client:
            async with open_chat(client, seller) as chat:
                messages = []
                if body.text:
                    messages.append({"contentType": 1, "text": {"text": body.text}})
                if picture:
                    stage = "上传图片"
                    messages.append(await upload_picture(client, picture))
                for index, (buyer, order_ids) in enumerate(recipients, 1):
                    stage = "核对发送账号"
                    current = repo.load_cookies(owner) or []
                    if not any(c["name"] == "unb" and str(c["value"]) == seller for c in current):
                        raise ChatError("登录账号已更换或退出")
                    if not _progress(repo, body.token, sent, "running"):
                        return
                    stage = "复查待发货订单"
                    if not await _has_pending_order(client, body, buyer, order_ids):
                        skipped += 1
                        continue
                    stage = "建立买家会话"
                    cid = routes.get((buyer, body.item_id)) or await chat.conversation(buyer, body.item_id)
                    for msg in messages:
                        stage = "发送文字" if msg["contentType"] == 1 else "发送图片"
                        await chat.send(buyer, cid, msg)
                        if msg["contentType"] == 1:
                            stage = "记录文字回执"
                            _record_text(repo, owner, seller, buyer, body)
                    sent += 1
                    _progress(repo, body.token, sent, "running")
                    if index < len(recipients):
                        await asyncio.sleep(1)
        note = ""
    except ChatError as exc:
        note = f"{stage}失败，{exc}"
    except Exception as exc:
        log.warning("群发停止，阶段 %s，异常类型 %s", stage, type(exc).__name__)
        note = f"{stage}时未收到有效确认"
    finally:
        if note:
            note += "。已停止，请先核对闲鱼聊天记录，避免重复发送。"
        state = "stopped" if note else "completed"
        if skipped:
            note += f"已跳过 {skipped} 位当前没有该规格待发货订单的买家。"
        _progress(repo, body.token, sent, state, note)


async def _verified(repo, owner, client, seller, body, cache, *, force=False):
    if not 0 <= time.time() - body.stamp <= 600:
        raise HTTPException(409, "名单已过期，请刷新商品并重新确认")
    products, _ = await _catalog(client, seller, cache, force=force)
    product = products.get(body.item_id)
    buyers = product["groups"].get(body.spec) if product else None
    if not buyers or not hmac.compare_digest(
        body.token, _signature(repo, owner, seller, body.item_id, body.spec, buyers, body.stamp),
    ):
        raise HTTPException(409, "账号或买家名单有变化，请刷新商品并重新确认")
    return product, buyers


def _alias(repo, scope, buyer):
    return hmac.digest(repo.secret, f"recipient:{scope}:{buyer}".encode(), "sha256").hex()


def _record_text(repo, owner, seller, buyer, body):
    # 单独保存已确认的文字，避免随后发图失败导致下次重复通知。
    key = _alias(repo, f"{owner}:{seller}", buyer)
    purpose = f"sent-text:{key}:{body.token}".encode()
    encrypted = repo._encrypt_blob(body.text.encode(), purpose)
    with repo._connect() as db:
        db.execute("INSERT INTO xianyu_sent_texts(job_id,recipient,sent_at,ciphertext) VALUES(?,?,?,?)",
                   (body.token, key, int(time.time()), encrypted))


def _local_hits(repo, owner, seller, buyers, keyword):
    hits = {}
    with repo._connect() as db:
        for buyer in buyers:
            key = _alias(repo, f"{owner}:{seller}", buyer)
            for row in db.execute("SELECT * FROM xianyu_sent_texts WHERE recipient=? ORDER BY sent_at DESC", (key,)):
                purpose = f"sent-text:{key}:{row['job_id']}".encode()
                text = repo._decrypt_blob(row["ciphertext"], purpose).decode()
                if keyword.casefold() in text.casefold():
                    hits[buyer] = (text, row["sent_at"])
                    break
    return hits


def _match(row, keyword, hit, source):
    text, stamp = hit
    start = max(0, text.casefold().find(keyword.casefold()) - 16)
    end = start + len(keyword) + 48
    excerpt = ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")
    row.update(state="matched", source=source, time=stamp, excerpt=excerpt)


async def _scan(rows, credentials, seller, keyword, result, cache):
    from . import xianyu as xy

    try:
        async with asyncio.timeout(240), xy._client_from_cookie_records(credentials) as client:
            async with open_chat(client, seller) as chat:
                chat.history = cache.history
                chat.routes = cache.routes
                chats = await chat.existing_chats(rows)
                pending = iter(rows.items())

                async def worker():
                    for buyer, row in pending:
                        await check(buyer, row)

                async def check(buyer, row):
                    if buyer not in chats:
                        row.update(state="unknown", reason="未找到会话")
                        return
                    try:
                        for cid in chats[buyer]:
                            hit = await chat.find_sent(cid, keyword)
                            if hit:
                                _match(row, keyword, hit, "闲鱼聊天")
                                break
                        else:
                            row.update(state="clear")
                    except (KeyError, TypeError, ValueError, AttributeError):
                        row.update(state="unknown", reason="消息无法解析")

                # 单连接最多四个只读请求在途，异常时取消其他请求，未完成的标为待核实。
                async with asyncio.TaskGroup() as group:
                    for _ in range(min(4, len(rows))):
                        group.create_task(worker())
    except Exception as exc:
        log.warning("闲鱼已发消息检索未完成，异常类型 %s", type(exc).__name__)
        result["notice"] = "闲鱼记录未能全部读取，未查完的买家已默认跳过。"
    finally:
        for row in rows.values():
            if row["state"] == "pending":
                row.update(state="unknown", reason="记录未查完")
        result["done"] = True


def _snapshot(result):
    return {"id": result["id"], "done": result["done"], "notice": result.get("notice", ""),
            "checked": sum(r["state"] != "pending" for r in result["rows"]),
            "rows": result["rows"] if result["done"] else []}


def _forget(owner, search_id):
    result = _searches.get(owner)
    if result and result["id"] == search_id:
        _searches.pop(owner)
        if result.get("task"):
            result["task"].cancel()


@broadcast_router.post("/search")
async def search(body: Search, request: Request):
    from . import xianyu as xy

    user = xy._request_admin(request)
    owner, repo = int(user["id"]), xy._repository_for(user)
    async with _seller_session(repo, owner) as (client, seller, cache):
        product, buyers = await _verified(repo, owner, client, seller, body, cache)
        hits = await asyncio.to_thread(_local_hits, repo, owner, seller, buyers, body.keyword)
        rows, pending = [], {}
        for buyer, orders in buyers.items():
            row = {"key": _alias(repo, body.token, buyer), "name": product["names"][buyer],
                   "orders": sorted(o[-6:] for o in orders), "state": "pending"}
            rows.append(row)
            if buyer in hits:
                _match(row, body.keyword, hits[buyer], "后台群发")
            else:
                pending[buyer] = row
        # 仅短暂保留摘要和掩码，账号切换后不能继续读取旧结果。
        if owner in _searches:
            _forget(owner, _searches[owner]["id"])
        result = {"id": secrets.token_hex(16), "session": cache.session, "rows": rows, "done": not pending}
        _searches[owner] = result
        asyncio.get_running_loop().call_later(600, _forget, owner, result["id"])
        if pending:
            result["task"] = asyncio.create_task(
                _scan(pending, xy._cookie_records(client), seller, body.keyword, result, cache)
            )
        return _snapshot(result)


@broadcast_router.get("/search/{search_id}")
async def search_status(search_id: str, request: Request):
    from . import xianyu as xy

    user = xy._request_admin(request)
    owner, repo = int(user["id"]), xy._repository_for(user)
    result = _searches.get(owner)
    if not result or result["id"] != search_id:
        raise HTTPException(409, "检索结果已失效，请重新检索")
    async with _seller_session(repo, owner) as (_, _, cache):
        if cache.session != result["session"]:
            _forget(owner, search_id)
            raise HTTPException(409, "账号已变化，请刷新商品")
        return _snapshot(result)


@broadcast_router.post("/send")
async def send(body: Broadcast, request: Request):
    from . import xianyu as xy

    user = xy._request_admin(request)
    owner, repo = int(user["id"]), xy._repository_for(user)
    if not body.text and not body.image:
        raise HTTPException(400, "请填写文字或选择图片")
    picture = await asyncio.to_thread(read_picture, body.image)
    async with _seller_session(repo, owner) as (client, seller, cache):
        product, buyers = await _verified(repo, owner, client, seller, body, cache, force=True)
        candidates = {_alias(repo, body.token, buyer): buyer for buyer in buyers}
        if not body.exclude.issubset(candidates) or len(body.exclude) == len(candidates):
            raise HTTPException(409, "收件人为空或已变化，请重新核对")
        recipients = [(buyer, buyers[buyer]) for key, buyer in candidates.items() if key not in body.exclude]
        credentials = xy._cookie_records(client)
        job = _reserve(repo, owner, seller, body, product, len(recipients))
        task = asyncio.create_task(_deliver(repo, owner, seller, recipients, body, picture, credentials,
                                            cache.routes.copy()))
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)
        return {"job": job}
