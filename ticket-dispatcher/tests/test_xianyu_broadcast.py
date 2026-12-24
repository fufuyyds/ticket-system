"""群发只使用卖家本人已付款订单。网络和私信全部使用测试替身。"""
import asyncio
import base64
from contextlib import asynccontextmanager
import io
import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException
from PIL import Image
from pydantic import ValidationError

from src.platform import xianyu as xy
from src.platform import xianyu_broadcast as b
from src.platform import xianyu_chat as chat


def _item(order, buyer, spec="普票", state="待发货", item="100001", refund=False):
    return {
        "commonData": {"orderId": order, "itemId": item, "orderStatus": state, "inRefund": refund},
        "buyerInfoVO": {"buyerId": buyer, "address": "测试地址", "phone": "测试电话"},
        "itemVO": {"title": "CP33", "itemInfoLines": [{"key": "规格", "value": spec}]},
    }


def _request(owner=7):
    return SimpleNamespace(state=SimpleNamespace(admin_user={"id": owner, "role": "admin"}))


@pytest.fixture
def env(tmp_path, monkeypatch):
    repo = xy.XianyuRepository(str(tmp_path / "test.db"), secret=b"t" * 32)
    for owner in (7, 8):
        repo.save_session("卖家", str(owner), [{"name": "unb", "value": str(owner)}], owner)
    monkeypatch.setattr(xy, "_repository_for", lambda user: repo)
    items = [
        _item("a", "20001"), _item("b", "20001", state="已发货"),
        _item("c", "20002", "vip"), _item("d", "20003", "双日普票"),
        _item("e", "20004", state="已付款", refund=True), _item("f", "20005", state="交易关闭"),
        _item("g", "20006", state="待付款"), _item("h", "20007", item="100002"),
        _item("i", "20008", state="已退款"), _item("j", "20009", state="待发货", refund=True),
        _item("k", "20010", ""), _item("l", "20011", state="未知"),
        _item("m", "20012", state="已发货"), _item("n", "20013", state="交易完成"),
    ]
    calls = []

    async def fetch(client, params):
        return {"data": {"module": {"items": items, "totalCount": len(items)}}}

    class Sender:
        async def conversation(self, buyer, item):
            calls.append(("connect", buyer, item))
            return "conversation@goofish"

        async def send(self, buyer, cid, content):
            calls.append(("send", buyer, content["contentType"]))
            if content["contentType"] == 2 and sender.fail:
                raise TimeoutError

    sender = Sender()
    sender.fail = False

    @asynccontextmanager
    async def opened(client, seller):
        assert seller == "7"
        yield sender

    async def upload(client, image):
        assert image[2:] == (11, 12)
        return {"contentType": 2}

    monkeypatch.setattr(xy, "_merchant_mtop_request", fetch)
    monkeypatch.setattr(b, "open_chat", opened)
    monkeypatch.setattr(b, "upload_picture", upload)
    return SimpleNamespace(repo=repo, calls=calls, items=items, sender=sender)


def _picture(kind="png"):
    stream = io.BytesIO()
    Image.new("RGB", (11, 12)).save(stream, kind)
    return f"data:image/{kind};base64," + base64.b64encode(stream.getvalue()).decode()


@pytest.mark.parametrize("kind", ["jpeg", "png", "webp"])
def test_upload_and_send_image_to_correct_conversation(kind):
    picture = chat.read_picture(_picture(kind))

    def upload(request):
        assert picture[0] in request.content
        assert request.url.params["appkey"] == "xy_chat"
        return httpx.Response(200, json={"object": {"url": "//img.alicdn.com/test"}})

    class Socket:
        async def send(self, frame):
            self.frame = json.loads(frame)

        async def recv(self):
            return json.dumps({"headers": self.frame["headers"], "code": 200,
                               "body": {"singleChatConversation": {"cid": "456"}}})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(upload)) as client:
            image = await chat.upload_picture(client, picture)
        socket = Socket()
        sender = chat.Chat(socket, "7")
        cid = await sender.conversation("123", "100001")
        assert socket.frame["body"][0]["extension"]["itemId"] == "100001"
        await sender.send("123", cid, image)
        message, recipients = socket.frame["body"]
        assert message["cid"] == "456@goofish"
        assert recipients["actualReceivers"] == ["123@goofish", "7@goofish"]
        payload = json.loads(base64.b64decode(message["content"]["custom"]["data"]))
        assert payload["image"]["pics"] == [
            {"url": "https://img.alicdn.com/test", "type": 0, "width": 11, "height": 12}
        ]
    asyncio.run(run())


