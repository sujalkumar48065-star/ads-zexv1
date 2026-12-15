# file: ghost_cycler.py
#!/usr/bin/env python3
"""Telegram cycler core.

CONFIG keys read:
  api_id, api_hash, join_bucket_max, join_bucket_window_sec,
  leave_bucket_max, leave_bucket_window_sec, leave_delay_min_sec,
  leave_delay_max_sec, join_jitter_min_sec, join_jitter_max_sec,
  rejoin_cooldown_sec, flood_tier1_sec, flood_tier2_sec, state_file,
  groups_file, sessions_file, proxies_file, log_file
"""

import asyncio
import json
import logging
import os
import random
import signal
import time
from collections import deque
from datetime import datetime

from telethon import TelegramClient
from telethon.errors import (
    FloodWaitError,
    InviteHashExpiredError,
    PeerFloodError,
    UserAlreadyParticipantError,
)
from telethon.sessions import StringSession

from bypass_layer import BypassLayer
from logging_config import (
    BOOT,
    BUCKET_DEFER,
    ERROR,
    FLOOD,
    JOIN,
    LEAVE,
    PEERFLOOD,
    SHUTDOWN,
    SKIP,
    STATE_SAVE,
    setup_logging,
    log_event,
)

log = logging.getLogger("cycler")

REQUIRED_CONFIG = [
    "api_id", "api_hash",
    "join_bucket_max", "join_bucket_window_sec",
    "leave_bucket_max", "leave_bucket_window_sec",
    "leave_delay_min_sec", "leave_delay_max_sec",
    "join_jitter_min_sec", "join_jitter_max_sec",
    "rejoin_cooldown_sec", "flood_tier1_sec", "flood_tier2_sec",
    "state_file", "groups_file", "sessions_file", "proxies_file", "log_file",
]

CONFIG = {}
GROUPS = []
SESSIONS = {}
PROXIES = {}
LAYER = None


# --------------------------------------------------------------------- config
def load_config(path="config.json"):
    with open(path, "r", encoding="utf-8") as handle:
        config = json.load(handle)
    missing = [key for key in REQUIRED_CONFIG if key not in config]
    if missing:
        raise SystemExit("config.json missing required keys: %s" % ", ".join(missing))
    return config


def load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return default


# ---------------------------------------------------------------------- state
def _normalize_key(key):
    if isinstance(key, int):
        return key
    text = str(key)
    try:
        return int(text)
    except (TypeError, ValueError):
        return text


class CyclerState:
    """Crash-safe state shared with the bypass layer."""

    def __init__(self):
        self.last_joined = {}
        self.account_cooldowns = {}
        self.pending_leave = deque()
        self.group_owner = {}
        self.suspended = {}
        self.boot_ts = time.time()
        self.metrics = {}

    @classmethod
    def from_dict(cls, data):
        state = cls()
        state.apply_dict(data)
        return state

    def to_dict(self):
        return {
            "last_joined": dict(self.last_joined),
            "account_cooldowns": dict(self.account_cooldowns),
            "pending_leave": [list(item) for item in self.pending_leave],
            "group_owner": {str(k): v for k, v in self.group_owner.items()},
            "suspended": dict(self.suspended),
            "boot_ts": self.boot_ts,
            "metrics": dict(self.metrics),
        }

    def load(self, path):
        data = load_json(path, None)
        if not isinstance(data, dict):
            return
        self.apply_dict(data)

    def apply_dict(self, data):
        if not isinstance(data, dict):
            return
        self.last_joined = {
            str(k): float(v) for k, v in (data.get("last_joined") or {}).items()
        }
        self.account_cooldowns = {
            str(k): float(v) for k, v in (data.get("account_cooldowns") or {}).items()
        }
        self.pending_leave = deque()
        for item in data.get("pending_leave") or []:
            if isinstance(item, (list, tuple)) and len(item) == 3:
                self.pending_leave.append(
                    [_normalize_key(item[0]), float(item[1]), str(item[2])]
                )
        self.group_owner = {
            _normalize_key(k): v
            for k, v in (data.get("group_owner") or {}).items()
        }
        self.suspended = {
            str(k): float(v) for k, v in (data.get("suspended") or {}).items()
        }
        boot_ts = data.get("boot_ts")
        self.boot_ts = float(boot_ts) if boot_ts is not None else time.time()
        self.metrics = dict(data.get("metrics") or {})

    def save(self, path):
        payload = self.to_dict()
        directory = os.path.dirname(os.path.abspath(path)) or "."
        os.makedirs(directory, exist_ok=True)
        temp_path = path + ".tmp"
        with open(temp_path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)


