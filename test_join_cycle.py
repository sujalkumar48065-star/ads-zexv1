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
    InviteHashExpiredError, PeerFloodError,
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

BOT_FILE = "/sdcard/Ads bot/b4.py"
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

    async def disconnect(self):
        self.disconnected += 1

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
    def __init__(self):
        self.messages = []

    async def send_message(self, chat_id=None, text=None, **kwargs):
        self.messages.append({"chat_id": chat_id, "text": text, "kwargs": kwargs})
        return True

    async def send_document(self, *args, **kwargs):
        return True

    def log_texts(self, chat_id=None):
        return [m["text"] for m in self.messages
                if chat_id is None or m["chat_id"] == chat_id]


class FakeUD:
    def __init__(self, uid=1001, data=None):
        self.user_id = uid
        self.data = data
        self.save_count = 0
        self.saved_snapshots = []

    def save(self):
        self.save_count += 1
        self.saved_snapshots.append(copy.deepcopy(self.data))


def pt(seconds):
    return timedelta(seconds=seconds)


def make_links(n, start=1):
    return ["https://t.me/g%d" % i for i in range(start, start + n)]


def make_ud(acc_phones, links=None, chunk_size=2, gap=5, join_delay=3,
            leave_delay=3, log_mode="round_summary", notifications=True,
            retry_on_flood=True, max_retries=2, log_channel=-1001234567890,
            uid=1001, now_iso=None):
    accs = {}
    for p in acc_phones:
        accs[p] = {"ss": "session-%s" % p, "active": True,
                   "name": "User %s" % p, "added": "2026-01-01T00:00:00"}
    rej = {
        "approved": list(links or []),
        "denied": [], "blacklist": [],
        "gap": 30, "cycles": 0, "safe_mode": False,
        "running": False, "paused": False,
        "joined_count": 0, "left_count": 0, "failed_count": 0,
        "flood_wait_count": 0,
        "include_discussions": True, "disc_gap": 2,
        "auto_rejoin_on_kick": True, "use_all_acc": False,
        "priority": False, "member_counts": {}, "auto_approve": False,
        "last_error": "", "last_heartbeat": "", "session_started": "",
        "last_stop_at": "", "last_cycle_at": "",
        "chunk_size": chunk_size,
        "round_gap_minutes": gap,
        "join_delay": join_delay,
        "leave_delay": leave_delay,
        "log_channel_id": log_channel,
        "log_mode": log_mode,
        "notifications": notifications,
        "retry_on_flood": retry_on_flood,
        "max_retries": max_retries,
        "cycle_state": bot.default_join_cycle_state(),
    }
    if now_iso:
        rej["cycle_state"]["last_round_time"] = now_iso
    data = {
        "acc": accs, "rej": rej,
        "scraper": {"target": "", "delivery": "", "gap": 3, "running": False,
                    "scraped": 0, "user_gap": 60, "daily_limit": 0,
                    "scraped_today": 0, "last_scrape_date": "", "mode": "send",
                    "add_gap": 20, "add_running": False, "pending": [],
                    "add_added": 0, "add_failed": 0, "member_mode": "all",
                    "girl_keywords": "", "added_uids": [], "source_used": "",
                    "found_total": 0, "last_error": "", "per_acc": {},
                    "add_skipped": 0, "mutual_boost": True},
        "scrap_girls": {"sources": [], "qty": 50, "delay": 3, "running": False,
                        "scraped": 0, "filename": "", "name_filter": True},
        "banning": {"groq_api": "", "target": "", "target_type": "",
                    "running": False, "reports": [], "msg_limit": 5000},
        "gm": {"group_id": 0, "group_title": "", "notify": True,
               "join_reply": True, "join_reply_text": "hi",
               "welcome_enabled": False, "welcome_text": "",
               "rules_enabled": False, "rules_text": "", "filters": [],
               "antiflood": {}, "antiflood_msgs": 5, "antiflood_interval": 3,
               "antiflood_action": "mute", "warn_max": 3,
               "media_filter": False, "link_filter": False, "bio_filter": False,
               "link_delete_msg": ""},
        "proxy": {"enabled": False, "host": "", "port": 0,
                  "username": "", "password": "", "type": "socks5"},
        "welcome_msg": {"enabled": False, "text": "Welcome!"},
        "stats": {"total_joined": 0, "total_left": 0,
                  "uptime_start": None, "created_at": "2026-01-01T00:00:00"},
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
        # Don't advance the mock clock for in-round join/leave delays by
        # default; tests that exercise round gaps advance it explicitly.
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


def all_join_ok(result):
    return all(outcomes(r.get("join") or []) == ["ok"] * len(r.get("join") or [])
               for r in result["accounts"] if not r.get("account_error"))


class JoinCycleEngineTests(unittest.IsolatedAsyncioTestCase):

    # ── 1. 4 accounts, chunk 2, two full rounds + exact log format ──
    async def test_four_accounts_chunk2_two_rounds_and_log_format(self):
        phones = ["111", "222", "333", "444"]
        links = make_links(10)
        ud = make_ud(phones, links, chunk_size=2, gap=5)
        world = World()
        engine, fake_bot, sleeper, clock = make_engine(ud, world)

        r1 = await engine.execute_round()
        self.assertEqual(r1["round_no"], 1)
        self.assertEqual(len(r1["accounts"]), 4)
        self.assertEqual([r["label"] for r in r1["accounts"]], ["A1", "A2", "A3", "A4"])
        expected1 = {
            "A1": links[0:2], "A2": links[2:4],
            "A3": links[4:6], "A4": links[6:8],
        }
        st = ud.data["rej"]["cycle_state"]
        self.assertEqual(st["round_no"], 1)
        self.assertEqual(st["next_group_index"], 8)
        self.assertEqual(st["chunk_size"], 2)
        self.assertEqual(st["round_gap_minutes"], 5)
        self.assertEqual(st["accounts"], ["A1", "A2", "A3", "A4"])
        self.assertEqual(st["current_chunk"], expected1)
        self.assertEqual(st["last_round_time"], "2026-12-18T10:00:00Z")
        self.assertEqual(st["account_map"],
                         {"A1": "111", "A2": "222", "A3": "333", "A4": "444"})
        for r in r1["accounts"]:
            self.assertEqual(r["leave"], [])
            self.assertEqual(len(r["join"]), 2)
            self.assertEqual(outcomes(r["join"]), ["ok", "ok"])
            self.assertEqual([o["glabel"] for o in r["join"]],
                             ["G%d" % (links.index(o["link"]) + 1) for o in r["join"]])
        self.assertEqual(r1["counts"], {"join_ok": 8, "leave_ok": 0, "warn": 0,
                                        "fail": 0, "skip": 0})
        self.assertEqual(world.max_active["join"], 4, "all 4 accounts should join in parallel")
        self.assertEqual(ud.save_count, 1)

        self.assertEqual(len(fake_bot.messages), 1)
        self.assertEqual(fake_bot.messages[0]["chat_id"], -1001234567890)
        expected_log1 = "\n".join([
            "🔄 R#1 | gap 5m",
            "A1 ➕G1,2 ✅",
            "A2 ➕G3,4 ✅",
            "A3 ➕G5,6 ✅",
            "A4 ➕G7,8 ✅",
            "📊 8✅ 0➖ 0⚠️ 0❌ | next 5m",
        ])
        self.assertEqual(fake_bot.messages[0]["text"], expected_log1)

        # Round 2 — leave old chunks first, join next chunks, wrap pointer
        clock.advance(300)
        r2 = await engine.execute_round()
        self.assertEqual(r2["round_no"], 2)
        self.assertEqual(st["next_group_index"], 6)  # 8 + 8 = 16 % 10 = 6
        expected2 = {
            "A1": links[8:10], "A2": links[0:2],
            "A3": links[2:4], "A4": links[4:6],
        }
        self.assertEqual(st["current_chunk"], expected2)
        for r in r2["accounts"]:
            lbl = r["label"]
            self.assertEqual([o["link"] for o in r["leave"]], expected1[lbl])
            self.assertEqual(outcomes(r["leave"]), ["ok", "ok"])
            self.assertEqual([o["link"] for o in r["join"]], expected2[lbl])
            self.assertEqual(outcomes(r["join"]), ["ok", "ok"])
        self.assertEqual(r2["counts"], {"join_ok": 8, "leave_ok": 8, "warn": 0,
                                        "fail": 0, "skip": 0})
        self.assertEqual(ud.data["rej"]["joined_count"], 16)
        self.assertEqual(ud.data["rej"]["left_count"], 8)
        self.assertEqual(len(fake_bot.messages), 2)
        expected_log2 = "\n".join([
            "🔄 R#2 | gap 5m",
            "A1 ➖G1,2 ➕G9,10 ✅",
            "A2 ➖G3,4 ➕G1,2 ✅",
            "A3 ➖G5,6 ➕G3,4 ✅",
            "A4 ➖G7,8 ➕G5,6 ✅",
            "📊 8✅ 8➖ 0⚠️ 0❌ | next 5m",
        ])
        self.assertEqual(fake_bot.messages[1]["text"], expected_log2)

    # ── 2. Auto-divide for 2/3/4/5 accounts ──
    async def test_auto_divide_2_3_4_5_accounts(self):
        for n in (2, 3, 4, 5):
            with self.subTest(accounts=n):
                phones = ["p%d" % i for i in range(1, n + 1)]
                links = make_links(20)
                ud = make_ud(phones, links, chunk_size=2, log_mode="errors_only")
                world = World()
                engine, _, _, _ = make_engine(ud, world)
                res = await engine.execute_round()
                st = ud.data["rej"]["cycle_state"]
                self.assertEqual(st["next_group_index"], n * 2)
                self.assertEqual(st["accounts"], ["A%d" % i for i in range(1, n + 1)])
                consumed = []
                for i, phone in enumerate(phones, 1):
                    lbl = "A%d" % i
                    chunk = links[(i - 1) * 2:(i - 1) * 2 + 2]
                    self.assertEqual(st["current_chunk"][lbl], chunk)
                    consumed.extend(chunk)
                    r = res["accounts"][i - 1]
                    self.assertEqual(r["label"], lbl)
                    self.assertEqual(r["phone"], phone)
                    self.assertEqual(len(r["join"]), 2)
                    self.assertEqual(outcomes(r["join"]), ["ok", "ok"])
                    self.assertEqual([o["link"] for o in r["join"]], chunk)
                self.assertEqual(len(consumed), n * 2)
                self.assertEqual(len(set(consumed)), n * 2, "groups must not overlap")
                self.assertEqual(res["counts"]["join_ok"], n * 2)
                self.assertEqual(world.max_active["join"], n)
                self.assertEqual(st["account_map"],
                                 {"A%d" % i: phones[i - 1] for i in range(1, n + 1)})

    # ── 3. 3 accounts exact division, chunk > group count wrap ──
    async def test_three_accounts_exact_and_chunk_larger_than_group_count(self):
        # 3 accounts × chunk 2 on exactly 6 groups → pointer wraps to 0
        links6 = make_links(6)
        ud = make_ud(["a", "b", "c"], links6, chunk_size=2, log_mode="errors_only")
        world = World()
        engine, _, _, _ = make_engine(ud, world)
        res = await engine.execute_round()
        st = ud.data["rej"]["cycle_state"]
        self.assertEqual(st["next_group_index"], 0)
        self.assertEqual(st["current_chunk"], {
            "A1": links6[0:2], "A2": links6[2:4], "A3": links6[4:6]})
        self.assertEqual(res["counts"]["join_ok"], 6)

        # Circular chunk larger than group count
        links3 = make_links(3)
        chunks, cursor = bot.assign_circular_chunks(links3, ["A1", "A2"], 0, 5)
        self.assertEqual(chunks["A1"], [links3[i] for i in (0, 1, 2, 0, 1)])
        self.assertEqual(chunks["A2"], [links3[i] for i in (2, 0, 1, 2, 0)])
        self.assertEqual(cursor, 1)

        ud2 = make_ud(["x", "y"], links3, chunk_size=5, log_mode="errors_only")
        world2 = World()
        engine2, _, _, _ = make_engine(ud2, world2)
        res2 = await engine2.execute_round()
        st2 = ud2.data["rej"]["cycle_state"]
        self.assertEqual(st2["next_group_index"], 1)
        self.assertEqual(st2["current_chunk"], chunks)
        self.assertEqual(len(res2["accounts"]), 2)
        for r in res2["accounts"]:
            self.assertEqual(len(r["join"]), 5)
            # first 3 are fresh joins, remaining duplicates are skipped as already
            self.assertEqual(outcomes(r["join"]), ["ok", "ok", "ok", "skip", "skip"])
            self.assertEqual(reasons(r["join"])[3:], ["already", "already"])
        self.assertEqual(res2["counts"]["join_ok"], 6)
        self.assertEqual(res2["counts"]["skip"], 4)
        self.assertEqual(res2["counts"]["fail"], 0)
        # mixed status line includes ⏭ and no false ❌
        line = bot.format_account_line(res2["accounts"][0])
        self.assertIn("⏭", line)
        self.assertNotIn("❌", line)

    # ── 4. Flood isolation + retries + exhaustion ──
    async def test_flood_isolation_retry_and_exhaustion(self):
        links = make_links(6)
        ud = make_ud(["p1", "p2", "p3"], links, chunk_size=2,
                     max_retries=2, retry_on_flood=True, gap=5)
        flood_state = {"n": 2}

        def behavior(client, action, link):
            if client.phone == "p1" and action == "join" and link == links[0] and flood_state["n"] > 0:
                flood_state["n"] -= 1
                return FloodWaitError(None, capture=30)
            return None

        world = World(behavior=behavior)
        engine, fake_bot, sleeper, clock = make_engine(ud, world)
        res = await engine.execute_round()
        r1 = res["accounts"][0]
        self.assertEqual(r1["label"], "A1")
        self.assertEqual(outcomes(r1["join"]), ["warn", "ok"])
        self.assertEqual(r1["join"][0]["seconds"], 30)
        # other accounts completely unaffected
        self.assertEqual(outcomes(res["accounts"][1]["join"]), ["ok", "ok"])
        self.assertEqual(outcomes(res["accounts"][2]["join"]), ["ok", "ok"])
        self.assertEqual(res["counts"], {"join_ok": 6, "leave_ok": 0, "warn": 1,
                                        "fail": 0, "skip": 0})
        self.assertEqual(ud.data["rej"]["flood_wait_count"], 1)
        self.assertEqual(ud.data["rej"]["joined_count"], 6)

        # map asyncio tasks to phones: 30s sleeps must belong only to A1's task
        task_p1 = world.task_phone and [t for t, p in world.task_phone.items() if p == "p1"]
        task_p2 = [t for t, p in world.task_phone.items() if p == "p2"]
        task_p3 = [t for t, p in world.task_phone.items() if p == "p3"]
        self.assertEqual(len(task_p1), 1)
        self.assertEqual(len(task_p2), 1)
        self.assertEqual(len(task_p3), 1)
        p1_sleeps = [s for t, s in sleeper.calls if t is task_p1[0]]
        p2_sleeps = [s for t, s in sleeper.calls if t is task_p2[0]]
        p3_sleeps = [s for t, s in sleeper.calls if t is task_p3[0]]
        self.assertEqual(sorted(p1_sleeps), [3, 30, 30])
        self.assertEqual(sorted(p2_sleeps), [3])
        self.assertEqual(sorted(p3_sleeps), [3])

        # Alerts + summary
        texts = fake_bot.log_texts(-1001234567890)
        self.assertEqual(len(texts), 3)
        self.assertEqual(texts[0], "⚠️ A1 → G1 : FloodWait 30s (retry scheduled)")
        self.assertEqual(texts[1], "⚠️ A1 → G1 : FloodWait 30s (retry scheduled)")
        self.assertIn("A1 ➕G1 ⚠️30s, G2 ✅", texts[2])
        self.assertIn("📊 6✅ 0➖ 1⚠️ 0❌ | next 5m", texts[2])

        # Exhausted retries → fail with flood reason, no crash, others still join
        links2 = make_links(4)
        ud2 = make_ud(["q1", "q2"], links2, chunk_size=2,
                      max_retries=1, retry_on_flood=True, gap=5)
        def always_flood(client, action, link):
            if client.phone == "q1" and action == "join" and link == links2[0]:
                return FloodWaitError(None, capture=12)
            return None
        world2 = World(behavior=always_flood)
        engine2, fake_bot2, sleeper2, clock2 = make_engine(ud2, world2)
        res2 = await engine2.execute_round()
        a1 = res2["accounts"][0]
        self.assertEqual(outcomes(a1["join"]), ["fail", "ok"])
        self.assertEqual(a1["join"][0]["reason"], "flood")
        self.assertEqual(res2["counts"]["warn"], 0)
        self.assertEqual(res2["counts"]["fail"], 1)
        self.assertEqual(res2["counts"]["join_ok"], 3)
        texts2 = fake_bot2.log_texts(-1001234567890)
        self.assertTrue(any("❌ A1 → G1 : FloodWait 12s (retries exhausted)" in t for t in texts2))
        p_q1 = [t for t, p in world2.task_phone.items() if p == "q1"][0]
        self.assertEqual([s for t, s in sleeper2.calls if t is p_q1].count(12), 1)
        # state still saved and round completed despite account failure
        self.assertEqual(ud2.data["rej"]["cycle_state"]["round_no"], 1)
        self.assertEqual(ud2.data["rej"]["cycle_state"]["next_group_index"], 0)

    # ── 5. Group errors: banned, invalid, private, already, generic fail ──
    async def test_group_ban_invalid_private_already_and_all_fail(self):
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
        engine, fake_bot, _, _ = make_engine(ud, world)
        res = await engine.execute_round()
        by_label = {r["label"]: r for r in res["accounts"]}
        expect = {
            "A1": ("fail", "banned"),
            "A2": ("fail", "invalid"),
            "A3": ("fail", "private"),
            "A4": ("fail", "flood"),
            "A5": ("fail", "fail"),
            "A6": ("skip", "already"),
        }
        for lbl, (oc, reason) in expect.items():
            j = by_label[lbl]["join"][0]
            self.assertEqual(j["outcome"], oc, lbl)
            self.assertEqual(j["reason"], reason, lbl)
        self.assertEqual(res["counts"]["fail"], 5)
        self.assertEqual(res["counts"]["skip"], 1)
        self.assertEqual(res["counts"]["join_ok"], 0)
        self.assertEqual(by_label["A6"]["join"][0]["outcome"], "skip")
        # all accounts stay active when group joins fail
        self.assertTrue(all(v["active"] for v in ud.data["acc"].values()))
        logs = fake_bot.log_texts(-1001234567890)
        self.assertTrue(any("A1 → G1 : Chat banned / invalid link" in t for t in logs))
        self.assertTrue(any("A2 → G2 : Invalid link" in t for t in logs))
        self.assertTrue(any("A3 → G3 : Private group / no access" in t for t in logs))
        self.assertTrue(any("A4 → G4 : FloodWait" in t for t in logs))
        self.assertTrue(any("A5 → G5 : Operation failed" in t for t in logs))
        # no failure alert for already-member account
        self.assertFalse(any("A6" in t and "❌" in t for t in logs))
        # errors_only mode sends no summary
        self.assertFalse(any("R#1" in t for t in logs))
        # round completed and state saved
        st = ud.data["rej"]["cycle_state"]
        self.assertEqual(st["round_no"], 1)
        self.assertEqual(st["next_group_index"], 6 % 6)

        # Every join fails but accounts remain active → next round still runs
        links2 = make_links(2)
        ud2 = make_ud(["u1", "u2"], links2, chunk_size=1, log_mode="errors_only")
        def fail_all(client, action, link):
            if action == "join":
                return RuntimeError("join failed")
            return None
        world2 = World(behavior=fail_all)
        engine2, _, _, _ = make_engine(ud2, world2)
        r1 = await engine2.execute_round()
        r2 = await engine2.execute_round()
        self.assertEqual(r1["counts"]["fail"], 2)
        self.assertEqual(r2["counts"]["fail"], 2)
        self.assertEqual(ud2.data["rej"]["cycle_state"]["round_no"], 2)
        self.assertEqual(ud2.data["rej"]["cycle_state"]["next_group_index"], 0)

    # ── 6. Account banned / invalid session + stable labels + all accounts fail ──
    async def test_account_banned_invalid_session_and_all_accounts_fail(self):
        links = make_links(6)
        ud = make_ud(["p1", "p2"], links, chunk_size=2, gap=5)
        # No session = auth/session failure (needs re-login)
        ud.data["acc"]["p1"]["ss"] = ""
        world = World(connect_none={"p1"})
        engine, fake_bot, _, _ = make_engine(ud, world)
        res = await engine.execute_round()
        st = ud.data["rej"]["cycle_state"]
        self.assertEqual(res["counts"]["fail"], 1)
        self.assertEqual(res["counts"]["join_ok"], 2)
        a1 = res["accounts"][0]
        self.assertEqual(a1["label"], "A1")
        self.assertEqual(a1["account_error"], "banned")
        self.assertFalse(ud.data["acc"]["p1"]["active"])
        self.assertTrue(ud.data["acc"]["p2"]["active"])
        self.assertEqual(st["accounts"], ["A2"])
        self.assertEqual(st["current_chunk"], {"A2": links[2:4]})
        self.assertEqual(st["next_group_index"], 4)
        self.assertEqual(st["account_map"], {"A2": "p2"})
        self.assertNotIn("A1", st["current_chunk"])
        # no stale cleanup crash for failed account
        # alerts and re-login DM
        self.assertTrue(any("A1 → account : banned / invalid (re-login required)" in t
                            for t in fake_bot.log_texts(-1001234567890)))
        relog = [m for m in fake_bot.messages if m["chat_id"] == ud.user_id]
        self.assertEqual(len(relog), 1)
        self.assertIn("Re-login Required", relog[0]["text"])
        kb = relog[0]["kwargs"]["reply_markup"].inline_keyboard
        self.assertEqual(kb[0][0].callback_data, "relogin_acc_p1")
        if ud.data["rej"]["log_mode"] == "round_summary":
            summary = [t for t in fake_bot.log_texts(-1001234567890) if "R#1" in t]
            self.assertEqual(len(summary), 1)
            self.assertIn("A1 ❌(banned)", summary[0])

        # Next round: surviving account keeps label A2 (stable), leaves old chunk
        clock = world.clock
        clock.advance(300)
        res2 = await engine.execute_round()
        st = ud.data["rej"]["cycle_state"]
        self.assertEqual(res2["round_no"], 2)
        self.assertEqual(res2["accounts"][0]["label"], "A2")
        self.assertEqual(res2["accounts"][0]["phone"], "p2")
        self.assertEqual([o["link"] for o in res2["accounts"][0]["leave"]], links[2:4])
        self.assertEqual([o["link"] for o in res2["accounts"][0]["join"]], links[4:6])
        self.assertEqual(st["next_group_index"], 0)  # 4 + 2 = 6
        self.assertEqual(st["account_map"], {"A2": "p2"})

        # All accounts fail to connect → round completes, no active accounts next
        ud2 = make_ud(["z1", "z2"], make_links(4), chunk_size=2, gap=1,
                      log_mode="errors_only")
        ud2.data["acc"]["z1"]["ss"] = ""
        ud2.data["acc"]["z2"]["ss"] = ""
        world2 = World(connect_none={"z1", "z2"})
        engine2, fake_bot2, sleeper2, clock2 = make_engine(ud2, world2)
        engine2.rej["running"] = True
        await asyncio.wait_for(engine2.run_forever(), timeout=5)
        st2 = ud2.data["rej"]["cycle_state"]
        self.assertEqual(st2["round_no"], 1)
        self.assertEqual(st2["accounts"], [])
        self.assertEqual(st2["current_chunk"], {})
        self.assertEqual(st2["account_map"], {})
        self.assertEqual(ud2.data["rej"]["last_error"], "No active accounts")
        self.assertFalse(ud2.data["rej"]["running"])
        self.assertEqual(len([m for m in fake_bot2.messages
                              if "Re-login Required" in m["text"]]), 2)

        # Temporary connection failure: account stays active, old chunk state
        # retained, no re-login DM, next round retries normally.
        bot.CLIENT_ERRORS.pop("t1", None)
        ud_t = make_ud(["t1"], links, chunk_size=2, gap=5,
                       log_mode="errors_only", log_channel=-100123)
        world_t = World(connect_none={"t1"})
        engine_t, fbot_t, _, clock_t = make_engine(ud_t, world_t)
        rt1 = await engine_t.execute_round()
        self.assertEqual(rt1["accounts"][0]["account_error"], "connect")
        self.assertTrue(ud_t.data["acc"]["t1"]["active"])
        self.assertFalse(any("Re-login Required" in m["text"]
                             for m in fbot_t.messages))
        self.assertTrue(any("connection failed" in t
                            for t in fbot_t.log_texts(-100123)))
        stt = ud_t.data["rej"]["cycle_state"]
        self.assertEqual(stt["accounts"], ["A1"])
        self.assertEqual(stt["account_map"], {"A1": "t1"})
        self.assertEqual(stt["current_chunk"], {"A1": []})
        self.assertEqual(stt["next_group_index"], 2)
        world_t.connect_none.clear()
        clock_t.advance(300)
        rt2 = await engine_t.execute_round()
        self.assertEqual(outcomes(rt2["accounts"][0]["leave"]), [])
        self.assertEqual([o["link"] for o in rt2["accounts"][0]["join"]],
                         links[2:4])
        self.assertTrue(ud_t.data["acc"]["t1"]["active"])

    # ── 7. Leave skip when not member (public + private links) ──
    async def test_leave_not_member_skip_and_private_links(self):
        links = make_links(6)
        phones = ["p1", "p2"]
        ud = make_ud(phones, links, chunk_size=2, gap=5)
        world = World()
        engine, fake_bot, _, clock = make_engine(ud, world)
        await engine.execute_round()
        # p1 externally left links[0], so leave for links[0] should skip
        world.clients["p1"].joined.remove(links[0])
        clock.advance(300)
        res2 = await engine.execute_round()
        r1 = res2["accounts"][0]
        self.assertEqual(outcomes(r1["leave"]), ["skip", "ok"])
        self.assertEqual(reasons(r1["leave"]), ["not_member", None])
        self.assertEqual(outcomes(r1["join"]), ["ok", "ok"])
        self.assertEqual(res2["counts"]["leave_ok"], 3)
        self.assertEqual(res2["counts"]["join_ok"], 4)
        self.assertEqual(res2["counts"]["fail"], 0)
        line = bot.format_account_line(r1)
        self.assertIn("⏭", line)
        # private invite links work for join/leave and not-member skip
        priv = ["https://t.me/+privhash1"]
        udp = make_ud(["p1"], priv, chunk_size=1, gap=5, log_mode="errors_only")
        worldp = World()
        # engine derives hash as last segment without +
        worldp.hash_map["privhash1"] = priv[0]
        engp, fbp, _, clockp = make_engine(udp, worldp)
        rp1 = await engp.execute_round()
        self.assertEqual(outcomes(rp1["accounts"][0]["join"]), ["ok"])
        self.assertEqual(rp1["accounts"][0]["join"][0]["glabel"], "G1")
        # remove membership → CheckChatInviteRequest not joined → leave skip
        worldp.clients["p1"].joined.clear()
        clockp.advance(300)
        rp2 = await engp.execute_round()
        self.assertEqual(outcomes(rp2["accounts"][0]["leave"]), ["skip"])
        self.assertEqual(reasons(rp2["accounts"][0]["leave"]), ["not_member"])
        self.assertEqual(outcomes(rp2["accounts"][0]["join"]), ["ok"])

    # ── 8. Restart resume + leftover gap ──
    async def test_restart_resume_and_leftover_gap(self):
        phones = ["p1", "p2", "p3", "p4"]
        links = make_links(10)
        t0 = datetime(2026, 12, 18, 10, 0, 0, tzinfo=timezone.utc)
        clock = Clock(t0)
        ud1 = make_ud(phones, links, chunk_size=2, gap=5)
        world1 = World()
        engine1, bot1, _, _ = make_engine(ud1, world1, clock=clock)
        r1 = await engine1.execute_round()
        snapshot = json.loads(json.dumps(ud1.data))
        self.assertEqual(r1["round_no"], 1)
        self.assertEqual(snapshot["rej"]["cycle_state"]["next_group_index"], 8)
        self.assertEqual(snapshot["rej"]["cycle_state"]["last_round_time"],
                         "2026-12-18T10:00:00Z")
        for key in ("round_no", "next_group_index", "current_chunk",
                    "last_round_time", "accounts", "chunk_size",
                    "round_gap_minutes", "account_map"):
            self.assertIn(key, snapshot["rej"]["cycle_state"])

        # Restart with persisted state 2 minutes later (3 min gap left)
        ud2 = FakeUD(ud1.user_id, snapshot)
        world2 = World()
        clock2 = Clock(t0 + timedelta(minutes=2))
        gap_sleeper = FakeSleeper(
            on_sleep=lambda sec, task: clock2.advance(sec) if sec <= 1.0 else None)
        engine2, bot2, _, _ = make_engine(ud2, world2,
                                          sleeper=gap_sleeper, clock=clock2)
        remaining = bot.remaining_gap_seconds(
            snapshot["rej"]["cycle_state"]["last_round_time"], 5, clock2.now)
        self.assertAlmostEqual(remaining, 180.0)

        # run_forever waits leftover 180s (1s steps) then runs round 2 and stops
        engine2.rej["running"] = True
        engine2.rej["paused"] = False
        sleeps_before_round = {}
        orig_execute = engine2.execute_round

        async def exec_then_stop():
            sleeps_before_round["count"] = len(engine2.sleeper.calls)
            sleeps_before_round["seconds"] = sum(s for _, s in engine2.sleeper.calls)
            sleeps_before_round["clock"] = clock2.now
            result = await orig_execute()
            engine2.rej["running"] = False
            return result

        engine2.execute_round = exec_then_stop
        await asyncio.wait_for(engine2.run_forever(), timeout=5)
        self.assertEqual(sleeps_before_round["count"], 180)
        self.assertAlmostEqual(sleeps_before_round["seconds"], 180.0)
        self.assertEqual(sleeps_before_round["clock"], t0 + timedelta(minutes=5))
        st2 = ud2.data["rej"]["cycle_state"]
        self.assertEqual(st2["round_no"], 2)
        self.assertEqual(st2["next_group_index"], 6)
        self.assertEqual(st2["current_chunk"], {
            "A1": links[8:10], "A2": links[0:2],
            "A3": links[2:4], "A4": links[4:6]})
        self.assertEqual(st2["last_round_time"], "2026-12-18T10:05:00Z")
        # Round 2 logs the resumed round
        log_texts = bot2.log_texts(-1001234567890)
        self.assertTrue(any(t.startswith("🔄 R#2 | gap 5m") for t in log_texts))
        # Fresh engine on same state sees restored gap correctly
        self.assertAlmostEqual(
            bot.remaining_gap_seconds(st2["last_round_time"], 5,
                                      t0 + timedelta(minutes=7)), 180.0)

    # ── 9. 600 groups wrap ──
    async def test_600_groups_wrap(self):
        phones = ["p1", "p2", "p3", "p4"]
        links = make_links(600)
        ud = make_ud(phones, links, chunk_size=2, gap=5,
                     log_mode="errors_only")
        world = World()
        engine, _, sleeper, _ = make_engine(ud, world)
        st = ud.data["rej"]["cycle_state"]
        for r in range(1, 76):
            res = await engine.execute_round()
            self.assertEqual(res["round_no"], r)
            self.assertEqual(st["next_group_index"], (r * 8) % 600)
        # after round 75: exactly 600 groups consumed → pointer wrapped to G1
        self.assertEqual(st["round_no"], 75)
        self.assertEqual(st["next_group_index"], 0)
        self.assertEqual(st["current_chunk"], {
            "A1": links[592:594], "A2": links[594:596],
            "A3": links[596:598], "A4": links[598:600]})
        self.assertEqual([o["glabel"] for o in res["accounts"][0]["join"]],
                         ["G593", "G594"])
        self.assertEqual([o["glabel"] for o in res["accounts"][3]["join"]],
                         ["G599", "G600"])

        res76 = await engine.execute_round()
        self.assertEqual(res76["round_no"], 76)
        self.assertEqual(st["next_group_index"], 8)
        self.assertEqual(st["current_chunk"], {
            "A1": links[0:2], "A2": links[2:4],
            "A3": links[4:6], "A4": links[6:8]})
        self.assertEqual([o["glabel"] for o in res76["accounts"][0]["join"]],
                         ["G1", "G2"])
        self.assertEqual(outcomes(res76["accounts"][0]["leave"]), ["ok", "ok"])
        self.assertEqual(outcomes(res76["accounts"][0]["join"]), ["ok", "ok"])
        self.assertEqual(res76["counts"]["join_ok"], 8)
        self.assertEqual(res76["counts"]["leave_ok"], 8)
        self.assertEqual(ud.data["rej"]["joined_count"], 76 * 8)
        self.assertEqual(ud.data["rej"]["left_count"], 75 * 8)

    # ── 10. Pointer wrap at G1 with odd group count ──
    async def test_pointer_wrap_at_g1(self):
        links = make_links(5)
        ud = make_ud(["p1", "p2"], links, chunk_size=2, log_mode="errors_only")
        world = World()
        engine, _, _, clock = make_engine(ud, world)
        await engine.execute_round()
        st = ud.data["rej"]["cycle_state"]
        self.assertEqual(st["next_group_index"], 4)
        self.assertEqual(st["current_chunk"], {"A1": links[0:2], "A2": links[2:4]})
        clock.advance(300)
        res2 = await engine.execute_round()
        self.assertEqual(st["next_group_index"], 3)  # (4 + 4) % 5
        self.assertEqual(st["current_chunk"],
                         {"A1": [links[4], links[0]], "A2": [links[1], links[2]]})
        self.assertEqual([o["glabel"] for o in res2["accounts"][0]["join"]],
                         ["G5", "G1"])
        self.assertEqual(outcomes(res2["accounts"][0]["join"]), ["ok", "ok"])
        self.assertEqual(outcomes(res2["accounts"][0]["leave"]), ["ok", "ok"])

    # ── 11. Account count changes + chunk size changes + stale cleanup ──
    async def test_account_changes_and_chunk_size_change(self):
        links = make_links(12)
        phones = ["p1", "p2", "p3", "p4"]
        ud = make_ud(phones, links, chunk_size=2, gap=5, log_mode="round_summary")
        world = World()
        engine, fake_bot, _, clock = make_engine(ud, world)
        await engine.execute_round()
        st = ud.data["rej"]["cycle_state"]
        self.assertEqual(st["next_group_index"], 8)
        old_chunks = copy.deepcopy(st["current_chunk"])

        # Remove p2 entirely; deactivate p4 (keeps session for stale cleanup)
        del ud.data["acc"]["p2"]
        ud.data["acc"]["p4"]["active"] = False
        clock.advance(300)
        res2 = await engine.execute_round()
        self.assertEqual(res2["round_no"], 2)
        # p1→A1, p3→A3 active; A4 stale cleanup leaves old p4 chunk; A2 gone
        self.assertEqual(st["accounts"], ["A1", "A3"])
        self.assertEqual(st["current_chunk"], {
            "A1": links[8:10], "A3": links[10:12]})
        self.assertEqual(st["next_group_index"], 0)  # 8 + 2 accounts*2 = 12 % 12
        self.assertEqual(st["account_map"], {"A1": "p1", "A3": "p3"})
        stale = [r for r in res2["accounts"] if r.get("stale")]
        self.assertEqual(len(stale), 1)
        self.assertEqual(stale[0]["label"], "A4")
        self.assertEqual([o["link"] for o in stale[0]["leave"]], old_chunks["A4"])
        self.assertEqual(outcomes(stale[0]["leave"]), ["ok", "ok"])
        self.assertEqual(res2["counts"]["join_ok"], 4)
        # A1 left 2, A3 left 2, A4 stale left 2
        self.assertEqual(res2["counts"]["leave_ok"], 6)
        joined_p1 = {o["link"] for o in res2["accounts"][0]["join"]}
        self.assertEqual(joined_p1, set(links[8:10]))
        # p5 added, chunk size changed to 3, gap changed to 7
        ud.data["acc"]["p5"] = {"ss": "session-p5", "active": True,
                                "name": "New", "added": "2026-12-18"}
        ud.data["rej"]["chunk_size"] = 3
        ud.data["rej"]["round_gap_minutes"] = 7
        clock.advance(420)
        res3 = await engine.execute_round()
        self.assertEqual(res3["round_no"], 3)
        self.assertEqual(st["chunk_size"], 3)
        self.assertEqual(st["round_gap_minutes"], 7)
        # active order: p1 (A1), p3 (A3), p5 (reuses freed label A2)
        self.assertEqual(st["accounts"], ["A1", "A3", "A2"])
        self.assertEqual(st["account_map"],
                         {"A1": "p1", "A3": "p3", "A2": "p5"})
        self.assertEqual(st["next_group_index"], 9)  # 0 + 3*3
        self.assertEqual(st["current_chunk"], {
            "A1": links[0:3], "A3": links[3:6], "A2": links[6:9]})
        self.assertEqual(res3["counts"]["join_ok"], 9)
        # A1 left round-2 chunk (2 groups), A3 left round-2 chunk (2 groups)
        self.assertEqual(res3["counts"]["leave_ok"], 4)
        # new account A2 has no old chunk
        r_by_lbl = {r["label"]: r for r in res3["accounts"]}
        self.assertEqual(r_by_lbl["A2"]["leave"], [])
        self.assertEqual([o["link"] for o in r_by_lbl["A1"]["leave"]], links[8:10])
        self.assertEqual([o["link"] for o in r_by_lbl["A3"]["leave"]], links[10:12])
        # log footer uses updated gap
        last_log = [m["text"] for m in fake_bot.messages
                    if m["chat_id"] == -1001234567890][-1]
        self.assertEqual(last_log.splitlines()[-1],
                         "📊 9✅ 4➖ 0⚠️ 0❌ | next 7m")

    # ── 12. Stop finishes current round; pause at round boundary preserves state ──
    async def test_stop_finishes_round_and_pause_preserves_state(self):
        links = make_links(8)
        phones = ["p1", "p2", "p3", "p4"]
        ud = make_ud(phones, links, chunk_size=2, gap=5)
        stop_holder = {}

        def behavior(client, action, link):
            if action == "join" and client.phone == "p1" and link == links[0]:
                # user presses STOP mid-round
                ud.data["rej"]["running"] = False
            return None

        world = World(behavior=behavior)
        engine, fake_bot, sleeper, clock = make_engine(ud, world)
        ud.data["rej"]["running"] = True
        await asyncio.wait_for(engine.run_forever(), timeout=5)
        st = ud.data["rej"]["cycle_state"]
        # round finished fully before stopping
        self.assertEqual(st["round_no"], 1)
        self.assertEqual(st["next_group_index"], 8 % 8)
        self.assertEqual(len(st["current_chunk"]), 4)
        self.assertEqual(ud.data["rej"]["joined_count"], 8)
        self.assertEqual(ud.data["rej"]["left_count"], 0)
        # no gap wait happened after stop — only join delays (one 3s per account)
        self.assertEqual(sorted(s for _, s in sleeper.calls), [3, 3, 3, 3])
        self.assertEqual(len(fake_bot.messages), 1)
        self.assertIn("📊 8✅ 0➖ 0⚠️ 0❌ | next 5m", fake_bot.messages[0]["text"])

        # Pause requested during a round: round completes, then waits paused
        links2 = make_links(8)
        ud2 = make_ud(phones, links2, chunk_size=2, gap=5, log_mode="errors_only")
        world2 = World()

        def pause_sleeper(seconds, task):
            if seconds == 0.5:
                stop_holder["paused_sleeps"] = stop_holder.get("paused_sleeps", 0) + 1
                if stop_holder["paused_sleeps"] >= 3:
                    ud2.data["rej"]["running"] = False

        sleeper2 = FakeSleeper(clock=world2.clock if world2.clock else None,
                               on_sleep=pause_sleeper)
        clock2 = Clock(datetime(2026, 12, 18, 10, 0, 0, tzinfo=timezone.utc))
        engine2, _, sleeper2, _ = make_engine(ud2, world2, sleeper=sleeper2, clock=clock2)
        orig_exec2 = engine2.execute_round

        async def exec_and_pause():
            result = await orig_exec2()
            ud2.data["rej"]["paused"] = True
            return result

        engine2.execute_round = exec_and_pause
        ud2.data["rej"]["running"] = True
        await asyncio.wait_for(engine2.run_forever(), timeout=5)
        st2 = ud2.data["rej"]["cycle_state"]
        self.assertEqual(st2["round_no"], 1)
        self.assertEqual(ud2.data["rej"]["joined_count"], 8)
        self.assertTrue(ud2.data["rej"]["paused"])
        self.assertEqual(stop_holder["paused_sleeps"], 3)
        # pauses happened only after the round completed
        self.assertEqual(sum(1 for _, s in sleeper2.calls if s == 0.5), 3)

        # Resume: state preserved, pointer and current chunks continue
        clock2.advance(600)
        ud2.data["rej"]["paused"] = False
        ud2.data["rej"]["running"] = True
        engine3, _, _, _ = make_engine(ud2, world2, clock=clock2)
        orig_exec3 = engine3.execute_round

        async def exec_stop_after():
            result = await orig_exec3()
            ud2.data["rej"]["running"] = False
            return result

        engine3.execute_round = exec_stop_after
        await asyncio.wait_for(engine3.run_forever(), timeout=5)
        self.assertEqual(st2["round_no"], 2)
        self.assertEqual(st2["next_group_index"], 0)
        self.assertEqual(st2["current_chunk"], {
            "A1": links2[0:2], "A2": links2[2:4],
            "A3": links2[4:6], "A4": links2[6:8]})
        self.assertEqual(ud2.data["rej"]["left_count"], 8)
        self.assertEqual(ud2.data["rej"]["joined_count"], 16)

    # ── 13. Log modes / notifications / log channel parsing ──
    async def test_log_modes_notifications_and_channel_parsing(self):
        links = make_links(4)
        phones = ["p1", "p2"]

        # detailed mode
        ud = make_ud(phones, links, chunk_size=2, log_mode="detailed",
                     log_channel="@mychan")
        world = World()
        engine, fbot, _, _ = make_engine(ud, world)
        await engine.execute_round()
        self.assertEqual(len(fbot.messages), 1)
        self.assertEqual(fbot.messages[0]["chat_id"], "@mychan")
        txt = fbot.messages[0]["text"]
        self.assertTrue(txt.startswith("🔄 R#1 | gap 5m"))
        self.assertIn("👤 A1", txt)
        self.assertIn("  ➕ G1 ✅", txt)
        self.assertIn("  ➕ G2 ✅", txt)
        self.assertIn("📊 4✅ 0➖ 0⚠️ 0❌ | next 5m", txt)

        # errors_only: successful round sends nothing
        ud2 = make_ud(phones, links, chunk_size=2, log_mode="errors_only",
                      log_channel="123456")
        world2 = World()
        engine2, fbot2, _, _ = make_engine(ud2, world2)
        await engine2.execute_round()
        self.assertEqual(fbot2.messages, [])
        self.assertEqual(bot._log_chat_id("123456"), 123456)
        self.assertEqual(bot._log_chat_id("-1001234567890"), -1001234567890)
        self.assertEqual(bot._log_chat_id("@mychan"), "@mychan")

        # notifications OFF suppresses everything (including error alerts)
        ud3 = make_ud(phones, links, chunk_size=2, log_mode="round_summary",
                      notifications=False, max_retries=0)
        def fail(client, action, link):
            if action == "join":
                return ChatForbiddenError(None)
            return None
        world3 = World(behavior=fail)
        engine3, fbot3, _, _ = make_engine(ud3, world3)
        await engine3.execute_round()
        self.assertEqual(fbot3.log_texts(-1001234567890), [])

        # notifications OFF also suppresses account re-login DM
        ud_n = make_ud(["n1"], links, chunk_size=1, notifications=False,
                       log_channel=-100123)
        ud_n.data["acc"]["n1"]["ss"] = ""
        world_n = World(connect_none={"n1"})
        engine_n, fbot_n, _, _ = make_engine(ud_n, world_n)
        await engine_n.execute_round()
        self.assertEqual(fbot_n.messages, [])

        # missing log channel: start blocked, engine log send returns False
        ud4 = make_ud(phones, links, log_channel="")
        self.assertEqual(bot._log_chat_id(ud4.data["rej"]["log_channel_id"]), None)
        ok, msg = await bot.start_rejoin_cycle(ud4.user_id, ud4, FakeBot())
        self.assertFalse(ok)
        self.assertIn("Log Channel ID required", msg)

    # ── 14. Settings defaults/clamping + menu buttons + message handler ──
    async def test_settings_defaults_menu_and_message_handler(self):
        rej = {}
        s = bot.rejoin_cycle_settings(rej)
        self.assertEqual(s, {
            "chunk_size": 2, "round_gap_minutes": 5, "join_delay": 3,
            "leave_delay": 3, "max_retries": 2, "log_mode": "round_summary",
            "log_channel_id": "", "notifications": True, "retry_on_flood": True})

        clamped = bot.rejoin_cycle_settings({
            "chunk_size": 99, "round_gap_minutes": 999,
            "join_delay": 0, "leave_delay": 999, "max_retries": 99,
            "log_mode": "weird", "notifications": False,
            "retry_on_flood": False, "log_channel_id": -100999,
        })
        self.assertEqual(clamped["chunk_size"], 10)
        self.assertEqual(clamped["round_gap_minutes"], 120)
        self.assertEqual(clamped["join_delay"], 1)
        self.assertEqual(clamped["leave_delay"], 60)
        self.assertEqual(clamped["max_retries"], 5)
        self.assertEqual(clamped["log_mode"], "round_summary")
        self.assertFalse(clamped["notifications"])
        self.assertFalse(clamped["retry_on_flood"])
        self.assertEqual(clamped["log_channel_id"], -100999)
        clamped_low = bot.rejoin_cycle_settings({
            "chunk_size": 0, "round_gap_minutes": 0,
            "join_delay": -3, "leave_delay": -1, "max_retries": -2})
        self.assertEqual(
            (clamped_low["chunk_size"], clamped_low["round_gap_minutes"],
             clamped_low["join_delay"], clamped_low["leave_delay"],
             clamped_low["max_retries"]), (1, 1, 1, 1, 0))
        bad = bot.rejoin_cycle_settings({"chunk_size": "abc",
                                         "round_gap_minutes": None,
                                         "max_retries": "x"})
        self.assertEqual((bad["chunk_size"], bad["round_gap_minutes"],
                          bad["max_retries"]), (2, 5, 2))

        # Menu buttons
        uid = bot.OWNER_ID
        ud = make_ud(["111", "222"], make_links(4), uid=uid)
        menu = bot.rejoin_menu(ud)
        datas = [btn.callback_data for row in menu.inline_keyboard for btn in row]
        for required in ("rejoin_start", "rejoin_pause", "rejoin_stop",
                         "rejoin_set_chunk", "rejoin_set_round_gap",
                         "rejoin_set_join_delay", "rejoin_set_leave_delay",
                         "rejoin_set_log_channel", "rejoin_logmode_cycle",
                         "rejoin_notify_toggle", "rejoin_retry_toggle",
                         "rejoin_set_max_retries", "rej_stats",
                         "rejoin_blacklist", "rejoin_autoapp_toggle"):
            self.assertIn(required, datas)
        labels = [btn.text for row in menu.inline_keyboard for btn in row]
        self.assertTrue(any("Chunk Size: 2" in x for x in labels))
        self.assertTrue(any("Round Gap: 5m" in x for x in labels))
        self.assertTrue(any("Join Delay: 3s" in x for x in labels))
        self.assertTrue(any("Leave Delay: 3s" in x for x in labels))
        self.assertTrue(any("Log Mode: round_summary" in x for x in labels))
        self.assertTrue(any("Notifications: ON" in x for x in labels))
        self.assertTrue(any("Retry Flood: ON" in x for x in labels))
        self.assertTrue(any("Max Retries: 2" in x for x in labels))

        # message_handler settings validation & persistence
        class FakeUser:
            def __init__(self, id):
                self.id = id

        class FakeMessage:
            def __init__(self):
                self.text = ""
                self.caption = ""
                self.photo = None
                self.document = None
                self.replies = []

            async def reply_text(self, text, **kw):
                self.replies.append((text, kw))

        class FakeUpdate:
            def __init__(self, uid):
                self.effective_user = FakeUser(uid)
                self.message = FakeMessage()

        class FakeContext:
            def __init__(self):
                self.user_data = {}
                self.bot = FakeBot()

        bot.USER_DATA_CACHE[uid] = ud
        try:
            async def send_state(state, text):
                upd = FakeUpdate(uid)
                upd.message.text = text
                ctx = FakeContext()
                ctx.user_data["_state"] = state
                await bot.message_handler(upd, ctx)
                return ctx, upd

            # valid chunk size
            ctx, upd = await send_state(bot.SET_CHUNK_SIZE, "4")
            self.assertEqual(ud.data["rej"]["chunk_size"], 4)
            self.assertIsNone(ctx.user_data["_state"])
            self.assertIn("4", upd.message.replies[-1][0])
            # invalid chunk size keeps state
            ctx, upd = await send_state(bot.SET_CHUNK_SIZE, "11")
            self.assertEqual(ud.data["rej"]["chunk_size"], 4)
            self.assertEqual(ctx.user_data["_state"], bot.SET_CHUNK_SIZE)
            self.assertIn("Range 1–10", upd.message.replies[-1][0])
            # round gap accepts m suffix and validates range
            ctx, upd = await send_state(bot.SET_ROUND_GAP, "15m")
            self.assertEqual(ud.data["rej"]["round_gap_minutes"], 15)
            self.assertIsNone(ctx.user_data["_state"])
            ctx, upd = await send_state(bot.SET_ROUND_GAP, "121")
            self.assertEqual(ctx.user_data["_state"], bot.SET_ROUND_GAP)
            # join delay
            ctx, upd = await send_state(bot.SET_JOIN_DELAY, "5s")
            self.assertEqual(ud.data["rej"]["join_delay"], 5)
            self.assertIsNone(ctx.user_data["_state"])
            ctx, upd = await send_state(bot.SET_JOIN_DELAY, "0")
            self.assertEqual(ctx.user_data["_state"], bot.SET_JOIN_DELAY)
            # leave delay
            ctx, upd = await send_state(bot.SET_LEAVE_DELAY, "7")
            self.assertEqual(ud.data["rej"]["leave_delay"], 7)
            self.assertIsNone(ctx.user_data["_state"])
            ctx, upd = await send_state(bot.SET_LEAVE_DELAY, "61")
            self.assertEqual(ctx.user_data["_state"], bot.SET_LEAVE_DELAY)
            # max retries
            ctx, upd = await send_state(bot.SET_MAX_RETRIES, "0")
            self.assertEqual(ud.data["rej"]["max_retries"], 0)
            self.assertIsNone(ctx.user_data["_state"])
            ctx, upd = await send_state(bot.SET_MAX_RETRIES, "6")
            self.assertEqual(ud.data["rej"]["max_retries"], 0)
            self.assertEqual(ctx.user_data["_state"], bot.SET_MAX_RETRIES)
            # log channel numeric + username + link + invalid invite
            ctx, upd = await send_state(bot.SET_LOG_CHANNEL, "-1009876543210")
            self.assertEqual(ud.data["rej"]["log_channel_id"], -1009876543210)
            self.assertIsNone(ctx.user_data["_state"])
            ctx, upd = await send_state(bot.SET_LOG_CHANNEL, "https://t.me/mychannel")
            self.assertEqual(ud.data["rej"]["log_channel_id"], "@mychannel")
            self.assertIsNone(ctx.user_data["_state"])
            ctx, upd = await send_state(bot.SET_LOG_CHANNEL, "t.me/another_chan")
            self.assertEqual(ud.data["rej"]["log_channel_id"], "@another_chan")
            self.assertIsNone(ctx.user_data["_state"])
            ctx, upd = await send_state(bot.SET_LOG_CHANNEL, "https://t.me/+invitehash")
            self.assertEqual(ud.data["rej"]["log_channel_id"], "@another_chan")
            self.assertEqual(ctx.user_data["_state"], bot.SET_LOG_CHANNEL)
            self.assertIn("Invite link support nahi", upd.message.replies[-1][0])
            ctx, upd = await send_state(bot.SET_LOG_CHANNEL, "!!! bad")
            self.assertEqual(ctx.user_data["_state"], bot.SET_LOG_CHANNEL)
            self.assertIn("Invalid channel", upd.message.replies[-1][0])
        finally:
            bot.USER_DATA_CACHE.pop(uid, None)

    # ── 15. UI callback toggles + resume wiring / startup prompt ──
    async def test_callbacks_resume_wiring_and_startup_prompt(self):
        uid = bot.OWNER_ID

        class FakeQuery:
            def __init__(self, data):
                self.data = data
                self.from_user = types.SimpleNamespace(id=uid)
                self.answers = []
                self.edits = []
                self.markups = []

            async def answer(self, text=None, show_alert=False):
                if self.answers:
                    raise RuntimeError("callback answered twice")
                self.answers.append((text, show_alert))

            async def edit_message_text(self, text, **kw):
                self.edits.append((text, kw))

            async def edit_message_reply_markup(self, reply_markup=None):
                self.markups.append(reply_markup)

        class FakeUpdate:
            def __init__(self, query):
                self.callback_query = query

        class FakeContext:
            def __init__(self):
                self.bot = FakeBot()
                self.user_data = {}

        valid_links = make_links(4)
        ud = make_ud(["p1", "p2"], valid_links, uid=uid, log_channel=-100123)
        bot.USER_DATA_CACHE[uid] = ud

        async def press(data):
            q = FakeQuery(data)
            ctx = FakeContext()
            await bot.button_handler(FakeUpdate(q), ctx)
            return q, ctx

        try:
            q, _ = await press("rejoin_logmode_cycle")
            self.assertEqual(ud.data["rej"]["log_mode"], "detailed")
            q, _ = await press("rejoin_logmode_cycle")
            self.assertEqual(ud.data["rej"]["log_mode"], "errors_only")
            q, _ = await press("rejoin_logmode_cycle")
            self.assertEqual(ud.data["rej"]["log_mode"], "round_summary")
            q, _ = await press("rejoin_notify_toggle")
            self.assertFalse(ud.data["rej"]["notifications"])
            q, _ = await press("rejoin_retry_toggle")
            self.assertFalse(ud.data["rej"]["retry_on_flood"])
            q, _ = await press("rejoin_set_max_retries")
            self.assertIn("MAX RETRIES", q.edits[-1][0])
            q, _ = await press("rejoin_set_chunk")
            self.assertIn("CHUNK SIZE", q.edits[-1][0])
            # stop callback sets flags (not live) and says stopped
            ud.data["rej"]["running"] = True
            q, _ = await press("rejoin_stop")
            self.assertFalse(ud.data["rej"]["running"])
            self.assertFalse(ud.data["rej"]["paused"])
            self.assertIn("STOPPED", q.edits[-1][0])
            # noop + pause while stopped answer callback exactly once (no double-answer error)
            q, _ = await press("rejoin_noop")
            self.assertEqual(len(q.answers), 1)
            self.assertFalse(any("Error:" in e[0] for e in q.edits))
            q, _ = await press("rejoin_pause")
            self.assertEqual(len(q.answers), 1)
            self.assertTrue(q.answers[0][1])
            self.assertFalse(any("Error:" in e[0] for e in q.edits))

            # resume_all wiring uses start_rejoin_cycle and launches the worker
            ud.data["rej"]["running"] = True
            ud.data["rej"]["paused"] = False
            started = {"called": False}
            orig_task = bot.rejoin_cycle_task

            async def fake_task(user_id, task_bot):
                started["called"] = True

            bot.rejoin_cycle_task = fake_task
            try:
                q, ctx = await press("resume_all")
                await asyncio.sleep(0)
                self.assertTrue(started["called"])
                self.assertTrue(ud.data["rej"]["running"])
                self.assertFalse(ud.data["rej"]["paused"])
                self.assertIn("Started now: 🔄 Rejoin Cycle", q.edits[-1][0])
                await asyncio.gather(*[t for t in bot.active_tasks.get(uid, {}).values()
                                       if not t.done()], return_exceptions=True)
            finally:
                bot.rejoin_cycle_task = orig_task
                bot.active_tasks.pop(uid, None)

            # start_rejoin_cycle validation errors
            ud_bad = make_ud(["p1"], [], uid=999, log_channel=-100123)
            ok, msg = await bot.start_rejoin_cycle(999, ud_bad, FakeBot())
            self.assertFalse(ok)
            self.assertIn("No approved group links", msg)
            ok, msg = await bot.start_rejoin_cycle(999, ud_bad, FakeBot(),
                                                   require_log_channel=False)
            self.assertFalse(ok)
            self.assertIn("No approved group links", msg)
            ud_bad2 = make_ud([], [], uid=998, log_channel=-100123)
            ok, msg = await bot.start_rejoin_cycle(998, ud_bad2, FakeBot())
            self.assertFalse(ok)
            self.assertIn("No active accounts", msg)
        finally:
            bot.USER_DATA_CACHE.pop(uid, None)
            bot.active_tasks.pop(uid, None)

        # ── startup resume prompt: lists running non-paused only ──
        saved_store = copy.deepcopy(STORAGE.store)
        try:
            STORAGE.store = {
                "user:101:data": {
                    "rej": {"running": True, "paused": False,
                            "cycle_state": {"round_no": 2}}},
                "user:102:data": {
                    "rej": {"running": True, "paused": True,
                            "cycle_state": {"round_no": 9}}},
                "user:103:data": {
                    "rej": {"running": False, "paused": False}},
            }
            prompt_bot = FakeBot()
            app = types.SimpleNamespace(bot=prompt_bot)
            orig_sleep = bot.asyncio.sleep

            async def fast_sleep(sec):
                return None

            bot.asyncio.sleep = fast_sleep
            try:
                await bot.check_resume_tasks(app)
            finally:
                bot.asyncio.sleep = orig_sleep
            self.assertEqual(len(prompt_bot.messages), 1)
            self.assertEqual(prompt_bot.messages[0]["chat_id"], 101)
            txt = prompt_bot.messages[0]["text"]
            self.assertIn("Bot Restarted", txt)
            self.assertIn("Rejoin Cycle — round #2", txt)
            self.assertNotIn("round #9", txt)
            kb = prompt_bot.messages[0]["kwargs"]["reply_markup"].inline_keyboard
            callbacks = [b.callback_data for row in kb for b in row]
            self.assertEqual(callbacks, ["resume_all", "resume_stop"])
        finally:
            STORAGE.store = saved_store
            bot.active_tasks.pop(uid, None)
            bot.active_tasks[uid] = {}

    # ── 16. Preflight guards + re-login callback ──
    async def test_relogin_callback_and_run_forever_preflight(self):
        links = make_links(2)
        # No active accounts → preflight stops immediately without waiting gap
        ud_empty = make_ud([], links, gap=5)
        world = World()
        engine, _, sleeper, _ = make_engine(ud_empty, world)
        engine.rej["running"] = True
        await asyncio.wait_for(engine.run_forever(), timeout=5)
        self.assertFalse(engine.rej["running"])
        self.assertEqual(engine.rej["last_error"], "No active accounts")
        self.assertEqual(engine.rej["cycle_state"]["round_no"], 0)
        self.assertEqual(sleeper.calls, [])
        with self.assertRaises(bot.JoinCycleError):
            await engine.execute_round()

        # No approved links → preflight stops; execute_round raises
        ud_nolinks = make_ud(["p1"], [], gap=5)
        world_nl = World()
        engine_nl, _, sleeper_nl, _ = make_engine(ud_nolinks, world_nl)
        engine_nl.rej["running"] = True
        await asyncio.wait_for(engine_nl.run_forever(), timeout=5)
        self.assertFalse(engine_nl.rej["running"])
        self.assertEqual(engine_nl.rej["last_error"], "No approved groups")
        self.assertEqual(sleeper_nl.calls, [])
        with self.assertRaises(bot.JoinCycleError):
            await engine_nl.execute_round()

        # Re-login callback (inactive account → OTP state + session request)
        uid = bot.OWNER_ID
        ud = make_ud(["p1"], links, uid=uid)
        ud.data["acc"]["p1"]["active"] = False
        bot.USER_DATA_CACHE[uid] = ud

        class FakeQuery:
            def __init__(self, data):
                self.data = data
                self.from_user = types.SimpleNamespace(id=uid)
                self.answers = []
                self.edits = []
                self.markups = []

            async def answer(self, text=None, show_alert=False):
                if self.answers:
                    raise RuntimeError("callback answered twice")
                self.answers.append((text, show_alert))

            async def edit_message_text(self, text, **kw):
                self.edits.append((text, kw))

            async def edit_message_reply_markup(self, reply_markup=None):
                self.markups.append(reply_markup)

        class FakeUpdate:
            def __init__(self, query):
                self.callback_query = query

        class FakeContext:
            def __init__(self):
                self.bot = FakeBot()
                self.user_data = {}

        calls = []

        class FakeTelegramClient:
            def __init__(self, session, api_id, api_hash):
                self.session = session
                self.api_id = api_id
                self.api_hash = api_hash

            async def connect(self):
                calls.append("connect")

            async def send_code_request(self, phone):
                calls.append(("code", phone))

            async def disconnect(self):
                calls.append("disconnect")

        orig_tg = bot.TelegramClient
        bot.TelegramClient = FakeTelegramClient
        try:
            q = FakeQuery("relogin_acc_p1")
            ctx = FakeContext()
            ret = await bot.button_handler(FakeUpdate(q), ctx)
            self.assertEqual(ret, bot.OTP)
            self.assertEqual(ctx.user_data["_state"], bot.OTP)
            self.assertEqual(ctx.user_data["_temp"], {"phone": "p1"})
            self.assertIn("session_p1", ctx.user_data)
            self.assertIn(("code", "p1"), calls)
            self.assertIn("RE-LOGIN", q.edits[-1][0])
            self.assertIn("p1", q.edits[-1][0])

            # Failure path
            class FailingTG(FakeTelegramClient):
                async def send_code_request(self, phone):
                    calls.append(("fail_code", phone))
                    raise RuntimeError("code request failed")

            bot.TelegramClient = FailingTG
            q2 = FakeQuery("relogin_acc_p1")
            ctx2 = FakeContext()
            ret2 = await bot.button_handler(FakeUpdate(q2), ctx2)
            self.assertIsNone(ret2)
            self.assertIn("Re-login failed", q2.edits[-1][0])
            self.assertIn("code request failed", q2.edits[-1][0])
            self.assertNotIn("_state", ctx2.user_data)

            # Unknown account
            q3 = FakeQuery("relogin_acc_999")
            ctx3 = FakeContext()
            await bot.button_handler(FakeUpdate(q3), ctx3)
            self.assertIn("Account not found", q3.edits[-1][0])
        finally:
            bot.TelegramClient = orig_tg
            bot.USER_DATA_CACHE.pop(uid, None)
            bot.active_tasks.pop(uid, None)

    # ── 16b. Cancelled old task must not remove a newly started task ──
    async def test_cancelled_old_task_does_not_remove_new_task(self):
        uid = 777001
        ud = make_ud(["p1"], make_links(2), uid=uid, log_channel=-100123)
        bot.USER_DATA_CACHE[uid] = ud
        gate = asyncio.Event()

        async def wait_forever(self):
            await gate.wait()

        orig = bot.JoinCycleEngine.run_forever
        bot.JoinCycleEngine.run_forever = wait_forever
        try:
            old = asyncio.create_task(bot.rejoin_cycle_task(uid, ud))
            bot.active_tasks.setdefault(uid, {})["rej"] = old
            await asyncio.sleep(0)
            # resume_stop-like cancel of old task
            t = bot.active_tasks[uid].pop("rej", None)
            self.assertIs(t, old)
            t.cancel()
            # immediate new start
            new = asyncio.create_task(bot.rejoin_cycle_task(uid, ud))
            bot.active_tasks[uid]["rej"] = new
            for _ in range(4):
                await asyncio.sleep(0)
            self.assertTrue(old.done())
            self.assertFalse(new.done())
            self.assertIs(bot.active_tasks[uid].get("rej"), new)
            self.assertTrue(bot.task_alive(uid, "rej"))
            new.cancel()
            await asyncio.gather(old, new, return_exceptions=True)
        finally:
            bot.JoinCycleEngine.run_forever = orig
            bot.active_tasks.pop(uid, None)
            bot.USER_DATA_CACHE.pop(uid, None)

    # ── 16c. UI edge states, legacy toggle, single answer, stale state ──
    async def test_ui_edge_states_single_answer_and_state_clear(self):
        uid = bot.OWNER_ID

        class Q:
            def __init__(self, data):
                self.data = data
                self.from_user = types.SimpleNamespace(id=uid)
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

        class Upd:
            def __init__(self, q):
                self.callback_query = q
                self.effective_user = types.SimpleNamespace(id=uid)

        class Ctx:
            def __init__(self):
                self.bot = FakeBot()
                self.user_data = {}

        async def press(data, ctx=None):
            q = Q(data)
            ctx = ctx or Ctx()
            await bot.button_handler(Upd(q), ctx)
            return q, ctx

        ud = make_ud(["p1", "p2"], make_links(4), uid=uid, log_channel=-100123)
        bot.USER_DATA_CACHE[uid] = ud
        dummy = asyncio.create_task(asyncio.sleep(30))
        bot.active_tasks.setdefault(uid, {})["rej"] = dummy
        try:
            rej = ud.data["rej"]
            rej.update(running=True, paused=True, round_in_progress=True)
            self.assertEqual(bot.rejoin_status(uid, ud), "pausing")
            flat = [b for row in bot.rejoin_menu(ud).inline_keyboard for b in row]
            self.assertEqual((flat[0].text, flat[0].callback_data),
                             ("⏳  PAUSING", "rejoin_noop"))

            # cancelling a pending pause answers once and resumes flags
            q, _ = await press("rejoin_pause")
            self.assertEqual(len(q.answers), 1)
            self.assertIn("PAUSE CANCELLED", q.edits[-1][0])
            self.assertFalse(rej["paused"])

            # legacy toggle acts as STOP while running
            rej.update(running=True, paused=False, round_in_progress=True)
            q, _ = await press("rejoin_toggle")
            self.assertEqual(len(q.answers), 1)
            self.assertIn("STOP REQUESTED", q.edits[-1][0])
            self.assertFalse(rej["running"])

            # pressing any button clears a stale pending input state
            ctx = Ctx()
            ctx.user_data["_state"] = 42
            q, ctx = await press("back_main", ctx)
            self.assertNotIn("_state", ctx.user_data)

            # dashboard/help answer callback themselves; no double answer error
            for cb in ("menu_dashboard", "menu_help"):
                q, _ = await press(cb)
                self.assertEqual(len(q.answers), 1)
                self.assertFalse(any("Error:" in e[0] for e in q.edits))

            # scrap add: empty pending -> custom alert once; pending -> top answer once
            ud.data.setdefault("scraper", {})
            ud.data["scraper"]["pending"] = []
            q, _ = await press("scrap_add_yes")
            self.assertEqual(len(q.answers), 1)
            self.assertTrue(q.answers[0][1])
            self.assertIn("No pending", q.answers[0][0])

            ud.data["scraper"]["pending"] = ["u1"]
            orig_add = bot.scrap_add_task

            async def fake_add(*a, **k):
                return None

            bot.scrap_add_task = fake_add
            try:
                q, _ = await press("scrap_add_yes")
                await asyncio.sleep(0)
                self.assertEqual(len(q.answers), 1)
                self.assertIn("ADD STARTED", q.edits[-1][0])
            finally:
                bot.scrap_add_task = orig_add
                task = bot.active_tasks.get(uid, {}).pop("scrap_add", None)
                if task and not task.done():
                    task.cancel()
        finally:
            dummy.cancel()
            try:
                await dummy
            except asyncio.CancelledError:
                pass
            bot.active_tasks.pop(uid, None)
            bot.USER_DATA_CACHE.pop(uid, None)

    # ── 17. Pure formatter helpers ──
    async def test_format_helpers(self):
        self.assertEqual(bot.compress_group_labels(["G21", "G22"]), "G21,22")
        self.assertEqual(bot.compress_group_labels(["G7", "G8", "G9"]), "G7,8,9")
        self.assertEqual(bot.compress_group_labels(["G1"]), "G1")
        self.assertEqual(bot.compress_group_labels([]), "")
        self.assertEqual(bot.compress_group_labels(["X1", "G2"]), "X1, G2")

        result = {
            "round_no": 12,
            "gap_minutes": 5,
            "accounts": [
                {"label": "A1", "leave": [], "join": [
                    {"glabel": "G23", "outcome": "ok"},
                    {"glabel": "G24", "outcome": "ok"}]},
                {"label": "A2", "leave": [
                    {"glabel": "G21", "outcome": "ok"},
                    {"glabel": "G22", "outcome": "ok"}],
                 "join": [
                    {"glabel": "G23", "outcome": "warn", "seconds": 30},
                    {"glabel": "G24", "outcome": "fail", "reason": "banned"}]},
            ],
            "counts": {"join_ok": 7, "leave_ok": 8, "warn": 1, "fail": 1, "skip": 0},
        }
        summary = bot.format_round_summary(result)
        lines = summary.splitlines()
        self.assertEqual(lines[0], "🔄 R#12 | gap 5m")
        self.assertEqual(lines[1], "A1 ➕G23,24 ✅")
        self.assertEqual(lines[-1], "📊 7✅ 8➖ 1⚠️ 1❌ | next 5m")
        self.assertIn("A2 ➖G21,22 ➕G23 ⚠️30s, G24 ❌(banned)", summary)

        # skip formatting for leaves and joins
        skip_res = {"label": "A1",
                    "leave": [{"glabel": "G1", "outcome": "skip"}],
                    "join": [{"glabel": "G2", "outcome": "skip"}]}
        line = bot.format_account_line(skip_res)
        self.assertEqual(line, "A1 ➖G1 ⏭ ➕G2 ⏭")

        # time helpers
        self.assertEqual(bot.utc_now_iso(datetime(2026, 1, 2, 3, 4, 5,
                                                  tzinfo=timezone.utc)),
                         "2026-01-02T03:04:05Z")
        parsed = bot.parse_utc_iso("2026-01-02T03:04:05Z")
        self.assertEqual(parsed, datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc))
        self.assertIsNone(bot.parse_utc_iso(""))
        self.assertIsNone(bot.parse_utc_iso("garbage"))
        self.assertEqual(bot.remaining_gap_seconds("", 5), 0.0)
        self.assertAlmostEqual(
            bot.remaining_gap_seconds(
                "2026-01-02T03:00:00Z", 5,
                datetime(2026, 1, 2, 3, 3, 0, tzinfo=timezone.utc)), 120.0)
        self.assertEqual(
            bot.remaining_gap_seconds(
                "2026-01-02T03:00:00Z", 5,
                datetime(2026, 1, 2, 4, 0, 0, tzinfo=timezone.utc)), 0.0)

        # circular assign helper
        links = make_links(4)
        chunks, cur = bot.assign_circular_chunks(links, ["A1", "A2"], 3, 2)
        self.assertEqual(chunks, {"A1": [links[3], links[0]],
                                  "A2": [links[1], links[2]]})
        self.assertEqual(cur, 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