async def _draft(**override):
    data = await b.catalog(_request())
    assert "20001" not in json.dumps(data)
    assert data["skipped"] == 1
    first = data["items"][0]
    spec = first["specs"][0]
    assert (spec["label"], spec["count"], spec["orders"]) == ("普票", 1, 1)
    return b.Broadcast(**{"item_id": first["item_id"], "spec": spec["label"],
                         "token": spec["token"], "stamp": data["stamp"], "text": "测试", **override})


def test_send_exact_variant_once_with_text_and_picture(env):
    async def run():
        body = await _draft(image=_picture())
        assert env.calls == []
        await b.send(body, _request())
        await asyncio.gather(*b._tasks)
        assert env.calls == [("connect", "20001", "100001"), ("send", "20001", 1), ("send", "20001", 2)]
        result = b.latest(_request())["job"]
        assert (result["sent"], result["state"]) == (1, "completed")
        assert b.latest(_request(8))["job"] is None
        with pytest.raises(HTTPException) as duplicate:
            await b.send(body, _request())
        assert duplicate.value.status_code == 409
        assert len(env.calls) == 3
    asyncio.run(run())


@pytest.mark.parametrize("change", ["buyer", "spec", "item", "owner", "account", "refund", "shipped", "expiry"])
def test_cannot_change_verified_recipient_scope(env, change):
    async def run():
        body = await _draft()
        if change == "buyer":
            env.items[0]["buyerInfoVO"]["buyerId"] = "88888"
        elif change == "spec":
            body.spec = "vip"
        elif change == "item":
            body.item_id = "100002"
        elif change == "refund":
            env.items[0]["commonData"]["inRefund"] = True
        elif change == "shipped":
            env.items[0]["commonData"]["orderStatus"] = "已发货"
        elif change == "account":
            env.repo.save_session("切换账号", "55", [{"name": "unb", "value": "55"}], 7)
        elif change == "expiry":
            body.stamp -= 601
        with pytest.raises(HTTPException) as blocked:
            await b.send(body, _request(8 if change == "owner" else 7))
        assert blocked.value.status_code == 409
        assert not env.calls
    asyncio.run(run())


def test_delivery_skips_orders_shipped_after_confirmation(env, monkeypatch):
    original = b.open_chat

    @asynccontextmanager
    async def opened(client, seller):
        env.items[0]["commonData"]["orderStatus"] = "已发货"
        async with original(client, seller) as chat:
            yield chat

    monkeypatch.setattr(b, "open_chat", opened)

    async def run():
        await b.send(await _draft(), _request())
        await asyncio.gather(*b._tasks)
        assert not env.calls
        result = b.latest(_request())["job"]
        assert (result["sent"], result["state"]) == (0, "completed")
        assert "已跳过 1 位" in result["note"]
    asyncio.run(run())


def test_partial_delivery_stops_without_repeating_text(env):
    async def run():
        env.sender.fail = True
        await b.send(await _draft(image=_picture()), _request())
        await asyncio.gather(*b._tasks)
        result = b.latest(_request())["job"]
        assert (result["sent"], result["state"]) == (0, "stopped")
        assert "发送图片" in result["note"]
        assert env.calls.count(("send", "20001", 1)) == 1
        assert b._local_hits(env.repo, 7, "7", ["20001"], "测试")["20001"][0] == "测试"
        assert not b._local_hits(env.repo, 7, "8", ["20001"], "测试")
        assert not b._local_hits(env.repo, 8, "7", ["20001"], "测试")
        with env.repo._connect() as db:
            record = dict(db.execute("SELECT * FROM xianyu_sent_texts").fetchone())
            assert "测试" not in record["ciphertext"] and record["recipient"] != "20001"
    asyncio.run(run())


def test_reject_empty_bad_picture_and_arbitrary_buyers(env):
    async def run():
        for options in ({"text": "  "}, {"image": "data:image/jpeg;base64,eA=="}):
            with pytest.raises(HTTPException):
                await b.send(await _draft(**options), _request())
        with pytest.raises(ValidationError):
            await _draft(buyer="123")
        assert not env.calls
    asyncio.run(run())


def test_rpc_requires_matching_success_acknowledgement():
    class Socket:
        async def send(self, data):
            self.mid = json.loads(data)["headers"]["mid"]
            self.replies = [{"headers": {"mid": "other"}, "code": 200},
                            {"headers": {"mid": self.mid}, "code": 403}]

        async def recv(self):
            return json.dumps(self.replies.pop(0))

    with pytest.raises(chat.ChatError):
        asyncio.run(chat.Chat(Socket(), "7").send("123", "456@goofish", {"contentType": 1}))
    assert chat._conversation_id([{"singleChatUserConversation": {
        "singleChatConversation": {"cid": "abc@goofish"}}}]) == "abc@goofish"