def load_state(path=None):
    state = CyclerState()
    state.load(path or CONFIG.get("state_file", "state.json"))
    return state


def save_state(state, path=None):
    state.save(path or CONFIG.get("state_file", "state.json"))


# --------------------------------------------------------------------- bucket
class SlidingWindowBucket:
    """Per-account sliding window rate limiter."""

    def __init__(self, max_calls, window_sec, clock=None):
        self.max_calls = int(max_calls)
        self.window_sec = int(window_sec)
        self.calls = deque()
        self.clock = clock or time.time

    def _prune(self):
        now = self.clock()
        while self.calls and now - self.calls[0] > self.window_sec:
            self.calls.popleft()

    def has_slot(self):
        self._prune()
        return len(self.calls) < self.max_calls

    def consume(self):
        self.calls.append(self.clock())


# -------------------------------------------------------------------- devices
MODELS = ["Samsung Galaxy S23", "iPhone 15 Pro", "Xiaomi 13", "OnePlus 11", "Google Pixel 8"]
SYSTEMS = ["Android 14", "iOS 17.2", "Android 13"]
APPS = ["10.2.3", "10.1.0", "10.2.1"]


def _device_combos():
    return [
        {"device_model": model, "system_version": system, "app_version": app}
        for model in MODELS
        for system in SYSTEMS
        for app in APPS
    ]


def pick_device(account_index):
    combos = _device_combos()
    device = dict(combos[account_index % len(combos)])
    device["lang_code"] = "en"
    device["system_lang_code"] = "en-US"
    return device


def _proxy_for(account_name):
    proxy = PROXIES.get(account_name)
    if not proxy:
        return None
    if isinstance(proxy, dict):
        return (
            proxy.get("type", "socks5"),
            proxy.get("host"),
            int(proxy.get("port", 0)),
            bool(proxy.get("rdns", True)),
            proxy.get("username") or proxy.get("user"),
            proxy.get("password") or proxy.get("pass"),
        )
    return tuple(proxy)


