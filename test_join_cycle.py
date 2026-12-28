#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tests for the round-based parallel account-chunk Join Cycle engine in
`b4.py`.

Run:
    python3 "/sdcard/Ads bot/test_join_cycle.py"
"""
import asyncio
import copy
import importlib.util
import inspect
import json
import os
import sys
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from telethon.errors import (
    FloodWaitError, ChatForbiddenError, UserNotParticipantError,
    UserAlreadyParticipantError, ChannelPrivateError, UsernameInvalidError,
    InviteHashExpiredError, PeerFloodError, InviteRequestSentError,
    ChannelsTooMuchError, UserDeactivatedError, UserKickedError,
    UserBannedInChannelError, ChatAdminRequiredError,
)
from telethon.tl.functions.channels import JoinChannelRequest, LeaveChannelRequest
from telethon.tl.functions.messages import ImportChatInviteRequest, CheckChatInviteRequest
from telethon.tl.types import ChatInviteAlready, ChatInvite

# ── Isolated working dir + storage stub before importing the bot file ──
TEST_CWD = Path("/tmp/opencode/adsbot_test_cwd")
TEST_CWD.mkdir(parents=True, exist_ok=True)
os.chdir(TEST_CWD)


class MemStorage:
    """Minimal in-memory stand-in for /sdcard/tg_storage.py STORAGE."""
    def __init__(self):
        self.store = {}
        self.namespace = "test"
        self.last_error = ""
        self.available = True

    def get_json(self, key):
        return copy.deepcopy(self.store.get(key))

    def put_json(self, key, obj):
        self.store[key] = copy.deepcopy(obj)

    async def put_json_async(self, key, obj):
        self.put_json(key, obj)

    def list_keys(self, prefix=""):
        return [k for k in self.store if k.startswith(prefix)]

    def append_log(self, key, line):
        self.store.setdefault(key, []).append(line)

    def status(self):
        return {"available": True, "keys": len(self.store),
                "pending": 0, "namespace": self.namespace}

    async def initialize(self, bot):
        return True

    async def flush(self):
        pass


STORAGE = MemStorage()
_stub = types.ModuleType("tg_storage")
_stub.STORAGE = STORAGE
sys.modules["tg_storage"] = _stub

BOT_FILE = str(Path(__file__).resolve().parent / "b4.py")
_spec = importlib.util.spec_from_file_location("zexvo_bot_under_test", BOT_FILE)
bot = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bot)


# ── Test doubles ───────────────────────────────────────────────────────
class Clock:
    def __init__(self, start):
        self.now = start

    def advance(self, seconds):
        self.now = self.now + timedelta(seconds=seconds)


class FakeEntity:
    def __init__(self, link):
        self.link = link

    def __repr__(self):
        return "FakeEntity(%s)" % self.link


class World:
    def __init__(self, behavior=None, connect_none=None, connect_error=None):
        self.behavior = behavior
        self.connect_none = set(connect_none or [])
        self.connect_error = dict(connect_error or {})
        self.clients = {}
        self.events = []
        self.task_phone = {}
        self.active_ops = {}
        self.max_active = {}
        self.hash_map = {}
        self.clock = None

    def get_client(self, phone):
        if phone not in self.clients:
            self.clients[phone] = FakeClient(phone, self)
        return self.clients[phone]

    def _enter(self, kind):
        self.active_ops[kind] = self.active_ops.get(kind, 0) + 1
        self.max_active[kind] = max(self.max_active.get(kind, 0), self.active_ops[kind])

    def _leave(self, kind):
        self.active_ops[kind] -= 1

    def now_value(self):
        return self.clock.now.isoformat() if self.clock else None

    def record(self, phone, action, link, outcome):
        self.events.append((self.now_value(), phone, action, link, outcome))


class FakeClient:
    def __init__(self, phone, world):
        self.phone = phone
        self.world = world
        self.joined = set()
        self.calls = []
        self.disconnected = 0
        self.profile_updates = []
        self.uploaded = []

    async def disconnect(self):
        self.disconnected += 1

    async def get_me(self):
        return types.SimpleNamespace(first_name="Test", last_name="User",
                                     username="testuser", photo=object())

    async def upload_file(self, file):
        self.uploaded.append(file)
        return "uploaded-file"

    async def get_entity(self, link):
        self.calls.append(("entity", link))
        self.world._enter("entity")
        try:
            await asyncio.sleep(0)
            res = None
            if self.world.behavior:
                res = self.world.behavior(self, "entity", link)
                if inspect.isawaitable(res):
                    res = await res
            if isinstance(res, Exception):
                raise res
            if res is not None and not isinstance(res, bool):
                return res
            self.world.record(self.phone, "entity", link, "ok")
            return FakeEntity(link)
        except Exception as e:
            self.world.record(self.phone, "entity", link, type(e).__name__)
            raise
        finally:
            self.world._leave("entity")

    def _req_kind(self, request):
        name = type(request).__name__
        if name in ("JoinChannelRequest", "LeaveChannelRequest"):
            return name, request.channel.link
        if name in ("ImportChatInviteRequest", "CheckChatInviteRequest"):
            h = request.hash
            link = self.world.hash_map.get(h, "https://t.me/+" + h)
            return name, link
        raise AssertionError("Unexpected request: %s" % name)

    async def __call__(self, request):
        req_name = type(request).__name__
        if req_name in ("UpdateProfileRequest", "UploadProfilePhotoRequest",
                        "DeletePhotosRequest"):
            self.profile_updates.append(request)
            return True
        if req_name == "GetUserPhotosRequest":
            return types.SimpleNamespace(
                photos=[types.SimpleNamespace(id=1)])
        if req_name == "GetFullUserRequest":
            return types.SimpleNamespace(
                full_user=types.SimpleNamespace(about="fake bio"))
        if req_name in ("GetFullChannelRequest", "GetFullChatRequest"):
            if self.world.behavior:
                ent = getattr(request, "channel", None)
                res = self.world.behavior(
                    self, "full", getattr(ent, "link", None))
                if isinstance(res, int):
                    return types.SimpleNamespace(
                        full_chat=types.SimpleNamespace(
                            participants_count=res, linked_chat_id=None))
                if res is not None and not isinstance(res, bool):
                    return res
            return types.SimpleNamespace(full_chat=types.SimpleNamespace(
                participants_count=0, linked_chat_id=None))
        kind, link = self._req_kind(request)
        action = {
            "JoinChannelRequest": "join",
            "ImportChatInviteRequest": "join",
            "LeaveChannelRequest": "leave",
            "CheckChatInviteRequest": "check",
        }[kind]
        self.calls.append((action, link))
        self.world._enter(action)
        try:
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            res = None
            if self.world.behavior:
                res = self.world.behavior(self, action, link)
                if inspect.isawaitable(res):
                    res = await res
            if isinstance(res, Exception):
                raise res
            if action == "check":
                if res is not None:
                    self.world.record(self.phone, action, link, "ok")
                    return res
                if link in self.joined:
                    self.world.record(self.phone, action, link, "already")
                    return ChatInviteAlready(FakeEntity(link))
                self.world.record(self.phone, action, link, "not_joined")
                return ChatInvite("test", None, 0, 0)
            if action == "join":
                if link in self.joined:
                    self.world.record(self.phone, action, link, "already")
                    raise UserAlreadyParticipantError(None)
                self.joined.add(link)
                self.world.record(self.phone, action, link, "ok")
                return True
            if action == "leave":
                if link not in self.joined:
                    self.world.record(self.phone, action, link, "not_member")
                    raise UserNotParticipantError(None)
                self.joined.remove(link)
                self.world.record(self.phone, action, link, "ok")
                return True
        except Exception as e:
            if not isinstance(e, (UserAlreadyParticipantError, UserNotParticipantError)):
                self.world.record(self.phone, action, link, type(e).__name__)
            raise
        finally:
            self.world._leave(action)


class FakeSleeper:
    def __init__(self, clock=None, on_sleep=None):
        self.clock = clock
        self.on_sleep = on_sleep
        self.calls = []  # (task, seconds)

    async def __call__(self, seconds):
        task = asyncio.current_task()
        self.calls.append((task, seconds))
        await asyncio.sleep(0)
        if self.clock is not None:
            self.clock.advance(seconds)
        if self.on_sleep is not None:
            self.on_sleep(seconds, task)


class FakeBot:
    """PTB-like test double supporting channel inspection + posting."""
    def __init__(self, fail_send=False, chat_type="channel",
                 member_status="administrator", can_post=True,
                 can_send=True, chat_error=False, member_error=False,
                 fail_chat_ids=None):
        self.messages = []
        self.fail_send = fail_send
        self.chat_type = chat_type
        self.member_status = member_status
        self.can_post = can_post
        self.can_send = can_send
        self.chat_error = chat_error
        self.member_error = member_error
        self.fail_chat_ids = set(fail_chat_ids or [])

    async def send_message(self, chat_id=None, text=None, **kwargs):
        if self.fail_send or chat_id in self.fail_chat_ids:
            raise RuntimeError("Forbidden: bot is not a member of the channel chat")
        self.messages.append({"chat_id": chat_id, "text": text, "kwargs": kwargs})
        return True

    async def send_document(self, *args, **kwargs):
        self.messages.append({"doc": True, "args": args, "kwargs": kwargs})
        return True

    async def get_chat(self, chat_id=None):
        if self.chat_error:
            raise RuntimeError("Bad Request: chat not found")
        return types.SimpleNamespace(id=chat_id, type=self.chat_type,
                                     title="Test Channel")

    async def get_chat_member(self, chat_id=None, user_id=None):
        if self.member_error:
            raise RuntimeError("Bad Request: member not found")
        return types.SimpleNamespace(status=self.member_status,
                                     can_post_messages=self.can_post,
                                     can_send_messages=self.can_send)

    async def get_me(self):
        return types.SimpleNamespace(id=999999, username="test_bot")

    def log_texts(self, chat_id=None):
        return [m["text"] for m in self.messages
                if "text" in m and (chat_id is None or m["chat_id"] == chat_id)]


class FakeUD:
    def __init__(self, uid=1001, data=None):
        self.user_id = uid
        self.data = data
        self.save_count = 0
        self.saved_snapshots = []

    def save(self):
        self.save_count += 1
        self.saved_snapshots.append(copy.deepcopy(self.data))


def make_links(n, start=1):
    return ["https://t.me/g%d" % i for i in range(start, start + n)]


def make_ud(acc_phones, links=None, chunk_size=2, gap=5, join_delay=3,
            leave_delay=3, log_mode="round_summary", notifications=True,
            retry_on_flood=True, max_retries=2, log_channel=-1001234567890,
            uid=1001, now_iso=None, log_channel_ok=True):
    accs = {}
    for p in acc_phones:
        accs[p] = {"ss": "session-%s" % p, "active": True,
                   "name": "User %s" % p, "added": "2026-01-01T00:00:00"}
    rej = {
        "approved": list(links or []),
        "denied": [], "blacklist": [],
        "running": False, "paused": False, "round_in_progress": False,
        "joined_count": 0, "left_count": 0, "failed_count": 0,
        "flood_wait_count": 0,
        "last_error": "", "last_heartbeat": "", "last_stop_at": "",
        "last_cycle_at": "",
        "chunk_size": chunk_size,
        "round_gap_minutes": gap,
        "join_delay": join_delay,
        "leave_delay": leave_delay,
        "log_channel_id": log_channel,
        "log_channel_ok": log_channel_ok,
        "log_mode": log_mode,
        "notifications": notifications,
        "retry_on_flood": retry_on_flood,
        "filter_enabled": False,
        "max_retries": max_retries,
        "cycle_state": bot.default_join_cycle_state(),
    }
    if now_iso:
        rej["cycle_state"]["last_round_time"] = now_iso
    data = {
        "acc": accs,
        "rej": rej,
        "proxy": {"enabled": False, "host": "", "port": 0,
                  "username": "", "password": "", "type": "socks5"},
    }
    return FakeUD(uid, data)


def make_factory(world):
    async def factory(phone, ud):
        world.task_phone[asyncio.current_task()] = phone
        if phone in world.connect_none:
            return None
        if phone in world.connect_error:
            err = world.connect_error[phone]
            raise err() if isinstance(err, type) else err
        return world.get_client(phone)
    return factory


def make_engine(ud, world, fake_bot=None, sleeper=None, clock=None):
    if clock is None:
        clock = Clock(datetime(2026, 12, 18, 10, 0, 0, tzinfo=timezone.utc))
    world.clock = clock
    if sleeper is None:
        sleeper = FakeSleeper(clock=None)
    if fake_bot is None:
        fake_bot = FakeBot()
    engine = bot.JoinCycleEngine(
        ud.user_id, ud, bot=fake_bot,
        client_factory=make_factory(world), sleeper=sleeper,
        now_fn=lambda: clock.now)
    return engine, fake_bot, sleeper, clock


def outcomes(items):
    return [o["outcome"] for o in items]


def reasons(items):
    return [o.get("reason") for o in items]


class FakeQuery:
    def __init__(self, data, uid=None):
        self.data = data
        self.from_user = types.SimpleNamespace(id=uid if uid is not None else bot.OWNER_ID)
        self.answers = []
        self.edits = []

    async def answer(self, text=None, show_alert=False):
        if self.answers:
            raise RuntimeError("callback answered twice")
        self.answers.append((text, show_alert))

    async def edit_message_text(self, text, **kw):
        self.edits.append((text, kw))

    async def edit_message_reply_markup(self, reply_markup=None):
        pass


class FakeCallbackUpdate:
    def __init__(self, query):
        self.callback_query = query
        self.effective_chat = types.SimpleNamespace(type="private")


class FakeCtx:
    def __init__(self, b=None):
        self.bot = b or FakeBot()
        self.user_data = {}


class FakeMessage:
    def __init__(self, text="", document=None):
        self.text = text
        self.caption = ""
        self.photo = None
        self.document = document
        self.replies = []

    async def reply_text(self, text, **kw):
        self.replies.append((text, kw))


class FakeMessageUpdate:
    def __init__(self, uid, text="", document=None):
        self.effective_user = types.SimpleNamespace(id=uid)
        self.message = FakeMessage(text, document)
        self.effective_chat = types.SimpleNamespace(type="private")


async def send_state(uid, state, text, b=None):
    upd = FakeMessageUpdate(uid, text)
    ctx = FakeCtx(b)
    ctx.user_data["_state"] = state
    await bot.message_handler(upd, ctx)
    return ctx, upd


async def press(uid, data, ctx=None, b=None):
    q = FakeQuery(data, uid)
    ctx = ctx or FakeCtx(b)
    await bot.button_handler(FakeCallbackUpdate(q), ctx)
    return q, ctx


def all_callbacks(markup):
    return [b.callback_data for row in markup.inline_keyboard for b in row]


def flat_buttons(markup):
    return [b for row in markup.inline_keyboard for b in row]


class JoinCycleTests(unittest.IsolatedAsyncioTestCase):

    # ── 1. Two full rounds, circular chunks, summary logs ──
    async def test_two_rounds_circular_chunks_and_summary_log(self):
        phones = ["111", "222", "333", "444"]
        links = make_links(10)
        ud = make_ud(phones, links, chunk_size=2, gap=5)
        world = World()
        engine, fbot, sleeper, clock = make_engine(ud, world)

        r1 = await engine.execute_round()
        self.assertEqual(r1["round_no"], 1)
        self.assertEqual([r["label"] for r in r1["accounts"]],
                         ["A1", "A2", "A3", "A4"])
        st = ud.data["rej"]["cycle_state"]
        self.assertEqual(st["next_group_index"], 8)
        self.assertEqual(st["current_chunk"], {
            "A1": links[0:2], "A2": links[2:4],
            "A3": links[4:6], "A4": links[6:8]})
        self.assertEqual(st["last_round_time"], "2026-12-18T10:00:00Z")
        self.assertEqual(st["account_map"],
                         {"A1": "111", "A2": "222", "A3": "333", "A4": "444"})
        for r in r1["accounts"]:
            self.assertEqual(r["leave"], [])
            self.assertEqual(outcomes(r["join"]), ["ok", "ok"])
            self.assertEqual([o["glabel"] for o in r["join"]],
                             ["G%d" % (links.index(o["link"]) + 1) for o in r["join"]])
        self.assertEqual(r1["counts"], {"join_ok": 8, "leave_ok": 0, "warn": 0,
                                        "fail": 0, "skip": 0, "request": 0})
        self.assertEqual(world.max_active["join"], 4)
        self.assertEqual(ud.save_count, 1)

        self.assertEqual(len(fbot.messages), 1)
        self.assertEqual(fbot.messages[0]["chat_id"], -1001234567890)
        txt1 = fbot.messages[0]["text"]
        self.assertEqual(fbot.messages[0]["kwargs"].get("parse_mode"),
                         bot.ParseMode.HTML)
        self.assertIn("🔄 <b>Join Cycle — Round #1</b>", txt1)
        self.assertIn("<pre>", txt1)
        self.assertIn("ACC    JOIN  LEFT  SKIP  FAIL   REQ  STATUS", txt1)
        for label in ("A1", "A2", "A3", "A4"):
            self.assertRegex(txt1, r"%s\s+2\s+0\s+0\s+0\s+0\s+OK" % label)
        self.assertRegex(txt1, r"TOTAL\s+8\s+0\s+0\s+0\s+0")
        self.assertIn("📊 <b>Result:</b> 8 joined • 0 left • 0 failed • 0 flood waits • 0 skipped", txt1)
        self.assertIn("⏳ Round gap: 5 min", txt1)

        clock.advance(300)
        r2 = await engine.execute_round()
        self.assertEqual(r2["round_no"], 2)
        self.assertEqual(st["next_group_index"], 6)
        self.assertEqual(st["current_chunk"], {
            "A1": links[8:10], "A2": links[0:2],
            "A3": links[2:4], "A4": links[4:6]})
        for r in r2["accounts"]:
            self.assertEqual(outcomes(r["leave"]), ["ok", "ok"])
            self.assertEqual(outcomes(r["join"]), ["ok", "ok"])
        self.assertEqual(r2["counts"], {"join_ok": 8, "leave_ok": 8, "warn": 0,
                                        "fail": 0, "skip": 0, "request": 0})
        self.assertEqual(ud.data["rej"]["joined_count"], 16)
        self.assertEqual(ud.data["rej"]["left_count"], 8)
        self.assertEqual(len(fbot.messages), 2)
        txt2 = fbot.messages[1]["text"]
        self.assertRegex(txt2, r"A1\s+2\s+2\s+0\s+0\s+0\s+OK")
        self.assertIn("📊 <b>Result:</b> 8 joined • 8 left • 0 failed • 0 flood waits • 0 skipped",
                      txt2)

    # ── 2. Chunking, pointer wrap, chunk larger than links ──
    async def test_chunking_and_pointer_wrap(self):
        for n in (2, 3, 4, 5):
            phones = ["p%d" % i for i in range(1, n + 1)]
            links = make_links(20)
            ud = make_ud(phones, links, chunk_size=2, log_mode="errors_only")
            world = World()
            engine, _, _, _ = make_engine(ud, world)
            res = await engine.execute_round()
            st = ud.data["rej"]["cycle_state"]
            self.assertEqual(st["next_group_index"], n * 2)
            self.assertEqual(res["counts"]["join_ok"], n * 2)
            consumed = []
            for i in range(n):
                lbl = "A%d" % (i + 1)
                chunk = links[i * 2:i * 2 + 2]
                self.assertEqual(st["current_chunk"][lbl], chunk)
                consumed.extend(chunk)
            self.assertEqual(len(set(consumed)), n * 2)

        links = make_links(5)
        ud = make_ud(["p1", "p2"], links, chunk_size=2, log_mode="errors_only")
        world = World()
        engine, _, _, clock = make_engine(ud, world)
        await engine.execute_round()
        st = ud.data["rej"]["cycle_state"]
        self.assertEqual(st["next_group_index"], 4)
        clock.advance(300)
        res2 = await engine.execute_round()
        self.assertEqual(st["next_group_index"], 3)
        self.assertEqual(st["current_chunk"],
                         {"A1": [links[4], links[0]],
                          "A2": [links[1], links[2]]})
        self.assertEqual([o["glabel"] for o in res2["accounts"][0]["join"]],
                         ["G5", "G1"])

        # chunk larger than total links wraps and skips duplicates
        links3 = make_links(3)
        chunks, cursor = bot.assign_circular_chunks(links3, ["A1", "A2"], 0, 5)
        self.assertEqual(chunks["A1"], [links3[i] for i in (0, 1, 2, 0, 1)])
        self.assertEqual(chunks["A2"], [links3[i] for i in (2, 0, 1, 2, 0)])
        self.assertEqual(cursor, 1)
        ud2 = make_ud(["x", "y"], links3, chunk_size=5, log_mode="errors_only")
        engine2, _, _, _ = make_engine(ud2, World())
        res = await engine2.execute_round()
        self.assertEqual(res["counts"]["join_ok"], 6)
        self.assertEqual(res["counts"]["skip"], 4)
        line = bot.format_account_line(res["accounts"][0])
        self.assertRegex(line, r"A1\s+3\s+0\s+2\s+0\s+0\s+OK")
        self.assertNotIn("❌", line)

    # ── 3. Leave skips for non-members + private invite links ──
    async def test_leave_skip_and_private_invite_links(self):
        links = make_links(6)
        ud = make_ud(["p1", "p2"], links, chunk_size=2, gap=5)
        world = World()
        engine, _, _, clock = make_engine(ud, world)
        await engine.execute_round()
        world.clients["p1"].joined.remove(links[0])
        clock.advance(300)
        res2 = await engine.execute_round()
        r1 = res2["accounts"][0]
        self.assertEqual(outcomes(r1["leave"]), ["skip", "ok"])
        self.assertEqual(reasons(r1["leave"]), ["not_member", None])
        self.assertEqual(res2["counts"]["leave_ok"], 3)
        self.assertEqual(res2["counts"]["fail"], 0)

        priv = ["https://t.me/+privhash1"]
        udp = make_ud(["p1"], priv, chunk_size=1, gap=5, log_mode="errors_only")
        worldp = World()
        worldp.hash_map["privhash1"] = priv[0]
        engp, _, _, clockp = make_engine(udp, worldp)
        rp1 = await engp.execute_round()
        self.assertEqual(outcomes(rp1["accounts"][0]["join"]), ["ok"])
        self.assertEqual(rp1["accounts"][0]["join"][0]["glabel"], "G1")
        worldp.clients["p1"].joined.clear()
        clockp.advance(300)
        rp2 = await engp.execute_round()
        self.assertEqual(outcomes(rp2["accounts"][0]["leave"]), ["skip"])
        self.assertEqual(reasons(rp2["accounts"][0]["leave"]), ["not_member"])

    # ── 4. FloodWait isolation, retries, exhaustion ──
    async def test_flood_isolation_retry_and_exhaustion(self):
        links = make_links(6)
        ud = make_ud(["p1", "p2", "p3"], links, chunk_size=2,
                     max_retries=2, retry_on_flood=True, gap=5)
        flood_state = {"n": 2}

        def behavior(client, action, link):
            if (client.phone == "p1" and action == "join"
                    and link == links[0] and flood_state["n"] > 0):
                flood_state["n"] -= 1
                return FloodWaitError(None, capture=30)
            return None

        world = World(behavior=behavior)
        engine, fbot, sleeper, clock = make_engine(ud, world)
        res = await engine.execute_round()
        r1 = res["accounts"][0]
        self.assertEqual(outcomes(r1["join"]), ["warn", "ok"])
        self.assertEqual(r1["join"][0]["seconds"], 30)
        self.assertEqual(outcomes(res["accounts"][1]["join"]), ["ok", "ok"])
        self.assertEqual(outcomes(res["accounts"][2]["join"]), ["ok", "ok"])
        self.assertEqual(res["counts"], {"join_ok": 6, "leave_ok": 0, "warn": 1,
                                        "fail": 0, "skip": 0, "request": 0})
        self.assertEqual(ud.data["rej"]["flood_wait_count"], 1)
        task_p1 = [t for t, p in world.task_phone.items() if p == "p1"][0]
        task_p2 = [t for t, p in world.task_phone.items() if p == "p2"][0]
        p1_sleeps = sorted(s for t, s in sleeper.calls if t is task_p1)
        p2_sleeps = sorted(s for t, s in sleeper.calls if t is task_p2)
        self.assertEqual(p1_sleeps, [3, 30, 30])
        self.assertEqual(p2_sleeps, [3])
        summary = fbot.log_texts(-1001234567890)[0]
        self.assertIn("ACC    JOIN  LEFT  SKIP  FAIL   REQ  STATUS", summary)
        self.assertRegex(summary, r"A1\s+2\s+0\s+0\s+0\s+0\s+FLOOD")
        self.assertIn("FloodWait 30s — joined after retry", summary)

        # retries exhausted → fail flood reason, others unaffected
        links2 = make_links(4)
        ud2 = make_ud(["q1", "q2"], links2, chunk_size=2,
                      max_retries=1, retry_on_flood=True, gap=5,
                      log_mode="errors_only")

        def always_flood(client, action, link):
            if (client.phone == "q1" and action == "join"
                    and link == links2[0]):
                return FloodWaitError(None, capture=12)
            return None

        world2 = World(behavior=always_flood)
        engine2, fbot2, sleeper2, _ = make_engine(ud2, world2)
        res2 = await engine2.execute_round()
        a1 = res2["accounts"][0]
        self.assertEqual(outcomes(a1["join"]), ["fail", "ok"])
        self.assertEqual(a1["join"][0]["reason"], "flood")
        self.assertEqual(res2["counts"]["warn"], 0)
        self.assertEqual(res2["counts"]["fail"], 1)
        self.assertEqual(res2["counts"]["join_ok"], 3)
        logs = fbot2.log_texts(-1001234567890)
        self.assertTrue(any("G1" in t and "FloodWait 12s (retries exhausted)" in t
                            for t in logs))
        self.assertEqual(ud2.data["rej"]["cycle_state"]["round_no"], 1)

    # ── 5. Error classification + errors-only log ──
    async def test_error_classification_and_errors_only(self):
        links = make_links(6)
        ud = make_ud(["b1", "b2", "b3", "b4", "b5", "b6"], links, chunk_size=1,
                     log_mode="errors_only", gap=5)

        def behavior(client, action, link):
            if action == "join":
                if client.phone == "b1":
                    return ChatForbiddenError(None)
                if client.phone == "b2":
                    return UsernameInvalidError(None)
                if client.phone == "b3":
                    return ChannelPrivateError(None)
                if client.phone == "b4":
                    return PeerFloodError(None)
                if client.phone == "b5":
                    raise RuntimeError("boom")
                if client.phone == "b6":
                    return UserAlreadyParticipantError(None)
            return None

        world = World(behavior=behavior)
        engine, fbot, _, _ = make_engine(ud, world)
        res = await engine.execute_round()
        by_label = {r["label"]: r for r in res["accounts"]}
        expect = {
            "A1": ("fail", "forbidden"), "A2": ("fail", "invalid"),
            "A3": ("fail", "private"), "A4": ("fail", "peer_flood"),
            "A5": ("fail", "fail"), "A6": ("skip", "already"),
        }
        for lbl, (oc, reason) in expect.items():
            j = by_label[lbl]["join"][0]
            self.assertEqual((j["outcome"], j["reason"]), (oc, reason), lbl)
        self.assertEqual(res["counts"]["fail"], 5)
        self.assertEqual(res["counts"]["skip"], 1)
        self.assertTrue(all(v["active"] for v in ud.data["acc"].values()))
        logs = fbot.log_texts(-1001234567890)
        self.assertEqual(len(logs), 1)
        txt = logs[0]
        self.assertIn("(Errors Only)", txt)
        self.assertIn("ACC    JOIN  LEFT  SKIP  FAIL   REQ  STATUS", txt)
        self.assertRegex(txt, r"A1\s+0\s+0\s+0\s+1\s+0\s+FAIL")
        self.assertIn("chat forbidden — account banned or group restricted", txt)
        self.assertIn("invalid or expired link", txt)
        self.assertIn("private group / no access", txt)
        self.assertIn("Telegram anti-spam limit (PeerFlood)", txt)
        self.assertIn("operation failed", txt)
        self.assertNotIn("banned / invalid link", txt)
        self.assertNotIn("A6", txt)
        self.assertEqual(ud.data["rej"]["cycle_state"]["next_group_index"], 0)

        # Successful errors-only round sends nothing
        ud2 = make_ud(["ok1"], make_links(2), chunk_size=1, log_mode="errors_only")
        engine2, fbot2, _, _ = make_engine(ud2, World())
        await engine2.execute_round()
        self.assertEqual(fbot2.messages, [])

    # ── 6. Account auth failure vs temporary connect failure ──
    async def test_account_session_failure_relogin_dm_and_connect_failure(self):
        links = make_links(6)
        ud = make_ud(["p1", "p2"], links, chunk_size=2, gap=5)
        ud.data["acc"]["p1"]["ss"] = ""
        world = World(connect_none={"p1"})
        engine, fbot, _, clock = make_engine(ud, world)
        res = await engine.execute_round()
        st = ud.data["rej"]["cycle_state"]
        self.assertEqual(res["counts"]["fail"], 1)
        self.assertEqual(res["counts"]["join_ok"], 2)
        a1 = res["accounts"][0]
        self.assertEqual(a1["account_error"], "banned")
        self.assertFalse(ud.data["acc"]["p1"]["active"])
        self.assertTrue(ud.data["acc"]["p2"]["active"])
        self.assertEqual(st["accounts"], ["A2"])
        self.assertEqual(st["current_chunk"], {"A2": links[2:4]})
        self.assertEqual(st["account_map"], {"A2": "p2"})
        summary = fbot.log_texts(-1001234567890)[0]
        self.assertRegex(summary, r"A1\s+0\s+0\s+0\s+0\s+0\s+SESSION")
        self.assertIn("session invalid — re-login required", summary)
        relog = [m for m in fbot.messages if m["chat_id"] == ud.user_id]
        self.assertEqual(len(relog), 1)
        self.assertIn("Re-login Required", relog[0]["text"])
        kb = relog[0]["kwargs"]["reply_markup"].inline_keyboard
        self.assertEqual(kb[0][0].callback_data, "relogin_acc_p1")
        clock.advance(300)
        res2 = await engine.execute_round()
        self.assertEqual(res2["accounts"][0]["label"], "A2")
        self.assertEqual([o["link"] for o in res2["accounts"][0]["leave"]],
                         links[2:4])
        self.assertEqual([o["link"] for o in res2["accounts"][0]["join"]],
                         links[4:6])

        # temporary connection error: account stays active, no DM
        ud_t = make_ud(["t1"], links, chunk_size=2, gap=5,
                       log_mode="errors_only")
        world_t = World(connect_none={"t1"})
        engine_t, fbot_t, _, clock_t = make_engine(ud_t, world_t)
        rt1 = await engine_t.execute_round()
        self.assertEqual(rt1["accounts"][0]["account_error"], "connect")
        self.assertTrue(ud_t.data["acc"]["t1"]["active"])
        self.assertFalse(any("Re-login Required" in m["text"]
                             for m in fbot_t.messages))
        self.assertTrue(any("connection failed (temporary)" in t
                            for t in fbot_t.log_texts(-1001234567890)))
        stt = ud_t.data["rej"]["cycle_state"]
        self.assertEqual(stt["accounts"], ["A1"])
        self.assertEqual(stt["current_chunk"], {"A1": []})
        self.assertEqual(stt["next_group_index"], 2)
        world_t.connect_none.clear()
        clock_t.advance(300)
        rt2 = await engine_t.execute_round()
        self.assertEqual(rt2["accounts"][0]["leave"], [])
        self.assertEqual([o["link"] for o in rt2["accounts"][0]["join"]],
                         links[2:4])

    # ── 7. Account add/remove + stale cleanup + chunk/gap updates ──
    async def test_account_changes_stale_cleanup_and_settings_change(self):
        links = make_links(12)
        phones = ["p1", "p2", "p3", "p4"]
        ud = make_ud(phones, links, chunk_size=2, gap=5)
        world = World()
        engine, fbot, _, clock = make_engine(ud, world)
        await engine.execute_round()
        st = ud.data["rej"]["cycle_state"]
        old_chunks = copy.deepcopy(st["current_chunk"])
        del ud.data["acc"]["p2"]
        ud.data["acc"]["p4"]["active"] = False
        clock.advance(300)
        res2 = await engine.execute_round()
        self.assertEqual(st["accounts"], ["A1", "A3"])
        self.assertEqual(st["current_chunk"], {
            "A1": links[8:10], "A3": links[10:12]})
        self.assertEqual(st["next_group_index"], 0)
        self.assertEqual(st["account_map"], {"A1": "p1", "A3": "p3"})
        stale = [r for r in res2["accounts"] if r.get("stale")]
        self.assertEqual(len(stale), 1)
        self.assertEqual(stale[0]["label"], "A4")
        self.assertEqual([o["link"] for o in stale[0]["leave"]], old_chunks["A4"])
        self.assertEqual(res2["counts"]["join_ok"], 4)
        self.assertEqual(res2["counts"]["leave_ok"], 6)

        ud.data["acc"]["p5"] = {"ss": "session-p5", "active": True,
                                "name": "New", "added": "2026-12-18"}
        ud.data["rej"]["chunk_size"] = 3
        ud.data["rej"]["round_gap_minutes"] = 7
        clock.advance(420)
        res3 = await engine.execute_round()
        self.assertEqual(st["chunk_size"], 3)
        self.assertEqual(st["round_gap_minutes"], 7)
        self.assertEqual(st["accounts"], ["A1", "A3", "A2"])
        self.assertEqual(st["account_map"],
                         {"A1": "p1", "A3": "p3", "A2": "p5"})
        self.assertEqual(st["next_group_index"], 9)
        r_by_lbl = {r["label"]: r for r in res3["accounts"]}
        self.assertEqual(r_by_lbl["A2"]["leave"], [])
        self.assertEqual([o["link"] for o in r_by_lbl["A1"]["leave"]],
                         links[8:10])
        self.assertEqual([o["link"] for o in r_by_lbl["A3"]["leave"]],
                         links[10:12])
        last_log = fbot.messages[-1]["text"]
        self.assertTrue(last_log.endswith("⏳ Round gap: 7 min"))
        self.assertIn("📊 <b>Result:</b> 9 joined • 4 left", last_log)

    # ── 8. Round gap actually waits before next round ──
    async def test_round_gap_enforced_and_restart_leftover_gap(self):
        phones = ["p1", "p2", "p3", "p4"]
        links = make_links(10)
        t0 = datetime(2026, 12, 18, 10, 0, 0, tzinfo=timezone.utc)
        clock = Clock(t0)
        ud1 = make_ud(phones, links, chunk_size=2, gap=5)
        world1 = World()
        engine1, _, _, _ = make_engine(ud1, world1, clock=clock)
        r1 = await engine1.execute_round()
        self.assertEqual(r1["round_no"], 1)
        snapshot = json.loads(json.dumps(ud1.data))
        self.assertEqual(snapshot["rej"]["cycle_state"]["last_round_time"],
                         "2026-12-18T10:00:00Z")

        ud2 = FakeUD(ud1.user_id, snapshot)
        clock2 = Clock(t0 + timedelta(minutes=2))
        gap_sleeper = FakeSleeper(
            on_sleep=lambda sec, task: clock2.advance(sec) if sec <= 1.0 else None)
        engine2, bot2, _, _ = make_engine(ud2, World(), sleeper=gap_sleeper,
                                          clock=clock2)
        self.assertAlmostEqual(
            bot.remaining_gap_seconds(
                snapshot["rej"]["cycle_state"]["last_round_time"], 5,
                clock2.now), 180.0)
        engine2.rej["running"] = True
        before = {}
        orig_execute2 = engine2.execute_round

        async def exec_then_stop():
            before["count"] = len(engine2.sleeper.calls)
            before["seconds"] = sum(sec for _, sec in engine2.sleeper.calls)
            before["clock"] = clock2.now
            result = await orig_execute2()
            engine2.rej["running"] = False
            return result

        engine2.execute_round = exec_then_stop
        await asyncio.wait_for(engine2.run_forever(), timeout=5)
        self.assertEqual(before["count"], 180)
        self.assertAlmostEqual(before["seconds"], 180.0)
        self.assertEqual(before["clock"], t0 + timedelta(minutes=5))
        st2 = ud2.data["rej"]["cycle_state"]
        self.assertEqual(st2["round_no"], 2)
        self.assertEqual(st2["last_round_time"], "2026-12-18T10:05:00Z")
        self.assertEqual(st2["next_group_index"], 6)
        self.assertTrue(any("Join Cycle — Round #2" in t
                            for t in bot2.log_texts(-1001234567890)))

    # ── 9. Stop finishes round; pause at boundary preserves state ──
    async def test_stop_and_pause_semantics(self):
        links = make_links(8)
        phones = ["p1", "p2", "p3", "p4"]
        ud = make_ud(phones, links, chunk_size=2, gap=5)

        def behavior(client, action, link):
            if action == "join" and client.phone == "p1" and link == links[0]:
                ud.data["rej"]["running"] = False
            return None

        world = World(behavior=behavior)
        engine, fbot, sleeper, _ = make_engine(ud, world)
        ud.data["rej"]["running"] = True
        await asyncio.wait_for(engine.run_forever(), timeout=5)
        st = ud.data["rej"]["cycle_state"]
        self.assertEqual(st["round_no"], 1)
        self.assertEqual(len(st["current_chunk"]), 4)
        self.assertEqual(ud.data["rej"]["joined_count"], 8)
        self.assertEqual(sorted(sec for _, sec in sleeper.calls), [3, 3, 3, 3])
        self.assertEqual(len(fbot.messages), 1)
        self.assertIn("📊 <b>Result:</b> 8 joined", fbot.messages[0]["text"])

        # pause during round: round completes then paused loop
        ud2 = make_ud(phones, make_links(8), chunk_size=2, gap=5,
                     log_mode="errors_only")
        counts = {"paused": 0}

        def on_sleep(sec, task):
            if sec == 0.5:
                counts["paused"] += 1
                if counts["paused"] >= 3:
                    ud2.data["rej"]["running"] = False

        sleeper2 = FakeSleeper(on_sleep=on_sleep)
        clock2 = Clock(datetime(2026, 12, 18, 10, 0, 0, tzinfo=timezone.utc))
        engine2, _, _, _ = make_engine(ud2, World(), sleeper=sleeper2, clock=clock2)
        orig_exec = engine2.execute_round

        async def exec_and_pause():
            result = await orig_exec()
            ud2.data["rej"]["paused"] = True
            return result

        engine2.execute_round = exec_and_pause
        ud2.data["rej"]["running"] = True
        await asyncio.wait_for(engine2.run_forever(), timeout=5)
        st2 = ud2.data["rej"]["cycle_state"]
        self.assertEqual(st2["round_no"], 1)
        self.assertTrue(ud2.data["rej"]["paused"])
        self.assertEqual(counts["paused"], 3)

    # ── 10. Notifications gating + unverified/failed log channel ──
    async def test_notifications_and_log_channel_safety(self):
        links = make_links(4)
        phones = ["p1", "p2"]

        # OFF: no channel logs and no re-login DM
        ud = make_ud(phones, links, chunk_size=2, notifications=False)
        ud.data["acc"]["p1"]["ss"] = ""
        engine, fbot, _, _ = make_engine(ud, World(connect_none={"p1"}))
        await engine.execute_round()
        self.assertEqual(fbot.messages, [])

        # log_channel_ok False → no log send
        ud2 = make_ud(phones, links, chunk_size=2, log_channel_ok=False)
        engine2, fbot2, _, _ = make_engine(ud2, World())
        await engine2.execute_round()
        self.assertEqual(fbot2.messages, [])

        # send failure flips verified flag and persists
        ud3 = make_ud(phones, links, chunk_size=2, log_channel_ok=True)
        fbot3 = FakeBot(fail_chat_ids={-1001234567890})
        engine3, _, _, _ = make_engine(ud3, World(), fake_bot=fbot3)
        res = await engine3.execute_round()
        self.assertFalse(ud3.data["rej"]["log_channel_ok"])
        self.assertEqual(res["counts"]["join_ok"], 4)
        self.assertFalse(ud3.saved_snapshots[-1]["rej"]["log_channel_ok"])
        # direct send refuses unverified channel
        self.assertFalse(await bot.send_cycle_log(
            fbot3, ud3.data["rej"], "test"))

        # detailed mode format
        ud4 = make_ud(phones, links, chunk_size=2, log_mode="detailed",
                      log_channel="@mychan")
        engine4, fbot4, _, _ = make_engine(ud4, World())
        await engine4.execute_round()
        self.assertEqual(fbot4.messages[0]["chat_id"], "@mychan")
        txt = fbot4.messages[0]["text"]
        self.assertEqual(fbot4.messages[0]["kwargs"].get("parse_mode"),
                         bot.ParseMode.HTML)
        self.assertIn("(Detailed)", txt)
        self.assertIn("<b>A1</b>", txt)
        self.assertRegex(txt, r"JOIN\s+G1\s+✅ joined")

    # ── 11. Settings defaults/clamping + log channel display ──
    async def test_settings_defaults_clamping_and_channel_display(self):
        s = bot.rejoin_cycle_settings({})
        self.assertEqual(s, {
            "chunk_size": 2, "round_gap_minutes": 5, "join_delay": 3,
            "leave_delay": 3, "max_retries": 2, "log_mode": "round_summary",
            "log_channel_id": "", "notifications": True, "retry_on_flood": True,
            "filter_enabled": True})
        clamped = bot.rejoin_cycle_settings({
            "chunk_size": 99, "round_gap_minutes": 999, "join_delay": 0,
            "leave_delay": 999, "max_retries": 99, "log_mode": "weird",
            "notifications": False, "retry_on_flood": False,
            "log_channel_id": -100999})
        self.assertEqual((clamped["chunk_size"], clamped["round_gap_minutes"],
                          clamped["join_delay"], clamped["leave_delay"],
                          clamped["max_retries"]), (10, 120, 1, 60, 5))
        self.assertEqual(clamped["log_mode"], "round_summary")
        self.assertFalse(clamped["notifications"])
        self.assertFalse(clamped["retry_on_flood"])
        low = bot.rejoin_cycle_settings({
            "chunk_size": 0, "round_gap_minutes": 0, "join_delay": -3,
            "leave_delay": -1, "max_retries": -2})
        self.assertEqual((low["chunk_size"], low["round_gap_minutes"],
                          low["join_delay"], low["leave_delay"],
                          low["max_retries"]), (1, 1, 1, 1, 0))
        self.assertEqual(bot.log_channel_display({}), "Not set")
        self.assertEqual(bot.log_channel_display({"log_channel_id": ""}), "Not set")
        self.assertEqual(
            bot.log_channel_display({"log_channel_id": "-100123"}),
            "Invalid — verify again")
        self.assertEqual(
            bot.log_channel_display({"log_channel_id": "-100123",
                                     "log_channel_ok": False}),
            "Invalid — verify again")
        self.assertEqual(
            bot.log_channel_display({"log_channel_id": "-100123",
                                     "log_channel_ok": True}),
            "-100123 (verified)")
        self.assertEqual(
            bot.log_channel_button_label({"log_channel_id": "-100123"}),
            "Invalid — verify again")
        self.assertEqual(
            bot.log_channel_button_label({"log_channel_id": "-100123",
                                          "log_channel_ok": True}),
            "-100123 ✓")

    # ── 12. UserData: only acc/rej/proxy, legacy ignored, old channel unverified ──
    async def test_userdata_clean_load_and_legacy_ignored(self):
        uid = 880001
        try:
            STORAGE.store.pop("user:%d:data" % uid, None)
            local = bot.DATA_DIR / ("%d_data.json" % uid)
            if local.exists():
                local.unlink()
            STORAGE.put_json("user:%d:data" % uid, {
                "acc": {"p1": {"ss": "s1", "active": True},
                        "bad": "not-a-dict"},
                "rej": {
                    "approved": ["https://t.me/a", 123],
                    "denied": [], "blacklist": [],
                    "log_channel_id": -100555,
                    "running": True,
                    "scraper": {"running": True},
                    "welcome_msg": {"enabled": True},
                    "gap": 99,
                },
                "scraper": {"running": True},
                "scrap_girls": {"running": True},
                "banning": {"running": True},
                "gm": {"group_id": 1},
                "welcome_msg": {"enabled": True},
                "proxy": {"enabled": True, "host": "1.2.3.4", "port": "8080"},
            })
            ud = bot.UserData(uid)
            self.assertEqual(set(ud.data.keys()), {"acc", "rej", "proxy"})
            self.assertEqual(set(ud.data["acc"].keys()), {"p1"})
            for legacy in ("scraper", "scrap_girls", "banning", "gm",
                           "welcome_msg", "gap"):
                self.assertNotIn(legacy, ud.data["rej"])
                self.assertNotIn(legacy, ud.data)
            self.assertFalse(ud.data["rej"]["log_channel_ok"])
            self.assertEqual(ud.data["rej"]["log_channel_id"], -100555)
            self.assertEqual(ud.data["proxy"]["port"], 8080)
            self.assertTrue(ud.data["proxy"]["enabled"])
            self.assertEqual(set(ud.data["rej"]["cycle_state"].keys()), {
                "round_no", "next_group_index", "current_chunk",
                "last_round_time", "accounts", "chunk_size",
                "round_gap_minutes", "account_map"})
            # verified flag persists when explicitly true
            STORAGE.put_json("user:%d:data" % uid, {
                "rej": {"log_channel_id": "-100555", "log_channel_ok": True}})
            ud2 = bot.UserData(uid)
            self.assertTrue(ud2.data["rej"]["log_channel_ok"])
            self.assertEqual(ud2.data["rej"]["log_channel_id"], "-100555")
        finally:
            STORAGE.store.pop("user:%d:data" % uid, None)
            bot.USER_DATA_CACHE.pop(uid, None)
            local = bot.DATA_DIR / ("%d_data.json" % uid)
            if local.exists():
                local.unlink()

    # ── 13. Link / channel parsing + validation + start guards ──
    async def test_parsing_validation_and_start_guards(self):
        parsed = bot.normalize_link(
            "check https://t.me/GroupOne and t.me/+AbCdEf1234 "
            "plus @Channel_XY and https://t.me/c/1234567890")
        self.assertIn("https://t.me/GroupOne", parsed)
        self.assertIn("https://t.me/+AbCdEf1234", parsed)
        self.assertIn("https://t.me/Channel_XY", parsed)
        self.assertIn("https://t.me/c/1234567890", parsed)
        self.assertEqual(bot.normalize_link("no links here"), [])
        self.assertEqual(bot.normalize_link("https://t.me/c/1234567890/77"),
                         ["https://t.me/c/1234567890"])
        self.assertEqual(bot.normalize_link("https://t.me/ab1"),
                         ["https://t.me/ab1"])
        self.assertEqual(bot.normalize_link("https://telegram.me/GroupOne"),
                         ["https://t.me/GroupOne"])
        self.assertEqual(bot.normalize_link("https://telegram.dog/GroupOne"),
                         ["https://t.me/GroupOne"])
        self.assertEqual(bot.normalize_link("tg://resolve?domain=GroupOne"),
                         ["https://t.me/GroupOne"])
        self.assertEqual(bot.normalize_link("tg://join?invite=AbC123"),
                         ["https://t.me/+AbC123"])
        self.assertEqual(bot.normalize_link("https://t.me/GroupOne/123?single"),
                         ["https://t.me/GroupOne"])
        self.assertEqual(bot.normalize_link("https://t.me/+AbC123?comment=9"),
                         ["https://t.me/+AbC123"])
        self.assertEqual(bot.normalize_link(
            "https://t.me/group1,https://t.me/group2 https://t.me/group3;"),
            ["https://t.me/group1", "https://t.me/group2", "https://t.me/group3"])
        self.assertEqual(bot.parse_log_channel("https://t.me/mychannel"),
                         "@mychannel")
        self.assertEqual(bot.parse_log_channel("t.me/mychannel"), "@mychannel")
        self.assertEqual(bot.parse_log_channel("-1009876543210"),
                         -1009876543210)
        self.assertEqual(bot.parse_log_channel("https://t.me/c/1234567890"),
                         -1001234567890)
        self.assertIsNone(bot.parse_log_channel("https://t.me/+invite"))
        self.assertIsNone(bot.parse_log_channel("joinchat/abc"))
        self.assertIsNone(bot.parse_log_channel("!!!"))

        ok, err = await bot.validate_log_channel(FakeBot(), "-100123", True)
        self.assertTrue(ok, err)
        ok, err = await bot.validate_log_channel(
            FakeBot(member_status="left"), "-100123", True)
        self.assertFalse(ok)
        self.assertIn("not a member", err)
        ok, err = await bot.validate_log_channel(
            FakeBot(can_post=False), "-100123", True)
        self.assertFalse(ok)
        self.assertIn("permission", err)
        ok, err = await bot.validate_log_channel(
            FakeBot(chat_type="private"), "-100123", True)
        self.assertFalse(ok)
        self.assertIn("private", err)
        ok, err = await bot.validate_log_channel(
            FakeBot(chat_error=True), "-100123", True)
        self.assertFalse(ok)
        self.assertIn("not found", err)
        ok, err = await bot.validate_log_channel(
            FakeBot(fail_send=True), "-100123", True)
        self.assertFalse(ok)
        self.assertIn("Test message failed", err)

        # start guards
        uid = 880002
        try:
            ud = make_ud(["p1"], [], uid=uid, log_channel=-100123)
            ok, msg = await bot.start_rejoin_cycle(uid, ud, FakeBot())
            self.assertFalse(ok)
            self.assertIn("No approved group links", msg)
            ud = make_ud([], make_links(2), uid=uid, log_channel=-100123)
            ok, msg = await bot.start_rejoin_cycle(uid, ud, FakeBot())
            self.assertFalse(ok)
            self.assertIn("No active accounts", msg)
            ud = make_ud(["p1"], make_links(2), uid=uid, log_channel="")
            ok, msg = await bot.start_rejoin_cycle(uid, ud, FakeBot())
            self.assertFalse(ok)
            self.assertIn("Log channel is not set", msg)
            ud = make_ud(["p1"], make_links(2), uid=uid, log_channel=-100123)
            ok, msg = await bot.start_rejoin_cycle(
                uid, ud, FakeBot(member_status="left"))
            self.assertFalse(ok)
            self.assertIn("Log channel check failed", msg)
            self.assertFalse(ud.data["rej"]["log_channel_ok"])
            # success starts task (stub task to avoid engine)
            ud = make_ud(["p1"], make_links(2), uid=uid, log_channel=-100123,
                         log_channel_ok=True)
            bot.USER_DATA_CACHE[uid] = ud
            orig = bot.rejoin_cycle_task
            started = asyncio.Event()

            async def fake_task(user_id, task_bot):
                started.set()
                await asyncio.sleep(0)

            bot.rejoin_cycle_task = fake_task
            try:
                ok, msg = await bot.start_rejoin_cycle(uid, ud, FakeBot())
                self.assertTrue(ok, msg)
                self.assertEqual(msg, "started")
                self.assertTrue(ud.data["rej"]["running"])
                self.assertTrue(ud.data["rej"]["log_channel_ok"])
                await asyncio.wait_for(started.wait(), timeout=2)
                task = bot.active_tasks[uid]["rej"]
                await asyncio.gather(task, return_exceptions=True)
            finally:
                bot.rejoin_cycle_task = orig
                bot.active_tasks.pop(uid, None)
        finally:
            bot.USER_DATA_CACHE.pop(uid, None)
            bot.active_tasks.pop(uid, None)

    # ── 14. Menu semantics: statuses, buttons, no false indicators ──
    async def test_menu_status_semantics_and_indicators(self):
        uid = bot.OWNER_ID
        ud = make_ud(["p1", "p2"], make_links(4), uid=uid, log_channel=-100123)
        bot.USER_DATA_CACHE[uid] = ud
        dummy = None
        try:
            # stopped
            self.assertEqual(bot.rejoin_status(uid, ud), "stopped")
            self.assertIn("STOPPED", bot.rejoin_status_label(uid, ud))
            datas = all_callbacks(bot.rejoin_menu(ud))
            self.assertIn("rejoin_start", datas)
            self.assertNotIn("rejoin_pause", datas)
            self.assertNotIn("rejoin_stop", datas)
            self.assertIn("rejoin_settings", datas)
            self.assertIn("rejoin_log_settings", datas)
            labels = [b.text for b in flat_buttons(bot.rejoin_menu(ud))]
            self.assertTrue(any("START" in l for l in labels))
            # interrupted (saved running flag, no live task)
            ud.data["rej"]["running"] = True
            self.assertEqual(bot.rejoin_status(uid, ud), "interrupted")
            self.assertIn("RESUME", [b.text for b in flat_buttons(
                bot.rejoin_menu(ud)) if b.callback_data == "rejoin_start"][0])
            # live running
            dummy = asyncio.create_task(asyncio.sleep(30))
            bot.active_tasks.setdefault(uid, {})["rej"] = dummy
            self.assertEqual(bot.rejoin_status(uid, ud), "running")
            datas = all_callbacks(bot.rejoin_menu(ud))
            self.assertIn("rejoin_pause", datas)
            self.assertIn("rejoin_stop", datas)
            self.assertEqual(datas.count("rejoin_pause"), 1)
            self.assertNotIn("rejoin_start", datas)
            # pausing
            ud.data["rej"]["paused"] = True
            ud.data["rej"]["round_in_progress"] = True
            self.assertEqual(bot.rejoin_status(uid, ud), "pausing")
            self.assertIn("PAUSE PENDING", bot.rejoin_status_label(uid, ud))
            pause_btns = [b for b in flat_buttons(bot.rejoin_menu(ud))
                          if b.callback_data == "rejoin_pause"]
            self.assertEqual(len(pause_btns), 1)
            self.assertIn("CANCEL PAUSE", pause_btns[0].text)
            # paused (live)
            ud.data["rej"]["round_in_progress"] = False
            self.assertEqual(bot.rejoin_status(uid, ud), "paused")
            pause_btns = [b for b in flat_buttons(bot.rejoin_menu(ud))
                          if b.callback_data == "rejoin_pause"]
            self.assertEqual(len(pause_btns), 1)
            self.assertEqual(pause_btns[0].text, "▶️  RESUME")
            # stopping after round
            ud.data["rej"]["running"] = False
            ud.data["rej"]["paused"] = False
            ud.data["rej"]["round_in_progress"] = True
            self.assertEqual(bot.rejoin_status(uid, ud), "stopping")
            datas = all_callbacks(bot.rejoin_menu(ud))
            self.assertNotIn("rejoin_start", datas)
            self.assertNotIn("rejoin_pause", datas)
            self.assertNotIn("rejoin_stop", datas)
            self.assertIn("rejoin_refresh", datas)

            # no status label masquerades as an action button
            dummy.cancel()
            try:
                await dummy
            except asyncio.CancelledError:
                pass
            dummy = None
            bot.active_tasks[uid].pop("rej", None)
            ud.data["rej"]["round_in_progress"] = False
            ud.data["rej"].update(running=False, paused=False)
            labels_map = {b.text: b.callback_data for b in flat_buttons(bot.rejoin_menu(ud))}
            self.assertNotIn(bot.rejoin_status_label(uid, ud), labels_map)
            self.assertNotIn("rejoin_noop", labels_map.values())

            # indicators must reflect OFF truthfully
            ud.data["rej"]["notifications"] = False
            labels = [b.text for b in flat_buttons(bot.log_settings_menu(ud))]
            self.assertTrue(any("Notifications: OFF" in l for l in labels))
            self.assertFalse(any("✅" in l and "Notifications" in l for l in labels))
            ud.data["rej"]["log_channel_id"] = "-100123"
            ud.data["rej"]["log_channel_ok"] = False
            labels = [b.text for b in flat_buttons(bot.log_settings_menu(ud))]
            self.assertTrue(any("Invalid — verify again" in l for l in labels))
            self.assertFalse(any("✓" in l for l in labels))
            proxy_labels = [b.text for b in flat_buttons(bot.settings_menu(ud))]
            self.assertFalse(any("🟢" in l for l in proxy_labels))
            acc_labels = [b.text for b in flat_buttons(bot.accounts_menu(ud))]
            self.assertTrue(any("🟢" in l and "p1" in l for l in acc_labels))
            ud.data["acc"]["p1"]["active"] = False
            acc_labels = [b.text for b in flat_buttons(bot.accounts_menu(ud))]
            self.assertTrue(any("🔴" in l and "p1" in l for l in acc_labels))
        finally:
            if dummy is not None:
                dummy.cancel()
                try:
                    await dummy
                except asyncio.CancelledError:
                    pass
            bot.active_tasks.pop(uid, None)
            bot.USER_DATA_CACHE.pop(uid, None)

    # ── 15. Callback toggles, navigation, reset guards, log test ──
    async def test_callbacks_toggles_reset_and_single_answer(self):
        uid = bot.OWNER_ID
        ud = make_ud(["p1"], make_links(4), uid=uid, log_channel=-100123)
        bot.USER_DATA_CACHE[uid] = ud
        try:
            # navigation & no double answers
            for cb in ("back_main", "menu_dashboard", "menu_accounts",
                       "menu_rejoin", "menu_logs", "menu_help",
                       "menu_settings", "menu_rejoin", "rejoin_refresh"):
                q, ctx = await press(uid, cb)
                self.assertEqual(len(q.answers), 1, cb)
                self.assertTrue(q.edits, cb)
                self.assertFalse(any("Error:" in e[0] for e in q.edits), cb)
            # toggles
            q, _ = await press(uid, "rejoin_logmode_cycle")
            self.assertEqual(ud.data["rej"]["log_mode"], "detailed")
            q, _ = await press(uid, "rejoin_logmode_cycle")
            self.assertEqual(ud.data["rej"]["log_mode"], "errors_only")
            q, _ = await press(uid, "rejoin_logmode_cycle")
            self.assertEqual(ud.data["rej"]["log_mode"], "round_summary")
            q, _ = await press(uid, "rejoin_notify_toggle")
            self.assertFalse(ud.data["rej"]["notifications"])
            q, _ = await press(uid, "rejoin_notify_toggle")
            self.assertTrue(ud.data["rej"]["notifications"])
            q, _ = await press(uid, "rejoin_retry_toggle")
            self.assertFalse(ud.data["rej"]["retry_on_flood"])
            self.assertNotIn("rejoin_autoapp_toggle",
                             all_callbacks(bot.rejoin_settings_menu(ud)))
            # input prompts
            q, ctx = await press(uid, "rejoin_set_chunk")
            self.assertEqual(ctx.user_data.get("_state"), bot.SET_CHUNK_SIZE)
            self.assertIn("CHUNK SIZE", q.edits[-1][0])
            q, ctx = await press(uid, "rejoin_set_log_channel")
            self.assertEqual(ctx.user_data.get("_state"), bot.SET_LOG_CHANNEL)
            self.assertIn("SET LOG CHANNEL", q.edits[-1][0])
            q, _ = await press(uid, "rejoin_stats")
            self.assertIn("JOIN CYCLE STATISTICS", q.edits[-1][0])
            # stale state is cleared by any callback
            ctx = FakeCtx()
            ctx.user_data["_state"] = 42
            q, ctx = await press(uid, "back_main", ctx)
            self.assertNotIn("_state", ctx.user_data)

            # reset guard while active
            dummy = asyncio.create_task(asyncio.sleep(30))
            bot.active_tasks.setdefault(uid, {})["rej"] = dummy
            try:
                q, _ = await press(uid, "reset_settings_confirm")
                self.assertIn("Cannot reset", q.edits[-1][0])
                self.assertTrue(q.answers[0][1])
            finally:
                dummy.cancel()
                try:
                    await dummy
                except asyncio.CancelledError:
                    pass
                bot.active_tasks[uid].pop("rej", None)
            ud.data["rej"].update(chunk_size=9, round_gap_minutes=40,
                                  join_delay=20, leave_delay=20,
                                  max_retries=5, retry_on_flood=False,
                                  log_mode="detailed",
                                  notifications=False, joined_count=7)
            q, _ = await press(uid, "reset_settings_confirm")
            rej = ud.data["rej"]
            self.assertEqual((rej["chunk_size"], rej["round_gap_minutes"],
                              rej["join_delay"], rej["leave_delay"],
                              rej["max_retries"]), (2, 5, 3, 3, 2))
            self.assertTrue(rej["retry_on_flood"])
            self.assertNotIn("auto_approve", rej)
            self.assertEqual(rej["log_mode"], "round_summary")
            self.assertTrue(rej["notifications"])
            self.assertEqual(rej["joined_count"], 7)
            q, _ = await press(uid, "reset_stats_confirm")
            self.assertEqual(rej["joined_count"], 0)
            self.assertEqual(rej["failed_count"], 0)
            # log channel test success + failure flips flag
            q, _ = await press(uid, "rejoin_test_log_channel")
            self.assertTrue(ud.data["rej"]["log_channel_ok"])
            self.assertIn("Test message sent", q.edits[-1][0])
            bot.USER_DATA_CACHE[uid] = ud
            # swap context bot to failing one
            q2 = FakeQuery("rejoin_test_log_channel", uid)
            ctx2 = FakeCtx(FakeBot(fail_send=True))
            await bot.button_handler(FakeCallbackUpdate(q2), ctx2)
            self.assertFalse(ud.data["rej"]["log_channel_ok"])
            self.assertIn("Test failed", q2.edits[-1][0])
            # proxy disable button
            ud.data["proxy"]["enabled"] = True
            q, _ = await press(uid, "proxy_off")
            self.assertFalse(ud.data["proxy"]["enabled"])
            # stop while not live / pause while stopped answer with alert once
            q, _ = await press(uid, "rejoin_stop")
            self.assertEqual(len(q.answers), 1)
            q, _ = await press(uid, "rejoin_pause")
            self.assertEqual(len(q.answers), 1)
            self.assertTrue(q.answers[0][1])
            # unknown callback gracefully answers
            q, _ = await press(uid, "definitely_unknown")
            self.assertEqual(len(q.answers), 1)
        finally:
            bot.active_tasks.pop(uid, None)
            bot.USER_DATA_CACHE.pop(uid, None)

    # ── 16. SET_LOG_CHANNEL: validate before save, keep retry state ──
    async def test_log_channel_message_validation_before_save(self):
        uid = bot.OWNER_ID
        ud = make_ud(["p1"], make_links(2), uid=uid,
                     log_channel=-100111, log_channel_ok=True)
        bot.USER_DATA_CACHE[uid] = ud
        try:
            # invite link rejected, old verified channel untouched
            ctx, upd = await send_state(uid, bot.SET_LOG_CHANNEL,
                                        "https://t.me/+invitehash")
            self.assertEqual(ctx.user_data["_state"], bot.SET_LOG_CHANNEL)
            self.assertIn("Invite links are not supported", upd.message.replies[-1][0])
            self.assertEqual(ud.data["rej"]["log_channel_id"], -100111)
            self.assertTrue(ud.data["rej"]["log_channel_ok"])
            # invalid format stays in state
            ctx, upd = await send_state(uid, bot.SET_LOG_CHANNEL, "!!! bad")
            self.assertEqual(ctx.user_data["_state"], bot.SET_LOG_CHANNEL)
            self.assertIn("Invalid channel", upd.message.replies[-1][0])
            # no permission: rejected, not saved, old channel still verified
            bad_bot = FakeBot(member_status="left")
            ctx, upd = await send_state(uid, bot.SET_LOG_CHANNEL,
                                        "-100222", b=bad_bot)
            self.assertEqual(ctx.user_data["_state"], bot.SET_LOG_CHANNEL)
            self.assertIn("rejected — nothing was saved", upd.message.replies[-1][0])
            self.assertIn("administrator", upd.message.replies[-1][0])
            self.assertEqual(ud.data["rej"]["log_channel_id"], -100111)
            self.assertTrue(ud.data["rej"]["log_channel_ok"])
            self.assertEqual(len(bad_bot.messages), 0)
            # test send failure also rejected
            ctx, upd = await send_state(uid, bot.SET_LOG_CHANNEL, "-100222",
                                        b=FakeBot(fail_send=True))
            self.assertEqual(ctx.user_data["_state"], bot.SET_LOG_CHANNEL)
            self.assertIn("Test message failed", upd.message.replies[-1][0])
            self.assertEqual(ud.data["rej"]["log_channel_id"], -100111)
            # success saves normalized id + verified, sends real test message
            good_bot = FakeBot()
            ctx, upd = await send_state(uid, bot.SET_LOG_CHANNEL,
                                        "https://t.me/mychannel", b=good_bot)
            self.assertIsNone(ctx.user_data["_state"])
            self.assertEqual(ud.data["rej"]["log_channel_id"], "@mychannel")
            self.assertTrue(ud.data["rej"]["log_channel_ok"])
            self.assertEqual(good_bot.messages[-1]["chat_id"], "@mychannel")
            self.assertIn("verified and saved", upd.message.replies[-1][0])
            self.assertIn("mychannel (verified)",
                          bot.render_log_settings_text(ud))
        finally:
            bot.USER_DATA_CACHE.pop(uid, None)

    # ── 17. Settings inputs + proxy validation ──
    async def test_settings_inputs_and_proxy(self):
        uid = bot.OWNER_ID
        ud = make_ud(["p1"], make_links(2), uid=uid)
        bot.USER_DATA_CACHE[uid] = ud
        try:
            ctx, upd = await send_state(uid, bot.SET_CHUNK_SIZE, "4")
            self.assertEqual(ud.data["rej"]["chunk_size"], 4)
            self.assertIsNone(ctx.user_data["_state"])
            ctx, upd = await send_state(uid, bot.SET_CHUNK_SIZE, "11")
            self.assertEqual(ctx.user_data["_state"], bot.SET_CHUNK_SIZE)
            self.assertIn("1–10", upd.message.replies[-1][0])
            ctx, _ = await send_state(uid, bot.SET_ROUND_GAP, "15m")
            self.assertEqual(ud.data["rej"]["round_gap_minutes"], 15)
            self.assertIsNone(ctx.user_data["_state"])
            ctx, _ = await send_state(uid, bot.SET_ROUND_GAP, "121")
            self.assertEqual(ctx.user_data["_state"], bot.SET_ROUND_GAP)
            ctx, _ = await send_state(uid, bot.SET_JOIN_DELAY, "5s")
            self.assertEqual(ud.data["rej"]["join_delay"], 5)
            ctx, _ = await send_state(uid, bot.SET_JOIN_DELAY, "0")
            self.assertEqual(ctx.user_data["_state"], bot.SET_JOIN_DELAY)
            ctx, _ = await send_state(uid, bot.SET_LEAVE_DELAY, "7")
            self.assertEqual(ud.data["rej"]["leave_delay"], 7)
            ctx, _ = await send_state(uid, bot.SET_MAX_RETRIES, "0")
            self.assertEqual(ud.data["rej"]["max_retries"], 0)
            ctx, _ = await send_state(uid, bot.SET_MAX_RETRIES, "6")
            self.assertEqual(ctx.user_data["_state"], bot.SET_MAX_RETRIES)
            # proxy validation
            ctx, upd = await send_state(uid, bot.PROXY_HOST, "bad format")
            self.assertEqual(ctx.user_data["_state"], bot.PROXY_HOST)
            ctx, upd = await send_state(uid, bot.PROXY_HOST, "1.2.3.4 99999")
            self.assertEqual(ctx.user_data["_state"], bot.PROXY_HOST)
            ctx, upd = await send_state(uid, bot.PROXY_HOST,
                                        "1.2.3.4 1080 user pass")
            self.assertIsNone(ctx.user_data["_state"])
            px = ud.data["proxy"]
            self.assertTrue(px["enabled"])
            self.assertEqual((px["host"], px["port"], px["username"],
                              px["password"]), ("1.2.3.4", 1080, "user", "pass"))
            ctx, upd = await send_state(uid, bot.PROXY_HOST, "off")
            self.assertFalse(ud.data["proxy"]["enabled"])
        finally:
            bot.USER_DATA_CACHE.pop(uid, None)

    # ── 18. Link adding: bulk direct-add, warning, full-file import ──
    async def test_link_adding_bulk_and_file_import(self):
        uid = bot.OWNER_ID
        ud = make_ud(["p1"], [], uid=uid, log_channel=-100123)
        bot.USER_DATA_CACHE[uid] = ud
        orig_get_client = bot.get_client
        orig_check_dead = bot.check_link_dead
        dead_calls = []

        async def no_client(phone, user_data):
            return None

        async def dead_only(client, link):
            dead_calls.append(link)
            return True

        bot.get_client = no_client
        bot.check_link_dead = dead_only
        try:
            b = FakeBot()
            # manual text input adds all links directly — no approval queue
            ctx, upd = await send_state(
                uid, bot.SEND_LINKS,
                "https://t.me/groupone\nhttps://t.me/grouptwo t.me/groupthree", b=b)
            self.assertIsNone(ctx.user_data["_state"])
            self.assertNotIn("approval_queue", ctx.user_data)
            self.assertEqual(ud.data["rej"]["approved"],
                             ["https://t.me/groupone", "https://t.me/grouptwo",
                              "https://t.me/groupthree"])
            self.assertEqual(ud.data["rej"]["blacklist"], [])
            reply_text = upd.message.replies[-1][0]
            self.assertIn("Added 3 new link(s)", reply_text)
            self.assertIn("Total approved: <b>3</b>", reply_text)
            self.assertFalse(any("APPROVE LINK?" in m["text"] for m in b.messages))
            self.assertEqual(dead_calls, [])

            # re-adding clears legacy denied entries, never duplicates
            ud.data["rej"]["denied"] = ["https://t.me/grouptwo"]
            ctx, upd = await send_state(
                uid, bot.SEND_LINKS,
                "https://t.me/groupone https://t.me/grouptwo", b=b)
            self.assertIsNone(ctx.user_data["_state"])
            self.assertEqual(ud.data["rej"]["approved"].count("https://t.me/groupone"), 1)
            self.assertIn("already approved", upd.message.replies[-1][0])
            self.assertEqual(ud.data["rej"]["denied"], [])

            # near Telegram's 4096-char limit -> refuse and offer file import
            long_text = "\n".join("https://t.me/g%04d" % i for i in range(250))
            self.assertGreaterEqual(len(long_text), 3900)
            ctx, upd = await send_state(uid, bot.SEND_LINKS, long_text, b=b)
            self.assertIsNone(ctx.user_data["_state"])
            self.assertIn("Message is too long", upd.message.replies[-1][0])
            self.assertIn("Import File", upd.message.replies[-1][0])
            kb = upd.message.replies[-1][1]["reply_markup"]
            self.assertIn("rejoin_import_file", all_callbacks(kb))
            self.assertEqual(len(ud.data["rej"]["approved"]), 3)

            # file import: 600 links must all be stored, no truncation
            class Doc:
                file_size = 25000

                async def get_file(self):
                    class F:
                        async def download_as_bytearray(self):
                            lines = ["https://t.me/file%04d" % i for i in range(600)]
                            return bytearray(("\n".join(lines) + "\n").encode())
                    return F()

            upd2 = FakeMessageUpdate(uid, "", document=Doc())
            ctx2 = FakeCtx(b)
            ctx2.user_data["_state"] = bot.WAIT_FILE
            await bot.message_handler(upd2, ctx2)
            self.assertIsNone(ctx2.user_data["_state"])
            self.assertEqual(len(ud.data["rej"]["approved"]), 603)
            self.assertEqual(ud.data["rej"]["approved"][-1], "https://t.me/file0599")
            self.assertIn("Imported 600 link(s), added 600 new", upd2.message.replies[-1][0])
            self.assertIn("Total approved: <b>603</b>", upd2.message.replies[-1][0])
            screen, kb2 = bot.render_links_screen(ud, 0)
            self.assertIn("APPROVED LINKS (603)", screen)
            self.assertIn("Page 1 / 76", screen)
            self.assertEqual(dead_calls, [])

            # file import normalizes all supported link forms, including private c/ links
            class Doc2(Doc):
                async def get_file(self):
                    class F:
                        async def download_as_bytearray(self):
                            return bytearray((
                                "https://telegram.me/FileGroup\n"
                                "tg://join?invite=NewHash\n"
                                "https://t.me/FileGroup/42\n"
                                "https://t.me/c/12345\n"
                                "https://t.me/file0000\n").encode())
                    return F()

            upd3 = FakeMessageUpdate(uid, "", document=Doc2())
            ctx3 = FakeCtx(b)
            ctx3.user_data["_state"] = bot.WAIT_FILE
            await bot.message_handler(upd3, ctx3)
            self.assertIsNone(ctx3.user_data["_state"])
            approved = ud.data["rej"]["approved"]
            self.assertIn("https://t.me/FileGroup", approved)
            self.assertIn("https://t.me/+NewHash", approved)
            self.assertEqual(approved.count("https://t.me/FileGroup"), 1)
            self.assertIn("https://t.me/c/12345", approved)
            self.assertIn("Imported 4 link(s), added 3 new", upd3.message.replies[-1][0])
            self.assertEqual(len(approved), 606)
            self.assertEqual(dead_calls, [])
        finally:
            bot.get_client = orig_get_client
            bot.check_link_dead = orig_check_dead
            bot.USER_DATA_CACHE.pop(uid, None)

    # ── 19. Authorized users + owner commands ──
    async def test_auth_users_and_owner_commands(self):
        owner = bot.OWNER_ID
        target = 880003
        orig_users = set(bot.AUTHORIZED_USERS)
        saved_path = bot.DATA_DIR / "authorized_users.json"
        saved_backup = saved_path.read_text() if saved_path.exists() else None
        try:
            bot.AUTHORIZED_USERS = set()
            class CmdUpdate:
                def __init__(self, uid, text=""):
                    self.effective_user = types.SimpleNamespace(id=uid)
                    self.message = FakeMessage(text)

            async def run_cmd(func, uid, args):
                upd = CmdUpdate(uid)
                ctx = types.SimpleNamespace(args=args, bot=FakeBot(),
                                            user_data={})
                await func(upd, ctx)
                return upd.message

            msg = await run_cmd(bot.adduser_cmd, target, ["123"])
            self.assertIn("Only the owner", msg.replies[-1][0])
            msg = await run_cmd(bot.adduser_cmd, owner, ["abc"])
            self.assertIn("Invalid user ID", msg.replies[-1][0])
            msg = await run_cmd(bot.adduser_cmd, owner, [str(target)])
            self.assertIn("added", msg.replies[-1][0])
            self.assertIn(target, bot.AUTHORIZED_USERS)
            msg = await run_cmd(bot.listusers_cmd, owner, [])
            self.assertIn(str(target), msg.replies[-1][0])
            msg = await run_cmd(bot.removeuser_cmd, owner, [str(target)])
            self.assertIn("Removed", msg.replies[-1][0])
            self.assertNotIn(target, bot.AUTHORIZED_USERS)

            # message handler AUTH_USER_ADD
            bot.USER_DATA_CACHE[owner] = make_ud([], [], uid=owner)
            ctx, upd = await send_state(owner, bot.AUTH_USER_ADD, "not-int")
            self.assertEqual(ctx.user_data["_state"], bot.AUTH_USER_ADD)
            ctx, upd = await send_state(owner, bot.AUTH_USER_ADD, str(target))
            self.assertIsNone(ctx.user_data["_state"])
            self.assertIn(target, bot.AUTHORIZED_USERS)
            self.assertIn("added", upd.message.replies[-1][0])
            # non-owner authorized user cannot use auth add state
            bot.AUTHORIZED_USERS.add(target)
            bot.USER_DATA_CACHE[target] = make_ud([], [], uid=target)
            ctx, upd = await send_state(target, bot.AUTH_USER_ADD, "999999")
            self.assertIsNone(ctx.user_data["_state"])
            self.assertIn("Only the owner", upd.message.replies[-1][0])
            self.assertNotIn(999999, bot.AUTHORIZED_USERS)
            # callback settings → authorized users only owner
            bot.USER_DATA_CACHE[owner] = make_ud([], [], uid=owner)
            q, _ = await press(owner, "auth_users")
            self.assertIn("AUTHORIZED USERS", q.edits[-1][0])
            q, _ = await press(target, "auth_users",
                               b=FakeBot())
            self.assertTrue(q.answers[0][1])
            # remove via callback
            q, _ = await press(owner, f"auth_user_rm_{target}")
            self.assertNotIn(target, bot.AUTHORIZED_USERS)
        finally:
            bot.AUTHORIZED_USERS = orig_users
            if saved_backup is None:
                if saved_path.exists():
                    saved_path.unlink()
            else:
                saved_path.write_text(saved_backup)
            bot.USER_DATA_CACHE.pop(owner, None)
            bot.USER_DATA_CACHE.pop(target, None)

    # ── 20. Link/blacklist/export/backup callbacks ──
    async def test_links_export_and_no_blacklist_ui(self):
        uid = bot.OWNER_ID
        ud = make_ud(["p1"], make_links(10), uid=uid, log_channel=-100123)
        bot.USER_DATA_CACHE[uid] = ud
        try:
            q, ctx = await press(uid, "rejoin_links")
            self.assertIn("APPROVED LINKS (10)", q.edits[-1][0])
            self.assertNotIn("BLACKLIST", q.edits[-1][0])
            cbs = all_callbacks(q.edits[-1][1]["reply_markup"])
            self.assertNotIn("rejoin_blacklist", cbs)
            self.assertNotIn("rejoin_scan_links", cbs)
            self.assertNotIn("rejoin_link_types", cbs)
            q, ctx = await press(uid, "links_page_1")
            self.assertIn("Page 2 / 2", q.edits[-1][0])
            q, ctx = await press(uid, "links_remove_0")
            self.assertEqual(len(ud.data["rej"]["approved"]), 9)
            self.assertIn("Removed", q.edits[-1][0])
            q, ctx = await press(uid, "rejoin_export_menu")
            self.assertIn("EXPORT LINKS", q.edits[-1][0])
            # export sends document
            b = FakeBot()
            q, _ = await press(uid, "export_all", b=b)
            self.assertTrue(any(m.get("doc") for m in b.messages))
            q, _ = await press(uid, "rejoin_clear_links")
            self.assertEqual(ud.data["rej"]["approved"], [])
            q, _ = await press(uid, "rejoin_clear_links")
            self.assertIn("cleared", q.answers[0][0].lower())
        finally:
            bot.USER_DATA_CACHE.pop(uid, None)

    # ── 21. Startup resume check, resume_all/resume_stop ──
    async def test_restart_resume_check_and_buttons(self):
        owner = bot.OWNER_ID
        uid2 = 880004
        uid3 = 880005
        saved_store = copy.deepcopy(STORAGE.store)
        orig_users = set(bot.AUTHORIZED_USERS)
        orig_task = bot.rejoin_cycle_task
        orig_sleep = bot.asyncio.sleep
        try:
            bot.AUTHORIZED_USERS = {uid2}
            STORAGE.store = {
                "user:%d:data" % owner: {
                    "acc": {"p1": {"ss": "s1", "active": True}},
                    "rej": {"approved": ["https://t.me/g1"],
                            "log_channel_id": -100123,
                            "log_channel_ok": True,
                            "running": True, "paused": False,
                            "cycle_state": {"round_no": 2}}},
                "user:%d:data" % uid2: {
                    "rej": {"running": True, "paused": True,
                            "cycle_state": {"round_no": 9}}},
                "user:%d:data" % uid3: {
                    "rej": {"running": True, "paused": False,
                            "cycle_state": {"round_no": 3}}},
            }
            prompts = FakeBot()
            app = types.SimpleNamespace(bot=prompts)

            async def fast_sleep(sec):
                return None

            bot.asyncio.sleep = fast_sleep
            await bot.check_resume_tasks(app)
            self.assertEqual(len(prompts.messages), 1)
            self.assertEqual(prompts.messages[0]["chat_id"], owner)
            txt = prompts.messages[0]["text"]
            self.assertIn("Bot Restarted", txt)
            self.assertIn("round #2", txt)
            self.assertNotIn("round #9", txt)
            kb = prompts.messages[0]["kwargs"]["reply_markup"]
            self.assertEqual(all_callbacks(kb), ["resume_all", "resume_stop"])

            # resume_stop keeps stopped
            bot.USER_DATA_CACHE[owner] = make_ud(
                ["p1"], ["https://t.me/g1"], uid=owner, log_channel=-100123)
            bot.USER_DATA_CACHE[owner].data["rej"]["running"] = True
            q, _ = await press(owner, "resume_stop")
            self.assertFalse(bot.USER_DATA_CACHE[owner].data["rej"]["running"])
            self.assertFalse(bot.USER_DATA_CACHE[owner].data["rej"]["paused"])

            # resume_all revalidates and launches the Join Cycle task
            started = asyncio.Event()

            async def fake_task(user_id, task_bot):
                started.set()
                await asyncio.sleep(0)

            bot.rejoin_cycle_task = fake_task
            bot.USER_DATA_CACHE[owner] = make_ud(
                ["p1"], ["https://t.me/g1"], uid=owner, log_channel=-100123,
                log_channel_ok=True)
            ud = bot.USER_DATA_CACHE[owner]
            ud.data["rej"]["running"] = True
            ud.data["rej"]["paused"] = False
            q, _ = await press(owner, "resume_all")
            await asyncio.wait_for(started.wait(), timeout=2)
            self.assertTrue(ud.data["rej"]["running"])
            self.assertTrue(ud.data["rej"]["log_channel_ok"])
            self.assertIn("resumed", q.answers[0][0].lower())
            await asyncio.gather(*[t for t in bot.active_tasks.get(owner, {}).values()
                                   if not t.done()], return_exceptions=True)
        finally:
            bot.asyncio.sleep = orig_sleep
            bot.rejoin_cycle_task = orig_task
            bot.AUTHORIZED_USERS = orig_users
            STORAGE.store = saved_store
            bot.USER_DATA_CACHE.pop(owner, None)
            bot.USER_DATA_CACHE.pop(uid2, None)
            bot.USER_DATA_CACHE.pop(uid3, None)
            bot.active_tasks.pop(owner, None)

    # ── 22. Account login flow: re-login callback, OTP, 2FA ──
    async def test_relogin_callback_and_otp_2fa_flow(self):
        uid = bot.OWNER_ID
        ud = make_ud(["p1"], make_links(2), uid=uid, log_channel=-100123)
        ud.data["acc"]["p1"]["active"] = False
        bot.USER_DATA_CACHE[uid] = ud
        orig_tg = bot.TelegramClient
        orig_save = bot.StringSession.save
        events = []

        class FakeSession:
            pass

        class FakeTG:
            def __init__(self, session, api_id, api_hash):
                self.session = FakeSession()
                self.fail_code = False
                self.fail_password = True
                self.need_2fa = True

            async def connect(self):
                events.append("connect")

            async def send_code_request(self, phone):
                events.append(("code", phone))
                if self.fail_code:
                    raise RuntimeError("code request failed")

            async def sign_in(self, phone=None, code=None, password=None):
                events.append(("sign_in", phone, code, password))
                if password is None:
                    from telethon.errors import PhoneCodeInvalidError
                    if self.need_2fa:
                        from telethon.errors import SessionPasswordNeededError
                        raise SessionPasswordNeededError(None)
                    raise PhoneCodeInvalidError(None)
                return True

            async def get_me(self):
                return types.SimpleNamespace(first_name="Test",
                                             last_name="User")

            async def disconnect(self):
                events.append("disconnect")

        try:
            bot.TelegramClient = FakeTG
            bot.StringSession.save = classmethod(lambda cls, s: "saved-sess")
            # re-login callback requests code and sets OTP state
            q, ctx = await press(uid, "relogin_acc_p1")
            self.assertEqual(ctx.user_data["_state"], bot.OTP)
            self.assertEqual(ctx.user_data["_temp"],
                             {"phone": "p1", "relogin": True})
            self.assertIn("session_p1", ctx.user_data)
            self.assertIn("RE-LOGIN", q.edits[-1][0])

            # invalid non-numeric code stays OTP
            ctx.bot = FakeBot()
            upd = FakeMessageUpdate(uid, "abc")
            await bot.message_handler(upd, ctx)
            self.assertEqual(ctx.user_data["_state"], bot.OTP)
            # valid code → 2FA required
            upd = FakeMessageUpdate(uid, "1 2 3 4 5")
            await bot.message_handler(upd, ctx)
            self.assertEqual(ctx.user_data["_state"], bot.PASSWORD)
            # wrong/normal 2FA password success saves new session
            upd = FakeMessageUpdate(uid, "my-password")
            await bot.message_handler(upd, ctx)
            self.assertIsNone(ctx.user_data["_state"])
            acc = ud.data["acc"]["p1"]
            self.assertEqual(acc["ss"], "saved-sess")
            self.assertTrue(acc["active"])
            self.assertEqual(acc["name"], "Test User")
            self.assertIn("disconnect", events)

            # code request failure path leaves no pending state
            class FailTG(FakeTG):
                def __init__(self, *a):
                    super().__init__(*a)
                    self.fail_code = True

            bot.TelegramClient = FailTG
            q2, ctx2 = await press(uid, "relogin_acc_p1")
            self.assertIn("Re-login failed", q2.edits[-1][0])
            self.assertNotIn("_state", ctx2.user_data)
            self.assertNotIn("session_p1", ctx2.user_data)
            # unknown account
            q3, ctx3 = await press(uid, "relogin_acc_999")
            self.assertIn("Account not found", q3.edits[-1][0])
        finally:
            bot.TelegramClient = orig_tg
            bot.StringSession.save = orig_save
            bot.USER_DATA_CACHE.pop(uid, None)

    # ── 23. Join requests + extra error classifications ──
    async def test_join_requests_and_extra_error_classifications(self):
        links = make_links(8)
        ud = make_ud(["c1", "c2", "c3", "c4", "c5", "c6", "c7", "c8"],
                     links, chunk_size=1, gap=5)

        def behavior(client, action, link):
            if action != "join":
                return None
            return {
                "c1": InviteRequestSentError(None),
                "c2": ChannelsTooMuchError(None),
                "c3": UserKickedError(None),
                "c4": UserBannedInChannelError(None),
                "c5": ChatAdminRequiredError(None),
                "c6": UserDeactivatedError(None),
                "c7": ChatForbiddenError(None),
                "c8": None,
            }[client.phone]

        world = World(behavior=behavior)
        engine, fbot, _, _ = make_engine(ud, world)
        res = await engine.execute_round()
        by_label = {r["label"]: r for r in res["accounts"]}
        self.assertEqual(
            (by_label["A1"]["join"][0]["outcome"],
             by_label["A1"]["join"][0].get("reason")), ("request", None))
        self.assertEqual(by_label["A2"]["join"][0]["reason"], "limit")
        self.assertEqual(by_label["A3"]["join"][0]["reason"], "kicked")
        self.assertEqual(by_label["A4"]["join"][0]["reason"], "banned")
        self.assertEqual(by_label["A5"]["join"][0]["reason"], "private")
        self.assertEqual(by_label["A6"]["join"][0]["reason"], "session")
        self.assertEqual(by_label["A7"]["join"][0]["reason"], "forbidden")
        self.assertEqual(by_label["A8"]["join"][0]["outcome"], "ok")
        self.assertEqual(res["counts"], {
            "join_ok": 1, "leave_ok": 0, "warn": 0,
            "fail": 6, "skip": 0, "request": 1})
        txt = fbot.log_texts(-1001234567890)[0]
        self.assertEqual(fbot.messages[0]["kwargs"].get("parse_mode"),
                         bot.ParseMode.HTML)
        self.assertRegex(txt, r"A1\s+0\s+0\s+0\s+0\s+1\s+REQUEST")
        self.assertRegex(txt, r"A2\s+0\s+0\s+0\s+1\s+0\s+FAIL")
        self.assertRegex(txt, r"A8\s+1\s+0\s+0\s+0\s+0\s+OK")
        for expected in (
                "join request sent",
                "account channel limit reached",
                "account kicked from group",
                "account banned in group",
                "private group / no access",
                "session invalid — re-login required",
                "chat forbidden — account banned or group restricted"):
            self.assertIn(expected, txt)
        self.assertIn("Join requests sent: 1", txt)

    # ── 24. Long HTML logs split safely with balanced tags ──
    async def test_log_splitting_keeps_html_balanced(self):
        text = "<pre>\n" + "\n".join("ROW%03d  1  2  3" % i for i in range(300)) + "\n</pre>"
        chunks = bot._split_log_text(text, limit=500)
        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            self.assertLessEqual(len(chunk), 500)
            self.assertEqual(chunk.count("<pre>"), chunk.count("</pre>"))
            self.assertTrue(chunk.startswith("<pre>"))
            self.assertTrue(chunk.endswith("</pre>"))
        combined = "\n".join(c[len("<pre>"):-len("</pre>")].strip("\n")
                             for c in chunks)
        self.assertEqual(combined.count("ROW"), 300)
        self.assertIn("ROW000", combined)
        self.assertIn("ROW299", combined)

        tagged = "<b>\n" + "\n".join("line %03d" % i for i in range(120)) + "\n</b>"
        tchunks = bot._split_log_text(tagged, limit=260)
        self.assertGreater(len(tchunks), 1)
        for chunk in tchunks:
            self.assertLessEqual(len(chunk), 260)
            self.assertEqual(chunk.count("<b>"), chunk.count("</b>"))
            self.assertTrue(chunk.startswith("<b>"))
            self.assertTrue(chunk.endswith("</b>"))

    # ── 25. Member tracking during joins + export filter from stored data ──
    async def test_member_tracking_during_join_and_export_filter(self):
        uid = bot.OWNER_ID
        links = ["https://t.me/groupone", "https://t.me/chanone",
                 "https://t.me/discchan", "https://t.me/+InviteGroup1",
                 "https://t.me/groupfive"]
        ud = make_ud(["+91111"], links, chunk_size=1, gap=5, uid=uid)
        ud.data["rej"]["filter_enabled"] = True
        bot.USER_DATA_CACHE[uid] = ud
        members_map = {"https://t.me/groupone": 1500,
                       "https://t.me/chanone": 2500,
                       "https://t.me/discchan": 900,
                       "https://t.me/+InviteGroup1": 42,
                       "https://t.me/groupfive": 7000}
        entities = {
            "https://t.me/groupone": types.SimpleNamespace(
                title="Group One", broadcast=False, megagroup=True,
                participants_count=None, link="https://t.me/groupone"),
            "https://t.me/chanone": types.SimpleNamespace(
                title="Chan One", broadcast=True, megagroup=False,
                participants_count=None, link="https://t.me/chanone"),
            "https://t.me/discchan": types.SimpleNamespace(
                title="Disc Chan", broadcast=True, megagroup=False,
                participants_count=None, link="https://t.me/discchan"),
            "https://t.me/+InviteGroup1": types.SimpleNamespace(
                title="Invite Group", broadcast=False, megagroup=True,
                participants_count=None, link="https://t.me/+InviteGroup1"),
            "https://t.me/groupfive": types.SimpleNamespace(
                title="Group Five", broadcast=False, megagroup=True,
                participants_count=None, link="https://t.me/groupfive"),
        }

        def behavior(client, action, link):
            if action == "entity":
                return entities.get(link)
            if action == "full":
                if link == "https://t.me/discchan":
                    return types.SimpleNamespace(
                        full_chat=types.SimpleNamespace(
                            participants_count=900, linked_chat_id=777))
                return members_map.get(link, 0)
            if action == "check" and link == "https://t.me/+InviteGroup1":
                return ChatInviteAlready(entities[link])
            return None

        world = World(behavior=behavior)
        engine, _fbot, _sleeper, _clock = make_engine(ud, world)
        try:
            await engine.execute_round()  # joins groupone
            meta = ud.data["rej"]["link_meta"]
            self.assertEqual(meta["https://t.me/groupone"]["kind"], "group")
            self.assertEqual(meta["https://t.me/groupone"]["members"], 1500)
            first_checked = meta["https://t.me/groupone"]["checked_at"]
            self.assertTrue(first_checked)

            await engine.execute_round()  # leaves groupone, joins chanone
            await engine.execute_round()  # joins discchan
            await engine.execute_round()  # joins invite group
            await engine.execute_round()  # joins groupfive
            meta = ud.data["rej"]["link_meta"]
            self.assertEqual(meta["https://t.me/chanone"]["kind"], "channel")
            self.assertEqual(meta["https://t.me/chanone"]["members"], 2500)
            self.assertEqual(meta["https://t.me/discchan"]["kind"],
                             "channel_discussion")
            self.assertEqual(meta["https://t.me/+InviteGroup1"]["kind"], "group")
            self.assertEqual(meta["https://t.me/+InviteGroup1"]["members"], 42)
            self.assertEqual(bot._stored_member_count(ud), 5)

            await engine.execute_round()  # wraps to groupone again
            meta = ud.data["rej"]["link_meta"]
            # dedupe: groupone is NOT re-fetched on the second join
            self.assertEqual(meta["https://t.me/groupone"]["checked_at"],
                             first_checked)

            # Export filtering uses stored data only
            self.assertEqual(bot._links_with_min_members(ud, 0), links)
            self.assertEqual(bot._links_with_min_members(ud, 1000),
                             ["https://t.me/groupone", "https://t.me/chanone",
                              "https://t.me/groupfive"])
            self.assertEqual(bot._links_with_min_members(ud, 2000),
                             ["https://t.me/chanone", "https://t.me/groupfive"])

            # Rejoining screens stay clean: no old filter section/buttons
            self.assertNotIn("Unknown", bot.render_dashboard_text(ud))
            self.assertNotIn("Unknown", bot.render_rejoin_text(ud))
            self.assertNotIn("menu_linkfilter",
                             all_callbacks(bot.main_menu()))
            screen, kb = bot.render_links_screen(ud, 0)
            self.assertIn("rejoin_export_menu", all_callbacks(kb))
            for cb in ("rejoin_scan_links", "rejoin_link_types",
                       "rejoin_blacklist", "linkfilter_scan"):
                self.assertNotIn(cb, all_callbacks(kb))

            # Export menu + preset download
            q, _ctx = await press(uid, "rejoin_export_menu")
            self.assertIn("EXPORT LINKS", q.edits[-1][0])
            ecbs = all_callbacks(q.edits[-1][1]["reply_markup"])
            for cb in ("export_all", "export_min_500", "export_min_1000",
                       "export_min_5000", "export_custom"):
                self.assertIn(cb, ecbs)
            b = FakeBot()
            q, _ctx = await press(uid, "export_min_1000", b=b)
            docs = [m for m in b.messages if m.get("doc")]
            self.assertEqual(len(docs), 1)
            self.assertIn("1000plus", docs[0]["kwargs"]["filename"])
            content = docs[0]["kwargs"]["document"].getvalue().decode("utf-8")
            self.assertEqual(content.splitlines(),
                             ["https://t.me/groupone", "https://t.me/chanone",
                              "https://t.me/groupfive"])

            # Custom minimum via text state
            q, ctx = await press(uid, "export_custom")
            upd = FakeMessageUpdate(uid, "2000")
            await bot.message_handler(upd, ctx)
            docs = [m for m in ctx.bot.messages if m.get("doc")]
            self.assertEqual(len(docs), 1)
            content = docs[0]["kwargs"]["document"].getvalue().decode("utf-8")
            self.assertEqual(content.splitlines(),
                             ["https://t.me/chanone", "https://t.me/groupfive"])

            # Toggle OFF: next join stores nothing new
            q, _ctx = await press(uid, "rejoin_filter_toggle")
            self.assertFalse(ud.data["rej"]["filter_enabled"])
            self.assertIn("Member filter: <b>OFF</b>",
                          bot.render_rejoin_settings_text(ud))
            del ud.data["rej"]["link_meta"]["https://t.me/chanone"]
            await engine.execute_round()  # joins chanone with filter OFF
            self.assertNotIn("https://t.me/chanone",
                             ud.data["rej"]["link_meta"])

            # Toggle ON again: next join stores again
            q, _ctx = await press(uid, "rejoin_filter_toggle")
            self.assertTrue(ud.data["rej"]["filter_enabled"])
            del ud.data["rej"]["link_meta"]["https://t.me/discchan"]
            await engine.execute_round()  # joins discchan with filter ON
            self.assertEqual(
                ud.data["rej"]["link_meta"]["https://t.me/discchan"]["members"],
                900)
        finally:
            bot.USER_DATA_CACHE.pop(uid, None)

    # ── 25b. Legacy trapped links (blacklist/excluded) merge back on load ──
    async def test_legacy_trapped_links_merge_on_load(self):
        uid = 42424242
        saved_store = copy.deepcopy(STORAGE.store)
        try:
            STORAGE.store = {
                "user:%d:data" % uid: {
                    "acc": {},
                    "rej": {
                        "approved": ["https://t.me/keepgroup"],
                        "blacklist": ["https://t.me/trapped1",
                                       "https://t.me/keepgroup"],
                        "excluded_links": ["https://t.me/trapped2"],
                    },
                    "proxy": {},
                },
            }
            udata = bot.UserData(uid)
            self.assertEqual(udata.data["rej"]["approved"],
                             ["https://t.me/keepgroup",
                              "https://t.me/trapped1",
                              "https://t.me/trapped2"])
            self.assertEqual(udata.data["rej"]["blacklist"], [])
            self.assertEqual(udata.data["rej"]["excluded_links"], [])
        finally:
            STORAGE.store = saved_store
            bot.USER_DATA_CACHE.pop(uid, None)

    # ── 26. Account profile management (name/bio/DP/refresh/delete) ──
    async def test_account_profile_management(self):
        uid = bot.OWNER_ID
        phone = "+911112223333"
        ud = make_ud([phone], [], uid=uid)
        bot.USER_DATA_CACHE[uid] = ud
        world = World()
        orig_get_client = bot.get_client

        async def factory(ph, ud_):
            return world.get_client(ph)

        bot.get_client = factory
        client = world.get_client(phone)

        class FakeDownload:
            async def download_as_bytearray(self):
                return bytearray(b"\xff\xd8fake-jpeg-bytes")

        class FakePhoto:
            async def get_file(self):
                return FakeDownload()

        try:
            q, ctx = await press(uid, "accm_%s" % phone)
            manage_text = q.edits[-1][0]
            self.assertIn("MANAGE ACCOUNT", manage_text)
            self.assertIn(phone, manage_text)
            self.assertIn("accname_%s" % phone,
                          all_callbacks(q.edits[-1][1]["reply_markup"]))

            # Set name
            q, ctx = await press(uid, "accname_%s" % phone, ctx=ctx)
            upd = FakeMessageUpdate(uid, "Newname Surname")
            await bot.message_handler(upd, ctx)
            self.assertIsNone(ctx.user_data["_state"])
            self.assertEqual(ud.data["acc"][phone]["name"], "Newname Surname")
            name_reqs = [r for r in client.profile_updates
                         if type(r).__name__ == "UpdateProfileRequest"]
            self.assertEqual(name_reqs[-1].first_name, "Newname")
            self.assertEqual(name_reqs[-1].last_name, "Surname")

            # Set bio
            q, ctx = await press(uid, "accbio_%s" % phone, ctx=ctx)
            upd = FakeMessageUpdate(uid, "hello bio")
            await bot.message_handler(upd, ctx)
            self.assertEqual(ud.data["acc"][phone]["bio"], "hello bio")
            bio_reqs = [r for r in client.profile_updates
                        if type(r).__name__ == "UpdateProfileRequest"]
            self.assertEqual(bio_reqs[-1].about, "hello bio")

            # Set DP via photo message
            q, ctx = await press(uid, "accphoto_%s" % phone, ctx=ctx)
            upd = FakeMessageUpdate(uid, "")
            upd.message.photo = [FakePhoto()]
            await bot.message_handler(upd, ctx)
            self.assertIsNone(ctx.user_data["_state"])
            self.assertTrue(ud.data["acc"][phone]["has_photo"])
            self.assertTrue(client.uploaded)
            self.assertTrue(any(
                type(r).__name__ == "UploadProfilePhotoRequest"
                for r in client.profile_updates))

            # Refresh profile from Telegram
            q, ctx = await press(uid, "accrefresh_%s" % phone, ctx=ctx)
            info = ud.data["acc"][phone]
            self.assertEqual(info["name"], "Test User")
            self.assertEqual(info["username"], "testuser")
            self.assertEqual(info["bio"], "fake bio")

            # Remove DP
            q, ctx = await press(uid, "accdeldp_%s" % phone, ctx=ctx)
            self.assertFalse(ud.data["acc"][phone]["has_photo"])
            self.assertTrue(any(
                type(r).__name__ == "DeletePhotosRequest"
                for r in client.profile_updates))
        finally:
            bot.get_client = orig_get_client
            bot.USER_DATA_CACHE.pop(uid, None)

    # ── 27. Robust link-file import (encodings, invisible chars, auto .txt) ──
    async def test_link_import_robust_formats(self):
        uid = bot.OWNER_ID
        parsed = bot.normalize_link(
            "https://t.me/\u200bgroupone https://t.me/c/999888777/12 "
            "https://t.me/ab1")
        self.assertIn("https://t.me/groupone", parsed)
        self.assertIn("https://t.me/c/999888777", parsed)
        self.assertIn("https://t.me/ab1", parsed)

        raw16 = "https://t.me/utfgroup\nhttps://t.me/+UtfInvite1".encode("utf-16")
        self.assertEqual(bot.normalize_link(bot.decode_link_file(raw16)),
                         ["https://t.me/utfgroup", "https://t.me/+UtfInvite1"])
        raw_bin = b"\x00\x01noise https://t.me/bingroup \xff\xfe tail"
        self.assertIn("https://t.me/bingroup",
                      bot.normalize_link(bot.decode_link_file(raw_bin)))

        ud = make_ud(["p1"], [], uid=uid)
        bot.USER_DATA_CACHE[uid] = ud

        class DocU:
            file_size = 200
            file_name = "links.txt"
            mime_type = "text/plain"

            async def get_file(self):
                class F:
                    async def download_as_bytearray(self):
                        return bytearray(
                            "https://t.me/autogroup1\n"
                            "https://t.me/autogroup2\n".encode("utf-16"))
                return F()

        try:
            # No WAIT_FILE state: a plain .txt document is auto-imported
            upd = FakeMessageUpdate(uid, "", document=DocU())
            ctx = FakeCtx(FakeBot())
            await bot.message_handler(upd, ctx)
            self.assertEqual(ud.data["rej"]["approved"],
                             ["https://t.me/autogroup1",
                              "https://t.me/autogroup2"])
            self.assertIn("Imported 2 link(s), added 2 new",
                          upd.message.replies[-1][0])
        finally:
            bot.USER_DATA_CACHE.pop(uid, None)

    # ── 28. Cancel command / no legacy scope / original file untouched ──
    async def test_scope_and_cancel_cleanup(self):
        uid = bot.OWNER_ID
        ud = make_ud([], [], uid=uid)
        bot.USER_DATA_CACHE[uid] = ud
        try:
            disconnected = []

            class Sess:
                async def disconnect(self):
                    disconnected.append(True)

            upd = FakeMessageUpdate(uid, "/cancel")
            ctx = FakeCtx()
            ctx.user_data["_state"] = bot.SET_CHUNK_SIZE
            ctx.user_data["session_x"] = Sess()
            await bot.cancel_cmd(upd, ctx)
            self.assertIsNone(ctx.user_data["_state"])
            self.assertNotIn("session_x", ctx.user_data)
            self.assertEqual(disconnected, [True])
            self.assertIn("Cancelled", upd.message.replies[-1][0])
        finally:
            bot.USER_DATA_CACHE.pop(uid, None)

        source = Path(bot.__file__).read_text(encoding="utf-8")
        forbidden = [
            "scraper", "scrap_girls", "banning", "welcome_msg",
            "ChatJoinRequestHandler", "ChatMemberHandler", "group_text_handler",
            "new_member_handler", "join_request_handler", "tagall",
            "notify_owner", "rejoin_toggle", "rej_stats", "SET_API",
            "CUSTOM_GAP", "CUSTOM_CYCLES", "GROUP_SET", "WELCOME_TXT",
            "GROUP_MANAGER", "scrap_add_task", "member_scraper",
            "appr_yes", "appr_no", "appr_skip_rest", "approval_queue",
            "auto_approve",
            "rejoin_blacklist", "render_blacklist_screen", "bl_remove_",
            "bl_clear", "bl_page_", "rejoin_scan_links", "rejoin_link_types",
            "linkcat_", "render_link_scan_screen", "format_link_type_summary",
            "link_category_counts", "_apply_link_filter", "run_link_scan",
            "menu_linkfilter", "linkfilter_", "FILTER_LINKS", "FILTER_FILE",
            "FILTER_MIN", "run_link_filter_scan", "render_link_filter_text",
            "link_filter_menu", "_filter_matched_links", "_filter_type_counts",
        ]
        for token in forbidden:
            self.assertNotIn(token, source, "legacy token found: %s" % token)
        orig = Path("/sdcard/Ads bot/ads by zexvo.py")
        if orig.exists():
            import hashlib
            digest = hashlib.sha256(orig.read_bytes()).hexdigest()
            self.assertEqual(
                digest,
                "02139d749db7f1e85e86694050e3f690c006f460186150bc35d8a789a32da027")


if __name__ == "__main__":
    unittest.main(verbosity=2)