def test_concurrent_chat_requests_accept_out_of_order_replies():
    async def run():
        class Socket:
            def __init__(self):
                self.frames = []
                self.replies = asyncio.Queue()

            async def send(self, data):
                self.frames.append(json.loads(data))
                if len(self.frames) == 4:
                    for frame in reversed(self.frames):
                        self.replies.put_nowait(json.dumps({
                            "headers": frame["headers"], "code": 200, "body": frame["body"],
                        }))

            async def recv(self):
                return await self.replies.get()

        im = chat.Chat(Socket(), "7")
        assert await asyncio.gather(*(im._rpc("/read", [i]) for i in range(4))) == [[0], [1], [2], [3]]
        assert not im._pending
    asyncio.run(run())


def test_catalog_cache_is_preview_only_and_expires_with_session(env):
    async def run():
        saved = await b.catalog(_request())
        scope = saved["items"][0]["specs"][0]
        env.items.append(_item("fresh", "20033"))
        assert (await b.catalog(_request()))["items"][0]["specs"][0]["count"] == scope["count"]
        stale = b.Broadcast(item_id="100001", spec="普票", token=scope["token"], stamp=saved["stamp"], text="测试")
        with pytest.raises(HTTPException, match="名单有变化"):
            await b.send(stale, _request())
        assert not env.calls

        env.items.append(_item("after_refresh", "20034"))
        assert (await b.catalog(_request(), force=True))["items"][0]["specs"][0]["count"] == scope["count"] + 2
        env.items.append(_item("after_login", "20035"))
        env.repo.save_session("卖家", "7", [{"name": "unb", "value": "7"}], 7)
        assert (await b.catalog(_request()))["items"][0]["specs"][0]["count"] == scope["count"] + 3
    asyncio.run(run())


def test_search_cache_rechecks_changed_conversation(monkeypatch):
    async def run():
        version = 1
        reads = 0

        async def pages(cid=None):
            nonlocal reads
            if not cid:
                yield [{"singleChatUserConversation": {
                    "singleChatConversation": {"cid": "a", "pairFirst": "7", "pairSecond": "8"},
                    "lastMessage": {"message": {"messageId": str(version)}}, "modifyTime": version,
                }}], False
            else:
                reads += 1
                yield [{"message": {"extension": {"senderUserId": "7"}, "createAt": 10,
                                    "content": {"contentType": 1, "text": {"content": str(version)}}}}], False

        im = chat.Chat(None, "7")
        monkeypatch.setattr(im, "_history_pages", pages)
        await im.existing_chats({"8"})
        assert await im.find_sent("a@goofish", "1") == ("1", 10)
        assert await im.find_sent("a@goofish", "2") is None
        assert reads == 1
        version = 2
        await im.existing_chats({"8"})
        assert await im.find_sent("a@goofish", "1") is None
        assert await im.find_sent("a@goofish", "2") == ("2", 10)
        assert reads == 2
    asyncio.run(run())


async def _query():
    body = await _draft()
    return b.Search(**body.model_dump(include=set(b.Audience.model_fields)), keyword="cp33")


def test_existing_conversations_and_outgoing_text_only(monkeypatch):
    native = {"message": {"extension": {"senderUserId": "7"}, "createAt": 1790000000000,
                          "content": {"contentType": 1, "text": {"content": "原生文字"}}}}
    assert chat._sent_text(native, "7", "a") == ("原生文字", 1790000000)

    def message(sender, text):
        encoded = base64.b64encode(json.dumps({"contentType": 1, "text": {"text": text}}).encode())
        return {"message": {"extension": {"senderUserId": sender}, "cid": "a@goofish",
                            "content": {"custom": {"data": encoded}}, "createAt": 1790000000000}}

    async def fake_rpc(ws, path, args):
        if path == "/r/Conversation/listNewestPagination":
            return {"userConvs": [{"singleChatConversation": {"cid": "a", "pairFirst": "7@goofish",
                    "pairSecond": "20001"}}, {"singleChatConversation": {"cid": "b", "pairFirst": "8",
                    "pairSecond": "20002"}}], "hasMore": 0}
        assert path == "/r/MessageManager/listUserMessages"
        assert args[0] == "a@goofish"
        if args[2] != 123:
            return {"hasMore": 1, "nextCursor": 123, "userMessageModels": [message("20001", "cp33 买家回复")]}
        return {"hasMore": 0, "userMessageModels": [message("7@goofish", "CP33 入场须知")]}

    monkeypatch.setattr(chat.Chat, "_rpc", fake_rpc)
    async def run():
        im = chat.Chat(None, "7")
        assert await im.existing_chats({"20001", "20002"}) == {"20001": {"a@goofish"}}
        assert await im.find_sent("a@goofish", "cp33") == ("CP33 入场须知", 1790000000)
        assert await im.find_sent("a@goofish", "买家回复") is None
    asyncio.run(run())