# --------------------------------------------------------------------- worker
async def account_worker(account_name, account_index, session_str, groups, clients,
                         buckets, shutdown_event, state, layer, pending_lock):
    proxy = _proxy_for(account_name)
    device = pick_device(account_index)
    client = TelegramClient(
        StringSession(session_str),
        CONFIG["api_id"],
        CONFIG["api_hash"],
        proxy=proxy,
        **device,
    )
    try:
        await client.start()
        clients[account_name] = client
        buckets[account_name] = {
            "join": SlidingWindowBucket(
                CONFIG["join_bucket_max"], CONFIG["join_bucket_window_sec"]
            ),
            "leave": SlidingWindowBucket(
                CONFIG["leave_bucket_max"], CONFIG["leave_bucket_window_sec"]
            ),
        }
        log_event(
            log, BOOT, acc=account_name, device=device["device_model"],
            proxy=(proxy[1] if proxy else "none"),
        )

        while not shutdown_event.is_set():
            now = time.time()
            cooldown_until = max(
                float(state.account_cooldowns.get(account_name, 0) or 0),
                float(state.suspended.get(account_name, 0) or 0),
            )
            if now < cooldown_until:
                await asyncio.sleep(min(30, max(1, cooldown_until - now)))
                continue

            if not buckets[account_name]["join"].has_slot():
                log_event(log, BUCKET_DEFER, acc=account_name, bucket="join")
                await asyncio.sleep(1)
                continue

            group = await layer.assign_group(account_index, account_name)
            if group is None:
                await asyncio.sleep(5)
                continue

            gid = layer.group_key(group)
            if layer.in_rejoin_cooldown(account_name, gid):
                log_event(log, SKIP, acc=account_name, gid=gid, reason="rejoin_cooldown")
                await layer.release_group(gid, account_name)
                continue

            invite = layer.pick_invite(group, account_index, account_name)
            if invite is None:
                # Single-invite gap or exhausted rotation: release and retry later.
                await layer.release_group(gid, account_name)
                layer.rewind_cursor(account_index)
                await asyncio.sleep(random.uniform(10, 30))
                continue

            buckets[account_name]["join"].consume()
            try:
                await client.join_chat(invite)
                if group.get("id") is None:
                    try:
                        entity = await client.get_entity(invite)
                        real_id = getattr(entity, "id", None)
                        if real_id:
                            group["id"] = int(real_id)
                            await layer.rekey_group(gid, group["id"], account_name)
                            gid = group["id"]
                    except Exception as exc:
                        log_event(log, SKIP, acc=account_name, gid=gid,
                                  reason="id_unresolved", error=str(exc)[:80])

                state.last_joined["%s|%s" % (account_name, gid)] = time.time()
                layer.record_join(group, invite, account_name)
                leave_at = time.time() + random.uniform(
                    CONFIG["leave_delay_min_sec"], CONFIG["leave_delay_max_sec"]
                )
                async with pending_lock:
                    state.pending_leave.append([gid, leave_at, account_name])
                log_event(log, JOIN, acc=account_name, gid=gid,
                          invite_idx=(group["invites"].index(invite)
                                      if invite in group.get("invites", []) else -1))

            except UserAlreadyParticipantError:
                state.last_joined["%s|%s" % (account_name, gid)] = time.time()
                layer.record_join(group, invite, account_name)
                async with pending_lock:
                    state.pending_leave.append([gid, time.time() + 10, account_name])
                log_event(log, JOIN, acc=account_name, gid=gid, already=True)

            except InviteHashExpiredError:
                await layer.release_group(gid, account_name)
                log_event(log, SKIP, acc=account_name, gid=gid, reason="invite_expired")

            except FloodWaitError as exc:
                retry = await layer.handle_flood(account_name, exc.seconds, gid)
                if retry:
                    layer.rewind_cursor(account_index)
                log_event(log, FLOOD, acc=account_name, gid=gid,
                          wait=exc.seconds, action="worker")

            except PeerFloodError:
                await layer.handle_peerflood(account_name, gid)

            except asyncio.CancelledError:
                raise

            except Exception as exc:
                await layer.release_group(gid, account_name)
                log_event(log, ERROR, acc=account_name, gid=gid,
                          error="%s: %s" % (type(exc).__name__, str(exc)[:120]))

            await asyncio.sleep(random.uniform(
                CONFIG["join_jitter_min_sec"], CONFIG["join_jitter_max_sec"]
            ))
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        log_event(log, ERROR, acc=account_name, error="%s: %s" %
                  (type(exc).__name__, str(exc)[:160]))
    finally:
        try:
            await client.disconnect()
        except Exception:
            pass
        clients.pop(account_name, None)


# --------------------------------------------------------------- leave worker
async def leave_worker(clients, buckets, state, pending_lock, shutdown_event, layer):
    while not shutdown_event.is_set():
        now = time.time()
        due = []
        async with pending_lock:
            keep = deque()
            for entry in state.pending_leave:
                if float(entry[1]) <= now:
                    due.append(entry)
                else:
                    keep.append(entry)
            state.pending_leave = keep

        for gid, _leave_at, account_name in due:
            if account_name not in clients:
                continue
            bucket = buckets.get(account_name, {}).get("leave")
            if bucket is None or not bucket.has_slot():
                async with pending_lock:
                    state.pending_leave.append([gid, now + 5, account_name])
                continue
            bucket.consume()
            try:
                await clients[account_name].delete_dialog(gid)
                await layer.release_group(gid, account_name)
                log_event(log, LEAVE, acc=account_name, gid=gid)
            except FloodWaitError as exc:
                state.account_cooldowns[account_name] = now + exc.seconds
                async with pending_lock:
                    state.pending_leave.append([gid, now + exc.seconds, account_name])
                log_event(log, FLOOD, acc=account_name, gid=gid,
                          wait=exc.seconds, action="leave")
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                await layer.release_group(gid, account_name)
                log_event(log, ERROR, acc=account_name, gid=gid,
                          error="leave %s: %s" % (type(exc).__name__, str(exc)[:100]))
            await asyncio.sleep(random.uniform(2, 5))

        await asyncio.sleep(1)


# --------------------------------------------------------------- state saver
async def state_saver(state, shutdown_event, layer=None):
    while not shutdown_event.is_set():
        await asyncio.sleep(30)
        if shutdown_event.is_set():
            break
        state.metrics["pending_leave"] = len(state.pending_leave)
        state.metrics["owned_groups"] = sum(
            1 for owner in state.group_owner.values() if owner
        )
        if layer is not None:
            state.metrics["migration_queue_len"] = len(layer.pool_migration_queue)
        save_state(state)
        log_event(log, STATE_SAVE, pending_leave=len(state.pending_leave),
                  owned=state.metrics["owned_groups"])


# --------------------------------------------------------------------- hooks
async def handle_flood(account_name, wait_seconds, group_id):
    """Part 3 hook: three-tier circuit breaker."""
    if LAYER is None:
        return False
    return await LAYER.handle_flood(account_name, wait_seconds, group_id)


async def assign_group(account_index):
    """Part 3 hook: pool-aware assignment (stride + migration)."""
    if LAYER is None:
        return None
    account_name = LAYER.accounts[account_index] if account_index < len(LAYER.accounts) else None
    return await LAYER.assign_group(account_index, account_name)


def pick_invite(group, account_index, account_name):
    """Part 3 hook: invite rotation and single-invite gap."""
    if LAYER is None:
        return (group.get("invites") or [None])[0]
    return LAYER.pick_invite(group, account_index, account_name)


# ---------------------------------------------------------------------- main
def _install_signal_handlers(loop, shutdown_event):
    def _stop(*_args):
        shutdown_event.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _stop)
        except (NotImplementedError, RuntimeError):
            try:
                signal.signal(sig, _stop)
            except Exception:
                pass


async def main():
    global CONFIG, GROUPS, SESSIONS, PROXIES, LAYER

    CONFIG = load_config("config.json")
    setup_logging(CONFIG["log_file"], "INFO")
    GROUPS = load_json(CONFIG["groups_file"], [])
    SESSIONS = load_json(CONFIG["sessions_file"], {})
    PROXIES = load_json(CONFIG["proxies_file"], {})

    if not isinstance(GROUPS, list) or not GROUPS:
        raise SystemExit("groups.json is empty or invalid")
    if not isinstance(SESSIONS, dict) or not SESSIONS:
        raise SystemExit("sessions.json is empty — run session_generator.py first")

    random.shuffle(GROUPS)
    state = load_state()
    state.boot_ts = time.time()
    accounts = list(SESSIONS.keys())
    LAYER = BypassLayer(CONFIG, GROUPS, accounts, state)
    LAYER.restore_transient_state()

    clients = {}
    buckets = {}
    pending_lock = asyncio.Lock()
    shutdown_event = asyncio.Event()
    _install_signal_handlers(asyncio.get_running_loop(), shutdown_event)

    log_event(log, BOOT, accounts=len(accounts), groups=len(GROUPS), loop="infinite")

    tasks = []
    for index, account_name in enumerate(accounts):
        session_str = SESSIONS.get(account_name)
        if not session_str:
            log_event(log, ERROR, acc=account_name, error="empty session")
            continue
        tasks.append(asyncio.create_task(
            account_worker(account_name, index, session_str, GROUPS, clients,
                           buckets, shutdown_event, state, LAYER, pending_lock)
        ))
    tasks.append(asyncio.create_task(
        leave_worker(clients, buckets, state, pending_lock, shutdown_event, LAYER)
    ))
    tasks.append(asyncio.create_task(state_saver(state, shutdown_event, LAYER)))

    try:
        await asyncio.gather(*tasks)
    except asyncio.CancelledError:
        pass
    finally:
        shutdown_event.set()
        for task in tasks:
            if not task.done():
                task.cancel()
        save_state(state)
        log_event(log, SHUTDOWN, accounts=len(accounts),
                  pending_leave=len(state.pending_leave))


if __name__ == "__main__":
    asyncio.run(main())