def test_search_skips_matched_and_unknown_then_sends_only_to_remaining(env):
    async def run():
        env.items[0]["buyerInfoVO"]["userNick"] = "同名买家"
        env.items.extend([_item("o", "20018"), _item("p", "20019")])
        env.items[-2]["buyerInfoVO"]["userNick"] = "同名买家"
        data = await b.catalog(_request())
        first = data["items"][0]["specs"][0]
        scope = dict(item_id="100001", spec="普票", token=first["token"], stamp=data["stamp"])
        async def chats(buyers):
            return {"20001": {"a"}, "20018": {"b"}}
        async def find(cid, keyword):
            return ("CP33 通知", 100) if cid == "a" else None
        env.sender.existing_chats = chats
        env.sender.find_sent = find
        start = await b.search(b.Search(**scope, keyword="CP33"), _request())
        await b._searches[7]["task"]
        rows = (await b.search_status(start["id"], _request()))["rows"]
        assert [row["state"] for row in rows] == ["matched", "clear", "unknown"]
        assert rows[0]["name"] == "同名买家" and rows[0]["excerpt"] == "CP33 通知"
        assert not env.calls
        for invalid in (["fake"], [r["key"] for r in rows]):
            with pytest.raises(HTTPException):
                await b.send(b.Broadcast(**scope, text="测试", exclude=invalid), _request())
        body = b.Broadcast(**scope, text="测试", exclude=[r["key"] for r in rows if r["state"] != "clear"])
        assert (await b.send(body, _request()))["job"]["total"] == 1
        await asyncio.gather(*b._tasks)
        assert env.calls == [("connect", "20018", "100001"), ("send", "20018", 1)]
    asyncio.run(run())


def test_search_failure_is_unknown_and_results_are_private(env):
    async def run():
        async def fail(buyers):
            raise TimeoutError()
        env.sender.existing_chats = fail
        search_id = (await b.search(await _query(), _request()))["id"]
        await b._searches[7]["task"]
        result = await b.search_status(search_id, _request())
        assert result["notice"] and result["rows"][0]["state"] == "unknown"
        with pytest.raises(HTTPException):
            await b.search_status(search_id, _request(8))
        env.repo.save_session("其他账号", "88", [{"name": "unb", "value": "88"}], 7)
        with pytest.raises(HTTPException):
            await b.search_status(search_id, _request())
    asyncio.run(run())


def test_local_history_found_without_chat_access(env):
    async def run():
        body = await _draft(text="通知 CP33")
        b._record_text(env.repo, 7, "7", "20001", body)
        result = await b.search(await _query(), _request())
        assert result["done"] and result["rows"][0]["source"] == "后台群发"
        assert result["rows"][0]["excerpt"] == "通知 CP33"
    asyncio.run(run())



@pytest.mark.parametrize('failures', [1, 2, 3])
def test_catalog_recovers_from_temporary_system_error(env, monkeypatch, failures):
    from src.platform import xianyu_order_preview as preview

    original = xy._merchant_mtop_request
    calls, delays = [], []

    async def flaky(client, query):
        calls.append(query['rowsPerPage'])
        if len(calls) <= failures:
            raise xy.XianyuMerchantSystemError('模拟临时异常')
        return await original(client, query)

    async def sleep(seconds):
        delays.append(seconds)

    monkeypatch.setattr(xy, '_merchant_mtop_request', flaky)
    monkeypatch.setattr(preview, 'sleep', sleep)
    result = asyncio.run(b.catalog(_request(), force=True))
    assert result['items']
    assert delays == [2, 5][:failures]
    expected = [100] * (failures + 1) if failures < 3 else [100, 100, 100, 30]
    assert calls == expected
    assert not env.calls


def test_catalog_still_requires_login_when_session_expires(env, monkeypatch):
    async def expired(client, query):
        raise xy.XianyuSessionExpired('模拟登录过期')

    monkeypatch.setattr(xy, '_merchant_mtop_request', expired)
    with pytest.raises(HTTPException) as error:
        asyncio.run(b.catalog(_request(), force=True))
    assert error.value.status_code == 409
    assert not env.calls
