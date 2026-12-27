#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# ╔══════════════════════════════════════════════════════════════════╗
# ║  JOIN CYCLE BOT                                                   ║
# ║  Accounts • Rotating Join/Leave Cycle • Access • Proxy • Reset    ║
# ╚══════════════════════════════════════════════════════════════════╝

import asyncio
import hashlib
import html
import io
import json
import logging
import os
import random
import re
import sys
import time
import traceback
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

try:
    from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
except ImportError:
    import subprocess
    subprocess.check_call([sys.executable, "-m", "pip", "install",
                           "python-telegram-bot==21.11.1", "-q"],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup

from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler, MessageHandler,
    filters, ContextTypes,
)
from telegram.constants import ParseMode

try:
    from telethon import TelegramClient
    from telethon.errors import (
        SessionPasswordNeededError, FloodWaitError, ChannelPrivateError,
        ChannelInvalidError, InviteHashExpiredError, InviteHashInvalidError,
        UserAlreadyParticipantError, UserKickedError, PeerFloodError,
        UsernameNotOccupiedError, UsernameInvalidError, ChatForbiddenError,
        InviteRequestSentError, ChannelsTooMuchError, UserDeactivatedError,
        AuthKeyUnregisteredError, SessionRevokedError, SessionExpiredError,
        ChatAdminRequiredError,
        UserNotParticipantError, UserBannedInChannelError,
        PhoneCodeInvalidError, PhoneCodeExpiredError, PasswordHashInvalidError,
    )
    from telethon.tl.functions.channels import (
        JoinChannelRequest, LeaveChannelRequest, GetFullChannelRequest,
        GetParticipantsRequest,
    )
    from telethon.tl.functions.messages import (
        ImportChatInviteRequest, CheckChatInviteRequest, GetFullChatRequest,
    )
    from telethon.tl.functions.account import UpdateProfileRequest
    from telethon.tl.functions.photos import (
        UploadProfilePhotoRequest, DeletePhotosRequest, GetUserPhotosRequest,
    )
    from telethon.tl.functions.users import GetFullUserRequest
    from telethon.tl.types import ChatInviteAlready, ChannelParticipantsRecent
    from telethon.sessions import StringSession
except ImportError:
    import subprocess
    subprocess.check_call([sys.executable, "-m", "pip", "install",
                           "telethon==1.45.0", "-q"],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    from telethon import TelegramClient
    from telethon.errors import (
        SessionPasswordNeededError, FloodWaitError, ChannelPrivateError,
        ChannelInvalidError, InviteHashExpiredError, InviteHashInvalidError,
        UserAlreadyParticipantError, UserKickedError, PeerFloodError,
        UsernameNotOccupiedError, UsernameInvalidError, ChatForbiddenError,
        InviteRequestSentError, ChannelsTooMuchError, UserDeactivatedError,
        AuthKeyUnregisteredError, SessionRevokedError, SessionExpiredError,
        ChatAdminRequiredError,
        UserNotParticipantError, UserBannedInChannelError,
        PhoneCodeInvalidError, PhoneCodeExpiredError, PasswordHashInvalidError,
    )
    from telethon.tl.functions.channels import (
        JoinChannelRequest, LeaveChannelRequest, GetFullChannelRequest,
        GetParticipantsRequest,
    )
    from telethon.tl.functions.messages import (
        ImportChatInviteRequest, CheckChatInviteRequest, GetFullChatRequest,
    )
    from telethon.tl.functions.account import UpdateProfileRequest
    from telethon.tl.functions.photos import (
        UploadProfilePhotoRequest, DeletePhotosRequest, GetUserPhotosRequest,
    )
    from telethon.tl.functions.users import GetFullUserRequest
    from telethon.tl.types import ChatInviteAlready, ChannelParticipantsRecent
    from telethon.sessions import StringSession

try:
    from tg_storage import STORAGE
except ModuleNotFoundError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from tg_storage import STORAGE


class ColoredFormatter(logging.Formatter):
    COLORS = {
        'DEBUG': '\033[36m', 'INFO': '\033[32m', 'WARNING': '\033[33m',
        'ERROR': '\033[31m', 'CRITICAL': '\033[35m', 'RESET': '\033[0m',
    }

    def format(self, record):
        levelname = record.levelname
        color = self.COLORS.get(levelname, '')
        reset = self.COLORS['RESET']
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        log_message = f"{color}[{timestamp}] [{levelname:8}]{reset} {record.getMessage()}"
        if record.exc_info:
            log_message += f"\n{color}{traceback.format_exc()}{reset}"
        return log_message


LOG_DIR = Path("logs")
LOG_DIR.mkdir(exist_ok=True)
LOG_FILE = LOG_DIR / f"bot_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"

logger = logging.getLogger("JoinCycleBot")
logger.setLevel(logging.DEBUG)
logger.propagate = False

console_handler = logging.StreamHandler()
console_handler.setLevel(logging.INFO)
console_handler.setFormatter(ColoredFormatter())

file_handler = logging.FileHandler(LOG_FILE, encoding="utf-8")
file_handler.setLevel(logging.DEBUG)
file_formatter = logging.Formatter(
    "[%(asctime)s] [%(levelname)s] [%(name)s:%(funcName)s:%(lineno)d] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
file_handler.setFormatter(file_formatter)

logger.addHandler(console_handler)
logger.addHandler(file_handler)


def _env_int(name, default):
    try:
        return int(os.environ.get(name, default))
    except Exception:
        return int(default)


API_ID = _env_int("API_ID", 39579746)
API_HASH = os.environ.get("API_HASH", "fcbba9114e9fea6ebf9306617515a3d6")
BOT_TOKEN = os.environ.get("BOT_TOKEN", "8599288269:AAHKVB4KAy1BphtBIM1umcM4rC0pakWbe4g")
OWNER_ID = _env_int("OWNER_ID", 7314810319)
AUTHORIZED_USERS = set()
DATA_DIR = Path("user_data")
DATA_DIR.mkdir(exist_ok=True)

logger.info("JOIN CYCLE BOT INITIALIZING")
logger.info("Data directory: %s", DATA_DIR.absolute())


def load_api_config():
    """Load API credentials from local file or Telegram storage when present."""
    global API_ID, API_HASH, BOT_TOKEN, OWNER_ID
    config_file = Path("api_config.json")
    if config_file.exists():
        try:
            with open(config_file) as f:
                cfg = json.load(f)
            API_ID = int(cfg.get("api_id", API_ID))
            API_HASH = cfg.get("api_hash", API_HASH)
            BOT_TOKEN = cfg.get("bot_token", BOT_TOKEN)
            OWNER_ID = int(cfg.get("owner_id", OWNER_ID))
        except Exception as e:
            logger.warning("Could not read api_config.json: %s", e)
    try:
        cfg = STORAGE.get_json("config:api")
        if isinstance(cfg, dict) and cfg:
            API_ID = int(cfg.get("api_id", API_ID))
            API_HASH = cfg.get("api_hash", API_HASH)
            BOT_TOKEN = cfg.get("bot_token", BOT_TOKEN)
            OWNER_ID = int(cfg.get("owner_id", OWNER_ID))
    except Exception:
        pass


def apply_api_config(cfg):
    global API_ID, API_HASH, BOT_TOKEN, OWNER_ID
    try:
        API_ID = int(cfg.get("api_id", API_ID))
        API_HASH = cfg.get("api_hash", API_HASH)
        BOT_TOKEN = cfg.get("bot_token", BOT_TOKEN)
        OWNER_ID = int(cfg.get("owner_id", OWNER_ID))
        logger.info("API config applied from Telegram storage")
    except Exception as e:
        logger.warning("apply_api_config failed: %s", e)


load_api_config()

# Pending text-input states (only for flows that need typed input)
(PHONE, OTP, PASSWORD, PROXY_HOST, SET_CHUNK_SIZE, SET_ROUND_GAP,
 SET_JOIN_DELAY, SET_LEAVE_DELAY, SET_LOG_CHANNEL, SET_MAX_RETRIES,
 SEND_LINKS, WAIT_FILE, AUTH_USER_ADD, ACC_NAME, ACC_BIO,
 ACC_PHOTO, FILTER_LINKS, FILTER_FILE, FILTER_MIN) = range(19)

active_tasks: Dict[int, Dict[str, asyncio.Task]] = {}
BOT_START_TIME = datetime.now()


def task_alive(user_id, key):
    t = active_tasks.get(user_id, {}).get(key)
    return t is not None and not t.done()


def any_task_alive(user_id, prefix):
    for key in list(active_tasks.get(user_id, {})):
        if key.startswith(prefix) and task_alive(user_id, key):
            return True
    return False


# ═══════════════════════════════════════════════════════════════════
# JOIN CYCLE STATE & SETTINGS
# ═══════════════════════════════════════════════════════════════════

JOIN_CYCLE_LOG_MODES = ("round_summary", "detailed", "errors_only")
LOG_MODE_LABELS = {
    "round_summary": "Round Summary",
    "detailed": "Detailed",
    "errors_only": "Errors Only",
}
DEFAULT_CHUNK_SIZE = 2
DEFAULT_ROUND_GAP_MINUTES = 5
DEFAULT_JOIN_DELAY = 3
DEFAULT_LEAVE_DELAY = 3
DEFAULT_MAX_RETRIES = 2


def default_join_cycle_state():
    return {
        "round_no": 0,
        "next_group_index": 0,
        "current_chunk": {},
        "last_round_time": "",
        "accounts": [],
        "chunk_size": DEFAULT_CHUNK_SIZE,
        "round_gap_minutes": DEFAULT_ROUND_GAP_MINUTES,
        "account_map": {},
    }


def ensure_join_cycle_state(ud):
    rej = ud.data.setdefault("rej", {})
    st = rej.get("cycle_state")
    if not isinstance(st, dict):
        st = default_join_cycle_state()
    for key, value in default_join_cycle_state().items():
        st.setdefault(key, value)
    if not isinstance(st.get("current_chunk"), dict):
        st["current_chunk"] = {}
    if not isinstance(st.get("account_map"), dict):
        st["account_map"] = {}
    if not isinstance(st.get("accounts"), list):
        st["accounts"] = []
    try:
        st["round_no"] = max(0, int(st.get("round_no", 0) or 0))
    except Exception:
        st["round_no"] = 0
    try:
        st["next_group_index"] = max(0, int(st.get("next_group_index", 0) or 0))
    except Exception:
        st["next_group_index"] = 0
    rej["cycle_state"] = st
    return st


def utc_now_iso(now=None):
    dt = now or datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_utc_iso(value):
    if not value:
        return None
    try:
        text = str(value).strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def remaining_gap_seconds(last_round_time, gap_minutes, now=None):
    last = parse_utc_iso(last_round_time)
    if not last:
        return 0.0
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    elapsed = max(0.0, (now.astimezone(timezone.utc) - last).total_seconds())
    return max(0.0, float(gap_minutes) * 60.0 - elapsed)


def _clamp_setting(value, lo, hi, default):
    try:
        number = int(value)
    except Exception:
        number = default
    return max(lo, min(hi, number))


def rejoin_cycle_settings(rej):
    rej = rej or {}
    st = rej.get("cycle_state") if isinstance(rej.get("cycle_state"), dict) else {}
    chunk = _clamp_setting(rej.get("chunk_size", st.get("chunk_size", DEFAULT_CHUNK_SIZE)),
                           1, 10, DEFAULT_CHUNK_SIZE)
    gap = _clamp_setting(rej.get("round_gap_minutes",
                                 st.get("round_gap_minutes", DEFAULT_ROUND_GAP_MINUTES)),
                         1, 120, DEFAULT_ROUND_GAP_MINUTES)
    join_delay = _clamp_setting(rej.get("join_delay", DEFAULT_JOIN_DELAY),
                                1, 60, DEFAULT_JOIN_DELAY)
    leave_delay = _clamp_setting(rej.get("leave_delay", DEFAULT_LEAVE_DELAY),
                                 1, 60, DEFAULT_LEAVE_DELAY)
    max_retries = _clamp_setting(rej.get("max_retries", DEFAULT_MAX_RETRIES),
                                 0, 5, DEFAULT_MAX_RETRIES)
    mode = rej.get("log_mode")
    if mode not in JOIN_CYCLE_LOG_MODES:
        mode = "round_summary"
    return {
        "chunk_size": chunk,
        "round_gap_minutes": gap,
        "join_delay": join_delay,
        "leave_delay": leave_delay,
        "max_retries": max_retries,
        "log_mode": mode,
        "log_channel_id": rej.get("log_channel_id", ""),
        "notifications": bool(rej.get("notifications", True)),
        "retry_on_flood": bool(rej.get("retry_on_flood", True)),
    }


def rejoin_status(user_id, ud):
    rej = ud.data.get("rej", {}) or {}
    live = task_alive(user_id, "rej") or any_task_alive(user_id, "rej_")
    if live:
        if rej.get("paused"):
            return "pausing" if rej.get("round_in_progress") else "paused"
        if rej.get("running"):
            return "running"
        return "stopping"
    if rej.get("paused"):
        return "paused_idle"
    if rej.get("running"):
        return "interrupted"
    return "stopped"


def rejoin_status_label(user_id, ud):
    return {
        "running": "🟢  RUNNING",
        "paused": "⏸️  PAUSED",
        "pausing": "⏸️  PAUSE PENDING (AFTER ROUND)",
        "stopping": "⏳  STOPPING AFTER ROUND",
        "paused_idle": "⏸️  PAUSED (NOT RUNNING)",
        "interrupted": "🟡  INTERRUPTED",
        "stopped": "🔴  STOPPED",
    }.get(rejoin_status(user_id, ud), "🔴  STOPPED")


def format_duration(seconds):
    """Short readable duration: 45s, 4m 12s, 5m, 1h 05m."""
    try:
        total = max(0, int(seconds or 0))
    except Exception:
        total = 0
    if total <= 0:
        return "now"
    minutes, sec = divmod(total, 60)
    if minutes >= 60:
        hours, minutes = divmod(minutes, 60)
        return "%dh %02dm" % (hours, minutes) if minutes else "%dh" % hours
    if minutes:
        return "%dm %02ds" % (minutes, sec) if sec else "%dm" % minutes
    return "%ds" % sec


def _format_gap_label(gap_minutes):
    try:
        gap = int(gap_minutes)
    except Exception:
        gap = DEFAULT_ROUND_GAP_MINUTES
    return "%d min" % gap if gap != 1 else "1 min"


def rejoin_next_round_seconds(ud, now=None):
    """Seconds left before the next round starts (round-gap timer)."""
    rej = ud.data.get("rej", {}) or {}
    st = ensure_join_cycle_state(ud)
    if int(st.get("round_no", 0) or 0) <= 0 or not st.get("last_round_time"):
        return 0.0
    settings = rejoin_cycle_settings(rej)
    return remaining_gap_seconds(st["last_round_time"],
                                 settings["round_gap_minutes"], now)


def log_channel_display(rej):
    """Never display a channel as configured unless it is verified."""
    lcid = str((rej or {}).get("log_channel_id") or "").strip()
    if not lcid:
        return "Not set"
    if (rej or {}).get("log_channel_ok") is True:
        return "%s (verified)" % lcid
    return "Invalid — verify again"


def log_channel_button_label(rej):
    lcid = str((rej or {}).get("log_channel_id") or "").strip()
    if not lcid:
        return "Not set"
    if (rej or {}).get("log_channel_ok") is True:
        return "%s ✓" % lcid
    return "Invalid — verify again"

# ═══════════════════════════════════════════════════════════════════
# ACCESS CONTROL
# ═══════════════════════════════════════════════════════════════════

def is_authorized(uid: int) -> bool:
    return uid == OWNER_ID or uid in AUTHORIZED_USERS


def load_authorized_users():
    global AUTHORIZED_USERS
    users = set()
    try:
        stored = STORAGE.get_json("config:authorized_users")
        if isinstance(stored, list):
            for value in stored:
                try:
                    users.add(int(value))
                except Exception:
                    pass
    except Exception:
        pass
    auth_file = DATA_DIR / "authorized_users.json"
    if auth_file.exists():
        try:
            with open(auth_file) as f:
                loaded = json.load(f)
            if isinstance(loaded, list):
                for value in loaded:
                    try:
                        users.add(int(value))
                    except Exception:
                        pass
        except Exception:
            pass
    AUTHORIZED_USERS = users


def save_authorized_users():
    payload = sorted(int(x) for x in AUTHORIZED_USERS)
    try:
        with open(DATA_DIR / "authorized_users.json", "w") as f:
            json.dump(payload, f)
    except Exception as e:
        logger.warning("Failed to save authorized users locally: %s", e)
    try:
        STORAGE.put_json("config:authorized_users", payload)
    except Exception as e:
        logger.warning("Failed to save authorized users to storage: %s", e)


load_authorized_users()


# ═══════════════════════════════════════════════════════════════════
# USER DATA
# ═══════════════════════════════════════════════════════════════════

def default_rejoin_data():
    return {
        "approved": [],
        "denied": [],
        "blacklist": [],
        "filter_links": [],
        "filter_meta": {},
        "filter_output": [],
        "filter_min_members": 500,
        "filter_scanned_at": "",
        "filter_scan_stop": False,
        "running": False,
        "paused": False,
        "round_in_progress": False,
        "joined_count": 0,
        "left_count": 0,
        "failed_count": 0,
        "flood_wait_count": 0,
        "chunk_size": DEFAULT_CHUNK_SIZE,
        "round_gap_minutes": DEFAULT_ROUND_GAP_MINUTES,
        "join_delay": DEFAULT_JOIN_DELAY,
        "leave_delay": DEFAULT_LEAVE_DELAY,
        "max_retries": DEFAULT_MAX_RETRIES,
        "log_channel_id": "",
        "log_channel_ok": False,
        "log_mode": "round_summary",
        "notifications": True,
        "retry_on_flood": True,
        "last_error": "",
        "last_heartbeat": "",
        "last_cycle_at": "",
        "last_stop_at": "",
        "cycle_state": default_join_cycle_state(),
    }


def default_proxy_data():
    return {
        "enabled": False,
        "host": "",
        "port": 0,
        "username": "",
        "password": "",
        "type": "socks5",
    }


class UserData:
    def __init__(self, user_id):
        self.user_id = user_id
        self.file_path = DATA_DIR / f"{user_id}_data.json"
        self.data = {
            "acc": {},
            "rej": default_rejoin_data(),
            "proxy": default_proxy_data(),
        }
        self.load()

    def _apply(self, loaded):
        if not isinstance(loaded, dict):
            return
        accs = loaded.get("acc")
        if isinstance(accs, dict):
            clean = {}
            for phone, info in accs.items():
                if isinstance(info, dict):
                    clean[str(phone)] = dict(info)
            self.data["acc"] = clean

        rej_loaded = loaded.get("rej")
        if isinstance(rej_loaded, dict):
            rej = self.data["rej"]
            for key in list(rej.keys()):
                if key not in rej_loaded:
                    continue
                value = rej_loaded[key]
                if key == "cycle_state":
                    if isinstance(value, dict):
                        merged = dict(rej["cycle_state"])
                        merged.update(value)
                        rej["cycle_state"] = merged
                elif key in ("approved", "denied", "blacklist", "excluded_links",
                             "filter_links", "filter_output"):
                    if isinstance(value, list):
                        rej[key] = [str(x) for x in value if str(x).strip()]
                else:
                    rej[key] = value
            # Legacy cleanup: fold every link trapped in the old blacklist /
            # excluded pools back into Approved so nothing stays hidden.
            legacy_pool = []
            for legacy_key in ("blacklist", "excluded_links"):
                legacy_vals = rej.get(legacy_key)
                if not isinstance(legacy_vals, list):
                    legacy_vals = rej_loaded.get(legacy_key)
                if isinstance(legacy_vals, list):
                    legacy_pool.extend(str(x) for x in legacy_vals
                                       if str(x).strip())
            if legacy_pool:
                approved_now = rej.setdefault("approved", [])
                seen_now = set(approved_now)
                for legacy_link in legacy_pool:
                    if legacy_link not in seen_now:
                        seen_now.add(legacy_link)
                        approved_now.append(legacy_link)
            rej["blacklist"] = []
            rej["excluded_links"] = []

        proxy_loaded = loaded.get("proxy")
        if isinstance(proxy_loaded, dict):
            proxy = self.data["proxy"]
            for key in proxy:
                if key in proxy_loaded:
                    proxy[key] = proxy_loaded[key]
            try:
                proxy["port"] = int(proxy.get("port", 0) or 0)
            except Exception:
                proxy["port"] = 0
            proxy["enabled"] = bool(proxy.get("enabled", False))
            proxy["type"] = str(proxy.get("type") or "socks5")
        ensure_join_cycle_state(self)

    def load(self):
        key = "user:%d:data" % self.user_id
        try:
            stored = STORAGE.get_json(key)
        except Exception:
            stored = None
        if isinstance(stored, dict) and stored:
            self._apply(stored)
            return
        if self.file_path.exists():
            try:
                with open(self.file_path) as f:
                    loaded = json.load(f)
                self._apply(loaded)
                try:
                    STORAGE.put_json(key, self.data)
                except Exception:
                    pass
                logger.info("Migrated local data for %s to Telegram storage", self.user_id)
            except Exception as e:
                logger.error("Failed to load user data %s: %s", self.user_id, e)

    def save(self):
        tmp = self.file_path.with_suffix(".tmp")
        try:
            with open(tmp, "w") as f:
                json.dump(self.data, f, separators=(",", ":"),
                          ensure_ascii=False)
            tmp.replace(self.file_path)
        except Exception as e:
            logger.error("Failed to save local cache for %s: %s", self.user_id, e)
            try:
                if tmp.exists():
                    tmp.unlink()
            except Exception:
                pass
        try:
            STORAGE.put_json("user:%d:data" % self.user_id, self.data)
        except Exception as e:
            logger.error("Failed to save user data to storage for %s: %s", self.user_id, e)


USER_DATA_CACHE: Dict[int, UserData] = {}


def get_user_data(user_id) -> UserData:
    if user_id not in USER_DATA_CACHE:
        USER_DATA_CACHE[user_id] = UserData(user_id)
        active_tasks.setdefault(user_id, {})
    return USER_DATA_CACHE[user_id]


# ═══════════════════════════════════════════════════════════════════
# TELEGRAM CLIENT / LINKS / HELPERS
# ═══════════════════════════════════════════════════════════════════

CLIENT_ERRORS: Dict[str, str] = {}


async def get_client(phone, user_data) -> Optional[TelegramClient]:
    accs = user_data.data.get("acc", {})
    if phone not in accs:
        CLIENT_ERRORS[phone] = "account not found in list"
        logger.warning("Phone %s not in accounts", phone)
        return None
    session_str = accs[phone].get("ss", "")
    if not session_str:
        CLIENT_ERRORS[phone] = "no session saved — re-login account"
        logger.error("Account %s has no session", phone)
        return None
    proxy = None
    px = user_data.data.get("proxy", {}) or {}
    if px.get("enabled") and px.get("host"):
        try:
            from telethon import connection
            ptype = {"socks5": connection.Connection.Socks5Type,
                     "http": connection.Connection.HttpType}.get(
                px.get("type", "socks5"), connection.Connection.Socks5Type)
            proxy = (ptype, px["host"], int(px.get("port", 0)),
                     px.get("username", ""), px.get("password", ""))
        except Exception as e:
            logger.warning("Invalid proxy config for %s: %s", phone, e)
            proxy = None
    last_err = "unknown"
    for attempt in range(2):
        client = None
        try:
            client = TelegramClient(StringSession(session_str), API_ID, API_HASH,
                                    proxy=proxy, connection_retries=1,
                                    request_retries=2, timeout=30)
            await asyncio.wait_for(client.connect(), timeout=60)
            if not await asyncio.wait_for(client.is_user_authorized(), timeout=10):
                last_err = "session expired / logged out — re-login account"
                logger.error("Account %s is not authorized", phone)
                accs[phone]["active"] = False
                user_data.save()
                await client.disconnect()
                CLIENT_ERRORS[phone] = last_err
                return None
            CLIENT_ERRORS.pop(phone, None)
            return client
        except asyncio.CancelledError:
            if client:
                try:
                    await client.disconnect()
                except Exception:
                    pass
            raise
        except Exception as e:
            last_err = f"{type(e).__name__}: {str(e)[:120]}"
            logger.error("Failed to get client for %s (try %d/2): %s",
                         phone, attempt + 1, last_err)
            if client:
                try:
                    await client.disconnect()
                except Exception:
                    pass
            if attempt == 0:
                await asyncio.sleep(2)
    CLIENT_ERRORS[phone] = last_err
    return None


def _short_err(exc, limit=120):
    text = str(exc or "").replace("\n", " ").strip()
    if len(text) > limit:
        text = text[:limit] + "…"
    return text


def esc(text):
    return html.escape(str(text if text is not None else ""))


def get_active_phone(ud):
    for phone, info in (ud.data.get("acc") or {}).items():
        if isinstance(info, dict) and info.get("active", True) and info.get("ss"):
            return phone
    return None


def normalize_link(text):
    """Extract clean, joinable Telegram links from arbitrary text.

    Handles pasted text, comma/space separated lists, message links
    (``t.me/name/123``), private message links (``t.me/c/<id>/<msg>`` ->
    ``https://t.me/c/<id>``), invite links, ``@username`` and ``tg://`` URLs.
    Zero-width/BOM characters and HTML entities from copied files are
    cleaned first so a single stray character cannot drop a whole list.
    """
    text = html.unescape(str(text or ""))
    text = re.sub(r"[\u200b-\u200f\u2060\ufeff\x00]", "", text).strip()
    if not text:
        return []
    text = re.sub(r'https?://(?:www\.)?telegram\.(?:me|dog)/', 'https://t.me/', text, flags=re.I)
    text = re.sub(r'(?<![\w.])telegram\.(?:me|dog)/', 't.me/', text, flags=re.I)
    text = re.sub(r'tg://resolve\?domain=([A-Za-z0-9_]+)',
                  r'https://t.me/\1', text, flags=re.I)
    text = re.sub(r'tg://join\?invite=([A-Za-z0-9_-]+)',
                  r'https://t.me/+\1', text, flags=re.I)

    seen = set()
    found = []

    def add_public(username):
        match = re.match(r'[A-Za-z0-9_]+', str(username or "").strip())
        if not match:
            return
        username = match.group(0)
        if not (2 <= len(username) <= 32):
            return
        key = "u:" + username.lower()
        if key in seen:
            return
        seen.add(key)
        found.append("https://t.me/" + username)

    def add_invite(invite_hash):
        match = re.match(r'[A-Za-z0-9_-]+',
                         str(invite_hash or "").strip().lstrip("+"))
        if not match:
            return
        invite_hash = match.group(0)
        key = "i:" + invite_hash
        if key in seen:
            return
        seen.add(key)
        found.append("https://t.me/+" + invite_hash)

    def add_private(channel_id):
        channel_id = str(channel_id or "").strip()
        if not channel_id.isdigit():
            return
        key = "c:" + channel_id
        if key in seen:
            return
        seen.add(key)
        found.append("https://t.me/c/" + channel_id)

    def parse_path(raw_path):
        path = str(raw_path or "").strip()
        path = re.split(r'[?#]', path, maxsplit=1)[0].strip("/")
        parts = [part for part in path.split("/") if part]
        if not parts:
            return
        if parts[0] == "s" and len(parts) > 1:
            parts = parts[1:]
        head = parts[0]
        low = head.lower()
        if low == "joinchat" and len(parts) > 1:
            add_invite(parts[1])
            return
        if head.startswith("+"):
            add_invite(head[1:])
            return
        if low == "c":
            # t.me/c/<id>/<msg> is a private message link. Keep the base
            # t.me/c/<id> link so the file content is never silently dropped;
            # accounts already in that chat can resolve it, others will get
            # a clear per-link failure in the round log instead of "no links".
            if len(parts) > 1:
                add_private(parts[1])
            return
        if low in {
            "share", "iv", "addstickers", "addemoji", "proxy", "socks",
            "login", "setlanguage", "bg", "invoice", "contact", "joinchat",
        }:
            return
        add_public(head)

    for match in re.finditer(
            r"(?:https?://)?(?:t\.me|telegram\.(?:me|dog)|telesco\.pe)/([^\s,;|<>\'\"\]\)]+)",
            text, flags=re.I):
        parse_path(match.group(1))
    for match in re.finditer(r'(?<!\w)@([A-Za-z0-9_]{5,32})(?!\w)', text):
        add_public(match.group(1))
    return found


def decode_link_file(raw_bytes):
    """Decode an uploaded links file regardless of its text encoding.

    Supports UTF-8/UTF-8-BOM, UTF-16 and UTF-32 (common when a list is
    copied/saved on Windows), and falls back to latin-1 for binary-ish
    files so any embedded ``t.me`` text is still found instead of being
    discarded by a strict UTF-8 decode.
    """
    raw = bytes(raw_bytes or b"")
    if not raw:
        return ""
    for bom, encoding in ((b"\xff\xfe\x00\x00", "utf-32"),
                          (b"\x00\x00\xfe\xff", "utf-32"),
                          (b"\xff\xfe", "utf-16"),
                          (b"\xfe\xff", "utf-16")):
        if raw.startswith(bom):
            try:
                return raw.decode(encoding)
            except Exception:
                break
    try:
        return raw.decode("utf-8-sig")
    except Exception:
        return raw.decode("latin-1", errors="ignore")


def _is_text_link_document(document):
    name = (getattr(document, "file_name", "") or "").lower()
    mime = (getattr(document, "mime_type", "") or "").lower()
    return name.endswith(".txt") or mime.startswith("text/")

async def check_link_dead(client, link):
    """Return True only for links that are clearly dead/invalid."""
    try:
        if "t.me/+" in link or "joinchat" in link:
            invite_hash = link.rstrip("/").split("/")[-1].replace("+", "")
            inv = await client(CheckChatInviteRequest(invite_hash))
            return False
        await client.get_entity(link)
        return False
    except (InviteHashExpiredError, InviteHashInvalidError,
            UsernameNotOccupiedError, UsernameInvalidError, ValueError):
        return True
    except Exception:
        # Network error, FloodWait, private-but-valid etc. — do not blacklist.
        return False


def format_duration_short(seconds):
    try:
        total = max(0, int(seconds or 0))
    except Exception:
        total = 0
    if total <= 0:
        return "now"
    minutes, sec = divmod(total, 60)
    if minutes >= 60:
        hours, minutes = divmod(minutes, 60)
        return "%dh %02dm" % (hours, minutes)
    if minutes:
        return "%dm %02ds" % (minutes, sec)
    return "%ds" % sec


def get_uptime():
    delta = datetime.now() - BOT_START_TIME
    hours, remainder = divmod(int(delta.total_seconds()), 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours}h {minutes}m {seconds}s"


def log_activity(user_id, action):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = "[%s] %s" % (ts, action)
    try:
        DATA_DIR.mkdir(exist_ok=True)
        with open(DATA_DIR / f"{user_id}_activity.log", "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception as e:
        logger.error("Failed to write local activity log: %s", e)
    try:
        STORAGE.append_log("logs:%d" % user_id, line)
    except Exception as e:
        logger.error("Failed to buffer activity log: %s", e)


# ═══════════════════════════════════════════════════════════════════
# LOG CHANNEL VALIDATION & LOG FORMATTING
# ═══════════════════════════════════════════════════════════════════

def parse_log_channel(value):
    raw = str(value or "").strip()
    if not raw:
        return None
    low = raw.lower()
    for prefix in ("https://t.me/", "http://t.me/", "https://telegram.me/",
                   "http://telegram.me/", "t.me/", "telegram.me/"):
        if low.startswith(prefix):
            raw = raw[len(prefix):]
            break
    raw = raw.strip().strip("/")
    if not raw or raw.lower().startswith("+") or raw.lower().startswith("joinchat"):
        return None
    if raw.lower().startswith("c/"):
        digits = raw[2:].strip("/")
        if digits.isdigit():
            return int("-100" + digits)
        return None
    if re.fullmatch(r'-?\d+', raw):
        try:
            return int(raw)
        except Exception:
            return None
    if re.fullmatch(r'@?[A-Za-z][A-Za-z0-9_]{3,31}', raw):
        return raw if raw.startswith("@") else "@" + raw
    return None


def _log_chat_id(value):
    if value is None:
        return None
    if isinstance(value, int):
        return value
    return parse_log_channel(value)


async def validate_log_channel(bot, value, test_send=True):
    """Verify the bot can actually post to this channel. Returns (ok, error)."""
    chat_id = _log_chat_id(value)
    if chat_id is None:
        return False, "Invalid channel ID or username"
    if bot is None:
        return False, "bot unavailable"
    get_chat = getattr(bot, "get_chat", None)
    get_member = getattr(bot, "get_chat_member", None)
    get_me = getattr(bot, "get_me", None)
    can_inspect = callable(get_chat) and callable(get_member) and callable(get_me)
    if can_inspect:
        try:
            chat = await get_chat(chat_id=chat_id)
        except Exception as e:
            return False, "Channel not found or bot has no access (%s)" % _short_err(e)
        chat_type = str(getattr(chat, "type", "") or "").lower()
        if chat_type == "private":
            return False, "That is a private chat — use a channel or supergroup"
        try:
            me = await get_me()
            member = await get_member(chat_id=chat_id, user_id=getattr(me, "id", 0))
        except Exception as e:
            return False, "Could not verify bot permissions (%s)" % _short_err(e)
        status = str(getattr(member, "status", "") or "").lower()
        if status in ("left", "kicked"):
            return False, "Bot is not a member of this channel"
        if chat_type == "channel" and status not in ("administrator", "creator"):
            return False, "Bot must be an administrator in this channel"
        if getattr(member, "can_send_messages", True) is False:
            return False, "Bot does not have permission to send messages here"
        if chat_type == "channel" and getattr(member, "can_post_messages", True) is False:
            return False, "Bot does not have permission to post in this channel"
        if test_send:
            try:
                await bot.send_message(
                    chat_id=chat_id,
                    text="✅ Join Cycle log channel verified. Round logs will be sent here.")
            except Exception as e:
                return False, "Test message failed (%s)" % _short_err(e)
        return True, ""
    # Minimal bot/test double: a real send is the only reliable check.
    try:
        await bot.send_message(
            chat_id=chat_id,
            text="✅ Join Cycle log channel verified. Round logs will be sent here.")
        return True, ""
    except Exception as e:
        return False, "Test message failed (%s)" % _short_err(e)


def _split_log_text(text, limit=3800):
    """Split log text into safe Telegram chunks, keeping HTML tags balanced."""
    if len(text) <= limit:
        return [text]
    tag_re = re.compile(r"<(/?)([A-Za-z0-9]+)[^>]*>")

    def update_tags(stack, line):
        tags = list(stack)
        for closing, name in tag_re.findall(line):
            name = name.lower()
            if closing:
                for idx in range(len(tags) - 1, -1, -1):
                    if tags[idx] == name:
                        del tags[idx]
                        break
            else:
                tags.append(name)
        return tags

    def open_tags(stack):
        return "".join("<%s>" % t for t in stack)

    def close_tags(stack):
        return "".join("</%s>" % t for t in reversed(stack))

    chunks = []
    lines = text.split("\n")
    cur_lines = []
    cur_start_stack = []
    raw_len = 0
    stack = []
    for line in lines:
        next_stack = update_tags(stack, line)
        prefix_len = len(open_tags(cur_start_stack)) if cur_lines else 0
        add_len = (1 if cur_lines else 0) + len(line)
        projected = prefix_len + raw_len + add_len + len(close_tags(next_stack))
        if cur_lines and projected > limit:
            chunks.append(open_tags(cur_start_stack)
                          + "\n".join(cur_lines) + close_tags(stack))
            cur_lines = [line]
            cur_start_stack = list(stack)
            raw_len = len(line)
        else:
            cur_lines.append(line)
            raw_len += add_len
        stack = next_stack
    if cur_lines:
        chunks.append(open_tags(cur_start_stack)
                      + "\n".join(cur_lines) + close_tags(stack))
    return [c for c in chunks if c]

async def send_cycle_log(bot, rej, text):
    """Send one round log to the verified channel when Notifications are ON."""
    if not text or not bot:
        return False
    if not rej.get("notifications", True):
        return False
    if rej.get("log_channel_ok") is not True:
        return False
    chat_id = _log_chat_id(rej.get("log_channel_id"))
    if chat_id is None:
        return False
    ok = True
    for part in _split_log_text(text):
        try:
            await bot.send_message(chat_id=chat_id, text=part,
                                   parse_mode=ParseMode.HTML,
                                   disable_web_page_preview=True)
        except Exception as e:
            ok = False
            logger.warning("JoinCycle log send failed: %s", _short_err(e))
    if not ok:
        rej["log_channel_ok"] = False
    return ok


def _account_error_text(kind):
    if kind == "banned":
        return "session invalid — re-login required"
    return "connection failed (temporary)"


def _failure_reason(outcome):
    reason = outcome.get("reason")
    if reason == "flood":
        return "FloodWait %ds (retries exhausted)" % int(outcome.get("seconds", 0) or 0)
    return {
        "forbidden": "chat forbidden — account banned or group restricted",
        "kicked": "account kicked from group",
        "banned": "account banned in group",
        "invalid": "invalid or expired link",
        "private": "private group / no access",
        "limit": "account channel limit reached",
        "session": "session invalid — re-login required",
        "peer_flood": "Telegram anti-spam limit (PeerFlood)",
        "fail": "operation failed",
        "already": "already member",
    }.get(reason, str(reason or "failed"))


def _outcome_detail(outcome, action):
    verb = "joined" if action == "join" else "left"
    kind = outcome.get("outcome")
    if kind == "ok":
        return "✅ %s" % verb
    if kind == "request":
        return "📨 join request sent"
    if kind == "skip":
        return "⏭ skipped — %s" % ("already a member" if action == "join" else "not a member")
    if kind == "warn":
        return "⚠️ FloodWait %ds — %s after retry" % (
            int(outcome.get("seconds", 0) or 0), verb)
    return "❌ %s" % _failure_reason(outcome)


def _count_outcome(outcome, counts, action):
    kind = outcome.get("outcome")
    if kind == "ok":
        counts["join_ok" if action == "join" else "leave_ok"] += 1
    elif kind == "warn":
        counts["warn"] += 1
        counts["join_ok" if action == "join" else "leave_ok"] += 1
    elif kind == "request":
        counts["request"] += 1
    elif kind == "fail":
        counts["fail"] += 1
    elif kind == "skip":
        counts["skip"] += 1


def count_round_results(results):
    counts = {"join_ok": 0, "leave_ok": 0, "warn": 0, "fail": 0,
              "skip": 0, "request": 0}
    for res in results or []:
        if res.get("account_error"):
            counts["fail"] += 1
            continue
        for outcome in res.get("leave") or []:
            _count_outcome(outcome, counts, "leave")
        for outcome in res.get("join") or []:
            _count_outcome(outcome, counts, "join")
    return counts


def _round_header(round_no, suffix=""):
    return ("🔄 <b>Join Cycle — Round #%s</b>%s\n"
            "━━━━━━━━━━━━━━━━━━━━" % (round_no, suffix))


def _round_footer(counts, gap_minutes, show_requests=True):
    footer = ("📊 <b>Result:</b> %d joined • %d left • %d failed • %d flood waits • %d skipped\n"
              "⏳ Round gap: %s" % (
                  counts.get("join_ok", 0), counts.get("leave_ok", 0),
                  counts.get("fail", 0), counts.get("warn", 0),
                  counts.get("skip", 0), _format_gap_label(gap_minutes)))
    if show_requests and counts.get("request"):
        footer += "\n📨 Join requests sent: %d" % counts.get("request", 0)
    return footer


def _account_counts(res):
    counts = {"join_ok": 0, "leave_ok": 0, "warn": 0, "fail": 0,
              "skip": 0, "request": 0}
    for action, key in (("leave", "leave_ok"), ("join", "join_ok")):
        for outcome in res.get(action) or []:
            kind = outcome.get("outcome")
            if kind == "ok" or kind == "warn":
                counts[key] += 1
            if kind == "warn":
                counts["warn"] += 1
            elif kind == "fail":
                counts["fail"] += 1
            elif kind == "skip":
                counts["skip"] += 1
            elif kind == "request":
                counts["request"] += 1
    return counts


def _account_status(res):
    if res.get("account_error") == "banned":
        return "SESSION"
    if res.get("account_error"):
        return "CONNECT"
    c = _account_counts(res)
    if c["fail"]:
        return "FAIL"
    if c["warn"]:
        return "FLOOD"
    if c["request"]:
        return "REQUEST"
    if c["skip"] and not (c["join_ok"] or c["leave_ok"]):
        return "SKIP"
    return "OK"


def _table_header():
    return "%-5s  %4s  %4s  %4s  %4s  %4s  %s" % (
        "ACC", "JOIN", "LEFT", "SKIP", "FAIL", "REQ", "STATUS")


def _table_row(label, counts, status):
    return "%-5s  %4d  %4d  %4d  %4d  %4d  %s" % (
        str(label), int(counts.get("join_ok", 0) or 0),
        int(counts.get("leave_ok", 0) or 0), int(counts.get("skip", 0) or 0),
        int(counts.get("fail", 0) or 0), int(counts.get("request", 0) or 0),
        str(status or ""))


def format_account_line(res):
    c = _account_counts(res) if not res.get("account_error") else {
        "join_ok": 0, "leave_ok": 0, "warn": 0, "fail": 0, "skip": 0, "request": 0}
    return _table_row(res.get("label", "?"), c, _account_status(res))


def _failure_detail_lines(result, limit=20):
    lines = []
    for res in result.get("accounts") or []:
        label = res.get("label", "?")
        if res.get("account_error"):
            lines.append("%-5s  ACCOUNT  %s" % (
                label, _account_error_text(res["account_error"])))
        for action, code in (("leave", "LEAVE"), ("join", "JOIN")):
            for outcome in res.get(action) or []:
                kind = outcome.get("outcome")
                if kind not in ("fail", "warn", "request"):
                    continue
                glabel = outcome.get("glabel", "?")
                if kind == "request":
                    detail = "join request sent"
                elif kind == "warn":
                    detail = "FloodWait %ds — %s after retry" % (
                        int(outcome.get("seconds", 0) or 0),
                        "joined" if action == "join" else "left")
                else:
                    detail = _failure_reason(outcome)
                lines.append("%-5s  %-5s  %-5s  %s" % (
                    label, code, glabel, detail))
                if len(lines) >= limit:
                    lines.append("… more details omitted")
                    return lines
    return lines


def format_round_summary(result):
    lines = [_round_header(result.get("round_no", 0)), "<pre>",
             _table_header(), "─" * 42]
    for res in result.get("accounts") or []:
        lines.append(format_account_line(res))
    counts = result.get("counts") or {}
    lines.append("─" * 42)
    lines.append(_table_row("TOTAL", counts, ""))
    lines.append("</pre>")
    details = _failure_detail_lines(result)
    if details:
        lines += ["", "❌ <b>Failure details</b>", "<pre>"] + details + ["</pre>"]
    lines += ["", _round_footer(counts,
                                result.get("gap_minutes", DEFAULT_ROUND_GAP_MINUTES))]
    return "\n".join(lines)


def format_detailed_round(result):
    counts = result.get("counts") or {}
    lines = [_round_header(result.get("round_no", 0), " (Detailed)"), "<pre>",
             _table_header(), "─" * 42]
    for res in result.get("accounts") or []:
        lines.append(format_account_line(res))
    lines += ["─" * 42, _table_row("TOTAL", counts, ""), "</pre>"]
    for res in result.get("accounts") or []:
        lines += ["", "👤 <b>%s</b>" % res.get("label", "?")]
        if res.get("account_error"):
            lines.append("   ❌ Account: %s" % _account_error_text(res["account_error"]))
            continue
        actions = []
        for action, code in (("leave", "LEAVE"), ("join", "JOIN")):
            for outcome in res.get(action) or []:
                actions.append("%-5s  %-5s  %s" % (
                    code, outcome.get("glabel", "?"),
                    _outcome_detail(outcome, action)))
        if actions:
            lines += ["<pre>"] + actions + ["</pre>"]
        else:
            lines.append("   <i>no actions</i>")
    lines += ["", _round_footer(counts,
                                result.get("gap_minutes", DEFAULT_ROUND_GAP_MINUTES))]
    return "\n".join(lines)


def format_errors_only(result):
    rows = [res for res in result.get("accounts") or []
            if res.get("account_error") or _account_counts(res)["fail"]
            or _account_counts(res)["warn"]]
    if not rows:
        return ""
    counts = result.get("counts") or {}
    lines = [_round_header(result.get("round_no", 0), " (Errors Only)"), "<pre>",
             _table_header(), "─" * 42]
    for res in rows:
        lines.append(format_account_line(res))
    lines.append("</pre>")
    details = _failure_detail_lines({"accounts": rows})
    if details:
        lines += ["", "❌ <b>Failure details</b>", "<pre>"] + details + ["</pre>"]
    lines += ["", _round_footer(counts,
                                result.get("gap_minutes", DEFAULT_ROUND_GAP_MINUTES))]
    return "\n".join(lines)


# ═══════════════════════════════════════════════════════════════════
# JOIN CYCLE ENGINE
# ═══════════════════════════════════════════════════════════════════

class JoinCycleError(Exception):
    pass


def assign_circular_chunks(links, labels, start_index, chunk_size):
    """Assign consecutive circular chunks to each account label."""
    if not links:
        return {}, 0
    n = len(links)
    cursor = int(start_index or 0) % n
    size = max(1, int(chunk_size or 1))
    chunks = {}
    for label in labels:
        chunks[label] = [links[(cursor + j) % n] for j in range(size)]
        cursor = (cursor + size) % n
    return chunks, cursor


class JoinCycleEngine:
    def __init__(self, user_id, ud, bot=None, client_factory=None, sleeper=None,
                 now_fn=None):
        self.user_id = user_id
        self.ud = ud
        self.rej = ud.data.setdefault("rej", {})
        self.bot = bot
        self.client_factory = client_factory or get_client
        self.sleeper = sleeper or asyncio.sleep
        self.now_fn = now_fn or (lambda: datetime.now(timezone.utc))
        ensure_join_cycle_state(ud)

    def _now(self):
        dt = self.now_fn()
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)

    def _active_accounts(self):
        accs = self.ud.data.get("acc", {}) or {}
        return [phone for phone, info in accs.items()
                if isinstance(info, dict) and info.get("active", True)]

    def _resolve_labels(self, st, active_phones):
        amap = st.setdefault("account_map", {})
        if not amap and st.get("accounts"):
            for label, phone in zip(st.get("accounts") or [], active_phones):
                if isinstance(label, str) and phone not in amap.values():
                    amap[label] = phone
        phone_to_label = {}
        used = set()
        for label, phone in list(amap.items()):
            if phone in active_phones and label not in used:
                phone_to_label[phone] = label
                used.add(label)
        n = 1
        for phone in active_phones:
            if phone in phone_to_label:
                continue
            while ("A%d" % n) in used or ("A%d" % n) in amap:
                n += 1
            label = "A%d" % n
            used.add(label)
            phone_to_label[phone] = label
            amap[label] = phone
            n += 1
        for phone, label in phone_to_label.items():
            amap[label] = phone
        st["account_map"] = amap
        return phone_to_label

    def _classify_join_exception(self, e):
        if isinstance(e, UserAlreadyParticipantError):
            return "skip"
        if isinstance(e, InviteRequestSentError):
            return "request"
        if isinstance(e, UserKickedError):
            return "kicked"
        if isinstance(e, UserBannedInChannelError):
            return "banned"
        if isinstance(e, ChatForbiddenError):
            return "forbidden"
        if isinstance(e, (UserDeactivatedError, AuthKeyUnregisteredError,
                          SessionRevokedError, SessionExpiredError)):
            return "session"
        if isinstance(e, ChannelsTooMuchError):
            return "limit"
        if isinstance(e, (InviteHashExpiredError, InviteHashInvalidError,
                          UsernameInvalidError, UsernameNotOccupiedError,
                          ChannelInvalidError, ValueError)):
            return "invalid"
        if isinstance(e, (ChannelPrivateError, ChatAdminRequiredError)):
            return "private"
        if isinstance(e, PeerFloodError):
            return "peer_flood"
        return "fail"

    async def _do_join_once(self, client, link):
        if "t.me/+" in link or "joinchat" in link:
            invite_hash = link.rstrip("/").split("/")[-1].replace("+", "")
            try:
                await client(ImportChatInviteRequest(invite_hash))
                return "ok"
            except UserAlreadyParticipantError:
                return "skip"
        entity = await client.get_entity(link)
        try:
            await client(JoinChannelRequest(entity))
            return "ok"
        except UserAlreadyParticipantError:
            return "skip"

    async def _do_leave_once(self, client, link):
        if "t.me/+" in link or "joinchat" in link:
            invite_hash = link.rstrip("/").split("/")[-1].replace("+", "")
            try:
                inv = await client(CheckChatInviteRequest(invite_hash))
            except FloodWaitError:
                raise
            except (InviteHashExpiredError, InviteHashInvalidError, ValueError,
                    ChannelPrivateError, ChannelInvalidError):
                return "skip"
            if isinstance(inv, ChatInviteAlready):
                chat = inv.chat
                try:
                    await client(LeaveChannelRequest(chat))
                    return "ok"
                except FloodWaitError:
                    raise
                except (UserNotParticipantError, UserKickedError,
                        UserBannedInChannelError, ChatForbiddenError):
                    return "skip"
            return "skip"
        try:
            entity = await client.get_entity(link)
        except FloodWaitError:
            raise
        except (ChannelPrivateError, ChannelInvalidError, ValueError,
                InviteHashExpiredError, InviteHashInvalidError,
                UsernameInvalidError, UsernameNotOccupiedError):
            return "skip"
        try:
            await client(LeaveChannelRequest(entity))
            return "ok"
        except FloodWaitError:
            raise
        except (UserNotParticipantError, UserKickedError,
                UserBannedInChannelError, ChatForbiddenError):
            return "skip"

    async def _run_with_flood_retry(self, action, client, link, settings):
        retries = settings["max_retries"] if settings["retry_on_flood"] else 0
        attempts = 0
        last_wait = 0
        total_wait = 0
        while True:
            try:
                if action == "join":
                    status = await self._do_join_once(client, link)
                else:
                    status = await self._do_leave_once(client, link)
                if status == "skip":
                    return {"outcome": "skip",
                            "reason": "already" if action == "join" else "not_member"}
                if status == "request":
                    return {"outcome": "request"}
                if attempts:
                    return {"outcome": "warn", "seconds": last_wait,
                            "attempts": attempts, "total_wait": total_wait}
                return {"outcome": "ok"}
            except asyncio.CancelledError:
                raise
            except FloodWaitError as e:
                secs = int(getattr(e, "seconds", 0) or 0)
                if settings["retry_on_flood"] and attempts < retries:
                    attempts += 1
                    last_wait = secs
                    total_wait += secs
                    await self.sleeper(secs)
                    continue
                return {"outcome": "fail", "reason": "flood", "seconds": secs,
                        "attempts": attempts, "total_wait": total_wait}
            except Exception as e:
                reason = (self._classify_join_exception(e)
                          if action == "join" else "fail")
                if reason == "skip":
                    return {"outcome": "skip",
                            "reason": "already" if action == "join" else "not_member"}
                if reason == "request":
                    return {"outcome": "request"}
                return {"outcome": "fail", "reason": reason}

    async def _disconnect(self, client):
        try:
            disc = getattr(client, "disconnect", None)
            if disc:
                await disc()
        except Exception:
            pass

    def _account_error_kind(self, phone):
        """banned/invalid session (needs re-login) vs temporary connect failure."""
        acc = (self.ud.data.get("acc") or {}).get(phone) or {}
        if not isinstance(acc, dict) or not acc.get("ss"):
            return "banned"
        if acc.get("active") is False:
            return "banned"
        err = str(CLIENT_ERRORS.get(phone, "") or "").lower()
        for token in ("session", "authorized", "logged out", "not found",
                      "no session", "expired", "banned"):
            if token in err:
                return "banned"
        return "connect"

    async def _run_account(self, label, phone, old_chunk, new_chunk,
                           settings, link_labels):
        res = {"label": label, "phone": phone, "leave": [], "join": [],
               "account_error": ""}
        client = None
        try:
            client = await self.client_factory(phone, self.ud)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning("JoinCycle connect error for %s: %s", label, e)
            client = None
        if not client:
            res["account_error"] = self._account_error_kind(phone)
            return res
        try:
            for i, link in enumerate(old_chunk):
                glabel = link_labels.get(link, str(link)[-12:])
                try:
                    outcome = await self._run_with_flood_retry(
                        "leave", client, link, settings)
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    reason = self._classify_join_exception(e)
                    outcome = {"outcome": "fail",
                               "reason": reason if reason != "skip" else "fail"}
                outcome["glabel"] = glabel
                outcome["link"] = link
                res["leave"].append(outcome)
                if i < len(old_chunk) - 1:
                    await self.sleeper(settings["leave_delay"])
            for i, link in enumerate(new_chunk):
                glabel = link_labels.get(link, str(link)[-12:])
                try:
                    outcome = await self._run_with_flood_retry(
                        "join", client, link, settings)
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    reason = self._classify_join_exception(e)
                    outcome = {"outcome": "fail",
                               "reason": reason if reason != "skip" else "fail"}
                outcome["glabel"] = glabel
                outcome["link"] = link
                res["join"].append(outcome)
                if i < len(new_chunk) - 1:
                    await self.sleeper(settings["join_delay"])
        finally:
            await self._disconnect(client)
        return res

    async def _run_stale_cleanup(self, label, phone, old_chunk, settings, link_labels):
        res = {"label": label, "phone": phone, "leave": [], "join": [],
               "account_error": "", "stale": True}
        try:
            client = await self.client_factory(phone, self.ud)
        except asyncio.CancelledError:
            raise
        except Exception:
            client = None
        if not client:
            return None
        try:
            for i, link in enumerate(old_chunk):
                glabel = link_labels.get(link, str(link)[-12:])
                try:
                    outcome = await self._run_with_flood_retry(
                        "leave", client, link, settings)
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    reason = self._classify_join_exception(e)
                    outcome = {"outcome": "fail",
                               "reason": reason if reason != "skip" else "fail"}
                outcome["glabel"] = glabel
                outcome["link"] = link
                res["leave"].append(outcome)
                if i < len(old_chunk) - 1:
                    await self.sleeper(settings["leave_delay"])
        finally:
            await self._disconnect(client)
        return res

    async def _notify_account_errors(self, results):
        if not self.bot or not self.rej.get("notifications", True):
            return
        for res in results:
            if res.get("account_error") != "banned" or not res.get("phone"):
                continue
            phone = res["phone"]
            try:
                await self.bot.send_message(
                    chat_id=self.user_id,
                    text=("🔐 <b>Re-login Required</b>\n"
                          "Account <b>%s</b> (<code>%s</code>) could not connect.\n"
                          "Reason: session invalid or banned.\n"
                          "Open Accounts → Re-login to sign in again."
                          % (esc(res["label"]), esc(phone))),
                    parse_mode=ParseMode.HTML,
                    reply_markup=InlineKeyboardMarkup([[
                        InlineKeyboardButton("🔁 Re-login",
                                             callback_data="relogin_acc_%s" % phone)
                    ]]))
            except Exception as e:
                logger.debug("JoinCycle relogin notify failed: %s", e)

    async def execute_round(self):
        st = ensure_join_cycle_state(self.ud)
        settings = rejoin_cycle_settings(self.rej)
        links = [str(x) for x in (self.rej.get("approved") or [])]
        if not links:
            raise JoinCycleError("No approved groups")
        active_phones = self._active_accounts()
        if not active_phones:
            raise JoinCycleError("No active accounts")
        phone_to_label = self._resolve_labels(st, active_phones)
        active_labels = [phone_to_label[p] for p in active_phones]
        prev_chunks = {str(k): list(v) for k, v in
                       (st.get("current_chunk") or {}).items()
                       if isinstance(v, list)}
        round_no = int(st.get("round_no", 0) or 0) + 1
        chunk_size = settings["chunk_size"]
        start_idx = int(st.get("next_group_index", 0) or 0) % len(links)
        new_chunks, new_next_index = assign_circular_chunks(
            links, active_labels, start_idx, chunk_size)

        link_labels = {link: "G%d" % (i + 1) for i, link in enumerate(links)}
        extra = len(links) + 1
        for chunk in list(prev_chunks.values()):
            for link in chunk:
                if link not in link_labels:
                    link_labels[link] = "G%d" % extra
                    extra += 1

        active_label_set = set(active_labels)
        stale_labels = [label for label in prev_chunks
                        if label not in active_label_set]
        tasks = []
        for phone in active_phones:
            label = phone_to_label[phone]
            tasks.append(self._run_account(
                label, phone, prev_chunks.get(label, []), new_chunks.get(label, []),
                settings, link_labels))
        amap = st.get("account_map") or {}
        for label in stale_labels:
            old_chunk = prev_chunks.get(label, [])
            phone = amap.get(label)
            accs = self.ud.data.get("acc", {}) or {}
            if not old_chunk or not phone or phone not in accs:
                continue
            if not (accs.get(phone) or {}).get("ss"):
                continue
            tasks.append(self._run_stale_cleanup(
                label, phone, old_chunk, settings, link_labels))

        batch = await asyncio.gather(*tasks, return_exceptions=True)
        results = []
        for item in batch:
            if isinstance(item, asyncio.CancelledError):
                raise item
            if isinstance(item, Exception):
                logger.error("JoinCycle round task error: %s", item)
                continue
            if item:
                results.append(item)

        failed_labels = {r["label"] for r in results
                         if r.get("account_error") and not r.get("stale")}
        auth_failed_labels = {r["label"] for r in results
                              if r.get("account_error") == "banned"
                              and not r.get("stale")}
        transient_labels = failed_labels - auth_failed_labels
        for label in transient_labels:
            new_chunks[label] = list(prev_chunks.get(label, []))
        for label in auth_failed_labels:
            new_chunks.pop(label, None)
            if label in active_labels:
                active_labels = [x for x in active_labels if x != label]

        now = self._now()
        st["round_no"] = round_no
        st["next_group_index"] = new_next_index
        st["current_chunk"] = new_chunks
        st["accounts"] = active_labels
        st["chunk_size"] = chunk_size
        st["round_gap_minutes"] = settings["round_gap_minutes"]
        st["last_round_time"] = utc_now_iso(now)
        amap = st.get("account_map") or {}
        for label in stale_labels:
            amap.pop(label, None)
        for label in auth_failed_labels:
            amap.pop(label, None)
        st["account_map"] = amap

        counts = count_round_results(results)
        self.rej["joined_count"] = int(self.rej.get("joined_count", 0) or 0) + counts["join_ok"]
        self.rej["left_count"] = int(self.rej.get("left_count", 0) or 0) + counts["leave_ok"]
        self.rej["failed_count"] = int(self.rej.get("failed_count", 0) or 0) + counts["fail"]
        self.rej["flood_wait_count"] = int(self.rej.get("flood_wait_count", 0) or 0) + counts["warn"]
        self.rej["last_cycle_at"] = utc_now_iso(now)
        self.rej["last_heartbeat"] = now.strftime("%H:%M:%S")
        self.rej["last_error"] = ""
        for res in results:
            if res.get("account_error") == "banned" and res.get("phone"):
                phone = res["phone"]
                if phone in self.ud.data.get("acc", {}):
                    self.ud.data["acc"][phone]["active"] = False
        self.ud.save()

        round_result = {
            "round_no": round_no,
            "gap_minutes": settings["round_gap_minutes"],
            "accounts": results,
            "counts": counts,
            "next_group_index": new_next_index,
            "current_chunk": new_chunks,
            "chunk_size": chunk_size,
        }
        log_activity(
            self.user_id,
            "Round #%d finished — %d joined, %d left, %d failed"
            % (round_no, counts["join_ok"], counts["leave_ok"], counts["fail"]))
        await self._notify_account_errors(results)

        mode = settings["log_mode"]
        if mode == "round_summary":
            log_text = format_round_summary(round_result)
        elif mode == "detailed":
            log_text = format_detailed_round(round_result)
        else:
            log_text = format_errors_only(round_result)
        if log_text and self.bot and self.rej.get("notifications", True) \
                and self.rej.get("log_channel_ok") is True \
                and _log_chat_id(self.rej.get("log_channel_id")) is not None:
            sent = await send_cycle_log(self.bot, self.rej, log_text)
            if not sent:
                log_activity(self.user_id,
                             "Round #%d log could not be sent — log channel needs verification"
                             % round_no)
                self.ud.save()
        return round_result

    async def run_forever(self):
        self.rej["round_in_progress"] = False
        while self.rej.get("running"):
            if self.rej.get("paused"):
                await self.sleeper(0.5)
                self.rej["last_heartbeat"] = datetime.now().strftime("%H:%M:%S")
                continue
            # Preflight before waiting the gap: stop immediately if impossible.
            if not self.rej.get("approved"):
                self.rej["last_error"] = "No approved groups"
                self.rej["running"] = False
                self.ud.save()
                break
            if not self._active_accounts():
                self.rej["last_error"] = "No active accounts"
                self.rej["running"] = False
                self.ud.save()
                break
            st = ensure_join_cycle_state(self.ud)
            settings = rejoin_cycle_settings(self.rej)
            if int(st.get("round_no", 0) or 0) > 0 and st.get("last_round_time"):
                rem = remaining_gap_seconds(
                    st["last_round_time"], settings["round_gap_minutes"], self._now())
                while rem > 0:
                    if not self.rej.get("running"):
                        break
                    if self.rej.get("paused"):
                        break
                    step = min(rem, 1.0)
                    await self.sleeper(step)
                    self.rej["last_heartbeat"] = datetime.now().strftime("%H:%M:%S")
                    rem = remaining_gap_seconds(
                        st["last_round_time"], settings["round_gap_minutes"], self._now())
                if not self.rej.get("running"):
                    break
                if self.rej.get("paused"):
                    continue
            if not self.rej.get("approved"):
                self.rej["last_error"] = "No approved groups"
                self.rej["running"] = False
                self.ud.save()
                break
            if not self._active_accounts():
                self.rej["last_error"] = "No active accounts"
                self.rej["running"] = False
                self.ud.save()
                break
            try:
                self.rej["round_in_progress"] = True
                self.ud.save()
                await self.execute_round()
            except asyncio.CancelledError:
                raise
            except JoinCycleError as e:
                self.rej["last_error"] = str(e)
                self.rej["running"] = False
                self.ud.save()
                break
            except Exception as e:
                self.rej["last_error"] = "%s: %s" % (type(e).__name__, str(e)[:140])
                self.rej["last_heartbeat"] = datetime.now().strftime("%H:%M:%S")
                self.ud.save()
                log_activity(self.user_id, "Cycle error: %s" % self.rej["last_error"])
                await self.sleeper(5)
            finally:
                self.rej["round_in_progress"] = False
                try:
                    self.ud.save()
                except Exception:
                    pass


async def rejoin_cycle_task(user_id, bot):
    ud = get_user_data(user_id)
    rej = ud.data["rej"]
    engine = JoinCycleEngine(user_id, ud, bot)
    cancelled = False
    try:
        rej["round_in_progress"] = False
        rej["last_heartbeat"] = datetime.now().strftime("%H:%M:%S")
        ud.save()
        await engine.run_forever()
    except asyncio.CancelledError:
        cancelled = True
    except Exception as e:
        logger.error("rejoin_cycle_task crash: %s", e)
        rej["last_error"] = "%s: %s" % (type(e).__name__, str(e)[:140])
        rej["last_heartbeat"] = datetime.now().strftime("%H:%M:%S")
        ud.save()
    finally:
        try:
            rej["last_stop_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            rej["round_in_progress"] = False
            if not cancelled:
                rej["running"] = False
                rej["paused"] = False
            ud.save()
        except Exception:
            pass
        if user_id in active_tasks:
            if active_tasks[user_id].get("rej") is asyncio.current_task():
                active_tasks[user_id].pop("rej", None)


async def start_rejoin_cycle(user_id, ud, bot, require_log_channel=True):
    rej = ud.data.setdefault("rej", {})
    ensure_join_cycle_state(ud)
    active = [p for p, info in (ud.data.get("acc") or {}).items()
              if isinstance(info, dict) and info.get("active", True)]
    if not active:
        return False, "No active accounts. Add and enable an account first."
    if not rej.get("approved"):
        return False, "No approved group links. Add and approve links first."
    if require_log_channel:
        lcid = str(rej.get("log_channel_id", "") or "").strip()
        if not lcid:
            return False, ("Log channel is not set. Open Join Cycle → Log Settings "
                           "to configure and verify a channel.")
        ok, err = await validate_log_channel(bot, lcid, test_send=False)
        if not ok:
            rej["log_channel_ok"] = False
            ud.save()
            return False, "Log channel check failed: %s" % err
        rej["log_channel_ok"] = True
        ud.save()
    if task_alive(user_id, "rej"):
        was_paused = bool(rej.get("paused"))
        rej["running"] = True
        rej["paused"] = False
        rej["last_error"] = ""
        ud.save()
        return True, ("resumed" if was_paused else "started")
    rej["running"] = True
    rej["paused"] = False
    rej["last_error"] = ""
    ud.save()
    active_tasks.setdefault(user_id, {})
    active_tasks[user_id]["rej"] = asyncio.create_task(rejoin_cycle_task(user_id, bot))
    return True, "started"

# ═══════════════════════════════════════════════════════════════════
# MENUS & SCREEN RENDERING
# ═══════════════════════════════════════════════════════════════════

def _fmt_time(value):
    dt = parse_utc_iso(value)
    if not dt:
        return "—"
    return dt.strftime("%Y-%m-%d %H:%M UTC")


def _next_round_text(user_id, ud):
    status = rejoin_status(user_id, ud)
    rej = ud.data.get("rej", {}) or {}
    if status == "running":
        if rej.get("round_in_progress"):
            return "current round in progress"
        secs = rejoin_next_round_seconds(ud)
        if secs > 0:
            return "in %s" % format_duration(secs)
        return "ready"
    if status == "pausing":
        return "after current round (pause pending)"
    if status in ("paused", "paused_idle"):
        return "paused"
    if status == "stopping":
        return "stopping after current round"
    return "—"


def _active_total_accounts(ud):
    accs = ud.data.get("acc") or {}
    active = sum(1 for info in accs.values()
                 if isinstance(info, dict) and info.get("active", True))
    return active, len(accs)


def _proxy_status_text(proxy):
    proxy = proxy or {}
    if not proxy.get("enabled"):
        return "OFF"
    auth = " (with auth)" if proxy.get("username") else ""
    return "ON — %s %s:%s%s" % (
        str(proxy.get("type") or "socks5").upper(),
        proxy.get("host", "?"), proxy.get("port", "?"), auth)


def main_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📊  Dashboard", callback_data="menu_dashboard"),
         InlineKeyboardButton("👤  Accounts", callback_data="menu_accounts")],
        [InlineKeyboardButton("🔄  Join Cycle", callback_data="menu_rejoin"),
         InlineKeyboardButton("📜  Activity Logs", callback_data="menu_logs")],
        [InlineKeyboardButton("🔎  Link Filter", callback_data="menu_linkfilter"),
         InlineKeyboardButton("⚙️  Settings", callback_data="menu_settings")],
        [InlineKeyboardButton("❓  Help", callback_data="menu_help")],
    ])


def render_home_text(ud):
    active, total = _active_total_accounts(ud)
    rej = ud.data.get("rej", {}) or {}
    return (
        "🔄  <b>JOIN CYCLE BOT</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        "👤  Accounts: <b>%d</b> active / %d total\n"
        "🔄  Join Cycle: <b>%s</b>\n"
        "📋  Approved links: <b>%d</b>\n"
        "📢  Log channel: <b>%s</b>\n\n"
        "Choose an option below."
        % (active, total, esc(rejoin_status_label(ud.user_id, ud)),
           len(rej.get("approved") or []),
           esc(log_channel_display(rej)))
    )


def dashboard_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔄  Refresh", callback_data="menu_dashboard"),
         InlineKeyboardButton("🔄  Join Cycle", callback_data="menu_rejoin")],
        [InlineKeyboardButton("👤  Accounts", callback_data="menu_accounts"),
         InlineKeyboardButton("📜  Activity Logs", callback_data="menu_logs")],
        [InlineKeyboardButton("🔙  Back", callback_data="back_main")],
    ])


def render_dashboard_text(ud):
    rej = ud.data.get("rej", {}) or {}
    st = ensure_join_cycle_state(ud)
    settings = rejoin_cycle_settings(rej)
    active, total = _active_total_accounts(ud)
    per_round = active * settings["chunk_size"]
    mode_label = LOG_MODE_LABELS.get(settings["log_mode"], settings["log_mode"])
    status_label = rejoin_status_label(ud.user_id, ud)
    next_txt = _next_round_text(ud.user_id, ud)
    lines = [
        "📊  <b>DASHBOARD</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        "",
        "👤  <b>Accounts</b> — %d active / %d total" % (active, total),
        "",
        "🔄  <b>Join Cycle</b> — %s" % esc(status_label),
        "     Round: #%s  •  Next index: %s" % (
            st.get("round_no", 0), st.get("next_group_index", 0)),
        "     Approved links: %d  •  Chunk size: %d  •  Groups/round: up to %d"
        % (len(rej.get("approved") or []), settings["chunk_size"], per_round),
        "     Round gap: %s  •  Next round: %s" % (
            _format_gap_label(settings["round_gap_minutes"]), esc(next_txt)),
        "     Totals: %d joined • %d left • %d failed • %d flood waits" % (
            int(rej.get("joined_count", 0) or 0),
            int(rej.get("left_count", 0) or 0),
            int(rej.get("failed_count", 0) or 0),
            int(rej.get("flood_wait_count", 0) or 0)),
        "",
        "📢  Log channel: %s" % esc(log_channel_display(rej)),
        "📝  Log mode: %s  •  🔔 Notifications: %s" % (
            mode_label, "ON" if settings["notifications"] else "OFF"),
        "🕒  Last round: %s" % _fmt_time(st.get("last_round_time")),
    ]
    if rej.get("last_error"):
        lines.append("⚠️  Last error: <code>%s</code>" % esc(str(rej["last_error"])[:180]))
    lines += ["", "⏱️  Uptime: %s" % get_uptime()]
    return "\n".join(lines)


def accounts_menu(ud):
    rows = [[InlineKeyboardButton("➕  Add Account", callback_data="add_account")]]
    for phone, info in (ud.data.get("acc") or {}).items():
        if not isinstance(info, dict):
            continue
        active = info.get("active", True)
        icon = "🟢" if active else "🔴"
        state = "ON" if active else "OFF"
        rows.append([
            InlineKeyboardButton("%s %s — %s" % (icon, phone, state),
                                 callback_data="toggle_acc_%s" % phone),
            InlineKeyboardButton("🗑  Remove", callback_data="rem_acc_%s" % phone),
        ])
        if not active:
            rows.append([InlineKeyboardButton("🔁  Re-login %s" % phone,
                                              callback_data="relogin_acc_%s" % phone)])
        rows.append([InlineKeyboardButton("⚙️  Manage %s" % phone,
                                          callback_data="accm_%s" % phone)])
    rows.append([InlineKeyboardButton("🔙  Back", callback_data="back_main")])
    return InlineKeyboardMarkup(rows)


def _account_label(ud, phone):
    amap = ((ud.data.get("rej") or {}).get("cycle_state") or {}).get("account_map") or {}
    for label, mapped in amap.items():
        if mapped == phone:
            return label
    return "—"


def render_account_manage_text(ud, phone, notice=None):
    info = (ud.data.get("acc") or {}).get(phone) or {}
    active = bool(info.get("active", True))
    lines = ["⚙️  <b>MANAGE ACCOUNT</b>", "━━━━━━━━━━━━━━━━━━━━", ""]
    if notice:
        lines += [notice, ""]
    lines += [
        "📱  Phone: <code>%s</code>" % esc(phone),
        "🏷️  Label: <b>%s</b>  •  Status: <b>%s</b>"
        % (esc(_account_label(ud, phone)), "ON" if active else "OFF"),
        "👤  Name: %s" % esc(info.get("name") or "—"),
        "🔗  Username: %s" % (esc("@" + info["username"]) if info.get("username") else "—"),
        "📝  Bio: %s" % esc(info.get("bio") or "—"),
        "🖼️  Profile photo: <b>%s</b>"
        % ("set" if info.get("has_photo") else "not set / not fetched"),
        "",
        "• Name / Bio / DP changes apply on Telegram through this account's "
        "own session (MTProto), not through the bot token.",
        "• Use <b>Refresh Profile</b> to pull the current name, username "
        "and bio from Telegram.",
    ]
    return "\n".join(lines)


def account_manage_menu(phone):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("✏️  Set Name", callback_data="accname_%s" % phone),
         InlineKeyboardButton("📝  Set Bio", callback_data="accbio_%s" % phone)],
        [InlineKeyboardButton("🖼️  Set DP (send photo)", callback_data="accphoto_%s" % phone),
         InlineKeyboardButton("❌  Remove DP", callback_data="accdeldp_%s" % phone)],
        [InlineKeyboardButton("🔄  Refresh Profile", callback_data="accrefresh_%s" % phone),
         InlineKeyboardButton("🔁  Re-login", callback_data="relogin_acc_%s" % phone)],
        [InlineKeyboardButton("🔙  Back to Accounts", callback_data="menu_accounts")],
    ])


async def _run_with_account(phone, ud, action):
    client = await get_client(phone, ud)
    if not client:
        raise RuntimeError("account session invalid — re-login this account first")
    try:
        return await action(client)
    finally:
        try:
            disc = getattr(client, "disconnect", None)
            if callable(disc):
                res = disc()
                if hasattr(res, "__await__"):
                    await res
        except Exception:
            pass


async def _refresh_account_profile(phone, ud):
    info = (ud.data.get("acc") or {}).get(phone)
    if not isinstance(info, dict):
        raise RuntimeError("account not found")

    async def _do(client):
        me = await client.get_me()
        name = ("%s %s" % (getattr(me, "first_name", "") or "",
                           getattr(me, "last_name", "") or "")).strip()
        if name:
            info["name"] = name
        if getattr(me, "username", None):
            info["username"] = me.username
        info["has_photo"] = bool(getattr(me, "photo", None))
        try:
            full = await client(GetFullUserRequest(me))
            info["bio"] = getattr(getattr(full, "full_user", None),
                                  "about", "") or ""
        except Exception:
            pass
        return me

    await _run_with_account(phone, ud, _do)
    ud.save()
    return info


def render_accounts_text(ud):
    active, total = _active_total_accounts(ud)
    return (
        "👤  <b>ACCOUNTS</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        "Active: <b>%d</b> / %d total\n\n"
        "• Tap an account button to toggle it ON/OFF for Join Cycle.\n"
        "• Disabled accounts are skipped and their joined groups are cleaned up.\n"
        "• If a session becomes invalid, use <b>Re-login</b>.\n"
        "• Tap <b>Manage</b> on an account to change its name, bio or DP, "
        "or remove its DP — applied on Telegram via that account."
        % (active, total)
    )


def render_rejoin_text(ud, notice=None):
    rej = ud.data.get("rej", {}) or {}
    st = ensure_join_cycle_state(ud)
    settings = rejoin_cycle_settings(rej)
    active, total = _active_total_accounts(ud)
    status_label = rejoin_status_label(ud.user_id, ud)
    mode_label = LOG_MODE_LABELS.get(settings["log_mode"], settings["log_mode"])
    lines = ["🔄  <b>JOIN CYCLE</b>", "━━━━━━━━━━━━━━━━━━━━", ""]
    if notice:
        lines += [notice, ""]
    lines += [
        "Status: <b>%s</b>" % esc(status_label),
        "👥  Accounts: <b>%d</b> active / %d total" % (active, total),
        "📋  Approved links: <b>%d</b>  •  🧩  Chunk size: <b>%d</b>"
        % (len(rej.get("approved") or []), settings["chunk_size"]),
        "🔁  Round: <b>#%d</b>  •  📍  Next index: <b>%d</b>"
        % (int(st.get("round_no", 0) or 0), int(st.get("next_group_index", 0) or 0)),
        "⏱️  Round gap: <b>%s</b>  •  Next round: <b>%s</b>"
        % (_format_gap_label(settings["round_gap_minutes"]),
           esc(_next_round_text(ud.user_id, ud))),
        "✅  Joined: %d  •  ↩️  Left: %d  •  ❌  Failed: %d  •  🌊  Flood waits: %d"
        % (int(rej.get("joined_count", 0) or 0), int(rej.get("left_count", 0) or 0),
           int(rej.get("failed_count", 0) or 0), int(rej.get("flood_wait_count", 0) or 0)),
        "📢  Log channel: <b>%s</b>" % esc(log_channel_display(rej)),
        "📝  Log mode: <b>%s</b>  •  🔔  Notifications: <b>%s</b>"
        % (mode_label, "ON" if settings["notifications"] else "OFF"),
        "🕒  Last round: %s" % _fmt_time(st.get("last_round_time")),
    ]
    if rej.get("last_error"):
        lines.append("⚠️  Last error: <code>%s</code>" % esc(str(rej["last_error"])[:180]))
    return "\n".join(lines)


def rejoin_menu(ud):
    status = rejoin_status(ud.user_id, ud)
    rej = ud.data.get("rej", {}) or {}
    rows = []
    refresh = InlineKeyboardButton("🔄  Refresh", callback_data="rejoin_refresh")
    if status == "stopped":
        rows.append([InlineKeyboardButton("▶️  START", callback_data="rejoin_start"), refresh])
    elif status == "interrupted":
        rows.append([InlineKeyboardButton("▶️  RESUME CYCLE", callback_data="rejoin_start"), refresh])
    elif status == "running":
        rows.append([InlineKeyboardButton("⏸️  PAUSE", callback_data="rejoin_pause"),
                     InlineKeyboardButton("⏹️  STOP", callback_data="rejoin_stop")])
        rows.append([refresh])
    elif status == "pausing":
        rows.append([InlineKeyboardButton("▶️  CANCEL PAUSE", callback_data="rejoin_pause"),
                     InlineKeyboardButton("⏹️  STOP", callback_data="rejoin_stop")])
        rows.append([refresh])
    elif status in ("paused", "paused_idle"):
        rows.append([InlineKeyboardButton("▶️  RESUME", callback_data="rejoin_pause"),
                     InlineKeyboardButton("⏹️  STOP", callback_data="rejoin_stop")])
        rows.append([refresh])
    else:  # stopping
        rows.append([InlineKeyboardButton("🔄  Refresh Status", callback_data="rejoin_refresh")])
    rows.append([
        InlineKeyboardButton("📋  Approved Links (%d)" % len(rej.get("approved") or []),
                             callback_data="rejoin_links"),
        InlineKeyboardButton("📊  Statistics", callback_data="rejoin_stats"),
    ])
    rows.append([
        InlineKeyboardButton("⚙️  Cycle Settings", callback_data="rejoin_settings"),
        InlineKeyboardButton("📢  Log Settings", callback_data="rejoin_log_settings"),
    ])
    rows.append([InlineKeyboardButton("🔙  Back", callback_data="back_main")])
    return InlineKeyboardMarkup(rows)


def render_rejoin_settings_text(ud):
    settings = rejoin_cycle_settings(ud.data.get("rej", {}) or {})
    return (
        "⚙️  <b>JOIN CYCLE SETTINGS</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        "🧩  Chunk size: <b>%d</b> — groups per account per round\n"
        "⏱️  Round gap: <b>%s</b> — wait after each completed round\n"
        "➕  Join delay: <b>%d sec</b> — between joins inside an account\n"
        "➖  Leave delay: <b>%d sec</b> — between leaves inside an account\n"
        "🔂  Max retries: <b>%d</b> — retries after FloodWait\n"
        "♻️  Flood retry: <b>%s</b>"
        % (settings["chunk_size"], _format_gap_label(settings["round_gap_minutes"]),
           settings["join_delay"], settings["leave_delay"], settings["max_retries"],
           "ON" if settings["retry_on_flood"] else "OFF")
    )


def rejoin_settings_menu(ud):
    rej = ud.data.get("rej", {}) or {}
    settings = rejoin_cycle_settings(rej)
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🧩  Chunk Size: %d" % settings["chunk_size"],
                              callback_data="rejoin_set_chunk"),
         InlineKeyboardButton("⏱️  Round Gap: %s" % _format_gap_label(settings["round_gap_minutes"]),
                              callback_data="rejoin_set_round_gap")],
        [InlineKeyboardButton("➕  Join Delay: %d sec" % settings["join_delay"],
                              callback_data="rejoin_set_join_delay"),
         InlineKeyboardButton("➖  Leave Delay: %d sec" % settings["leave_delay"],
                              callback_data="rejoin_set_leave_delay")],
        [InlineKeyboardButton("🔂  Max Retries: %d" % settings["max_retries"],
                              callback_data="rejoin_set_max_retries")],
        [InlineKeyboardButton("♻️  Flood Retry: %s" % ("ON" if settings["retry_on_flood"] else "OFF"),
                              callback_data="rejoin_retry_toggle")],
        [InlineKeyboardButton("🔙  Back to Join Cycle", callback_data="menu_rejoin")],
    ])


def render_log_settings_text(ud, notice=None):
    rej = ud.data.get("rej", {}) or {}
    settings = rejoin_cycle_settings(rej)
    mode_label = LOG_MODE_LABELS.get(settings["log_mode"], settings["log_mode"])
    lines = ["📢  <b>LOG SETTINGS</b>", "━━━━━━━━━━━━━━━━━━━━", ""]
    if notice:
        lines += [notice, ""]
    lines += [
        "📢  Log channel: <b>%s</b>" % esc(log_channel_display(rej)),
        "📝  Log mode: <b>%s</b>" % mode_label,
        "🔔  Notifications: <b>%s</b>" % ("ON" if settings["notifications"] else "OFF"),
        "",
        "• A log channel is required before the cycle can start.",
        "• The channel is saved only after the bot proves it can send there.",
        "• Notifications ON sends round logs to the channel and sends re-login alerts in DM.",
        "• Notifications OFF sends no channel logs and no DM alerts.",
        "",
        "<b>Log modes</b>",
        "• Round Summary — one table row per account",
        "• Detailed — every leave/join result",
        "• Errors Only — sends only when a round has failures or FloodWait",
    ]
    return "\n".join(lines)


def log_settings_menu(ud):
    rej = ud.data.get("rej", {}) or {}
    settings = rejoin_cycle_settings(rej)
    mode_label = LOG_MODE_LABELS.get(settings["log_mode"], settings["log_mode"])
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📢  Log Channel: %s" % log_channel_button_label(rej),
                              callback_data="rejoin_set_log_channel")],
        [InlineKeyboardButton("📝  Log Mode: %s" % mode_label,
                              callback_data="rejoin_logmode_cycle")],
        [InlineKeyboardButton(("🔔  Notifications: ON" if settings["notifications"]
                               else "🔕  Notifications: OFF"),
                              callback_data="rejoin_notify_toggle")],
        [InlineKeyboardButton("🧪  Test Log Channel", callback_data="rejoin_test_log_channel")],
        [InlineKeyboardButton("🔙  Back to Join Cycle", callback_data="menu_rejoin")],
    ])


def render_link_filter_text(ud, notice=None):
    rej = ud.data.get("rej", {}) or {}
    counts = _filter_type_counts(ud)
    matched = _filter_matched_links(ud)
    lines = ["🔎  <b>LINK FILTER</b>", "━━━━━━━━━━━━━━━━━━━━", ""]
    if notice:
        lines += [notice, ""]
    lines += [
        "Bulk links yahan do. Bot har link ka type aur <b>exact member "
        "count</b> check karke sirf wahi links output karega jinke members "
        "tumhari limit se zyada hon — <b>output .txt file</b> me milega.",
        "",
        "📥  Input links: <b>%d</b>" % len(rej.get("filter_links") or []),
        "🔎  Scanned: <b>%d</b>  •  👥 Groups: %d  •  📢 Channels: %d  •  💬 Channel+Discussion: %d"
        % (counts["scanned"], counts["group"], counts["channel"],
           counts["channel_discussion"]),
        "🎯  Min members: <b>%d+</b>" % _filter_min_members(rej),
        "✅  Matched output: <b>%d</b> link(s)" % len(matched),
        "🕒  Last scan: %s" % _fmt_time(rej.get("filter_scanned_at")),
    ]
    if counts["unscanned"]:
        lines += ["",
                  "ℹ️  %d link(s) abhi scan nahi hue — <b>Scan &amp; Filter</b> dabao."
                  % counts["unscanned"]]
    lines += ["",
              "• Member counts ek logged-in Telegram account (MTProto) se "
              "fetch hote hain, Bot API se nahi.",
              "• Scan Join Cycle ke <b>stopped</b> hone par chalao, taaki "
              "usi account par load na pade.",
              "• Ye system Join Cycle se alag hai — iske links Approved "
              "links me nahi jate."]
    return "\n".join(lines)


def link_filter_menu(ud):
    current = _filter_min_members(ud.data.get("rej") or {})

    def preset(value):
        mark = " ✓" if current == value else ""
        return InlineKeyboardButton("%d+%s" % (value, mark),
                                    callback_data="linkfilter_min_%d" % value)

    return InlineKeyboardMarkup([
        [InlineKeyboardButton("➕  Add Links (text)", callback_data="linkfilter_add"),
         InlineKeyboardButton("📂  Import .txt file", callback_data="linkfilter_import")],
        [InlineKeyboardButton("🎯  Min members:", callback_data="menu_linkfilter")],
        [preset(500), preset(1000), preset(5000)],
        [InlineKeyboardButton("✏️  Custom min members", callback_data="linkfilter_min_custom")],
        [InlineKeyboardButton("🔎  Scan & Filter", callback_data="linkfilter_scan"),
         InlineKeyboardButton("⏹  Stop", callback_data="linkfilter_stop")],
        [InlineKeyboardButton("📄  Download output .txt", callback_data="linkfilter_download"),
         InlineKeyboardButton("🗑  Clear", callback_data="linkfilter_clear")],
        [InlineKeyboardButton("🔙  Back", callback_data="back_main")],
    ])


def render_links_screen(ud, page=0, notice=None):
    rej = ud.data.get("rej", {}) or {}
    links = rej.get("approved") or []
    per_page = 8
    total = len(links)
    pages = max(1, (total + per_page - 1) // per_page)
    page = max(0, min(int(page or 0), pages - 1))
    start = page * per_page
    end = min(start + per_page, total)
    lines = ["🔗  <b>APPROVED LINKS (%d)</b>" % total, "━━━━━━━━━━━━━━━━━━━━", ""]
    if notice:
        lines += [notice, ""]
    if not links:
        lines.append("<i>No approved links yet. Add links or import a .txt file.</i>")
    else:
        for i in range(start, end):
            lines.append("%d. %s" % (i + 1, esc(links[i])))
        if pages > 1:
            lines += ["", "Page %d / %d" % (page + 1, pages)]
    rows = []
    if links:
        remove_row = [InlineKeyboardButton("❌ %d" % (i + 1),
                                           callback_data="links_remove_%d" % i)
                      for i in range(start, end)]
        for j in range(0, len(remove_row), 4):
            rows.append(remove_row[j:j + 4])
        if pages > 1:
            nav = []
            if page > 0:
                nav.append(InlineKeyboardButton("⬅️  Prev", callback_data="links_page_%d" % (page - 1)))
            if page + 1 < pages:
                nav.append(InlineKeyboardButton("Next  ➡️", callback_data="links_page_%d" % (page + 1)))
            if nav:
                rows.append(nav)
    rows.append([InlineKeyboardButton("➕  Add Links", callback_data="rejoin_send_links"),
                 InlineKeyboardButton("📂  Import File", callback_data="rejoin_import_file")])
    rows.append([InlineKeyboardButton("📄  Export Approved", callback_data="rejoin_export")])
    if links:
        rows.append([InlineKeyboardButton("🗑  Clear All Links", callback_data="rejoin_clear_links")])
    rows.append([InlineKeyboardButton("🔙  Back to Join Cycle", callback_data="menu_rejoin")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


# Blacklist screen removed: legacy trapped links merge back into Approved on load.


def render_stats_text(ud):
    rej = ud.data.get("rej", {}) or {}
    st = ensure_join_cycle_state(ud)
    settings = rejoin_cycle_settings(rej)
    active, total = _active_total_accounts(ud)
    mode_label = LOG_MODE_LABELS.get(settings["log_mode"], settings["log_mode"])
    return (
        "📊  <b>JOIN CYCLE STATISTICS</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        "Status: <b>%s</b>\n"
        "🔁  Round: #%d  •  📍 Next index: %d\n"
        "👥  Accounts: %d active / %d total\n"
        "📋  Approved links: %d\n"
        "🧩  Chunk size: %d  •  ⏱️ Round gap: %s\n"
        "⏭️  Next round: %s\n\n"
        "<b>Totals</b>\n"
        "✅  Joined: %d\n"
        "↩️  Left: %d\n"
        "❌  Failed: %d\n"
        "🌊  Flood waits: %d\n\n"
        "📢  Log channel: %s\n"
        "📝  Log mode: %s  •  🔔 Notifications: %s\n"
        "🕒  Last round: %s"
        % (esc(rejoin_status_label(ud.user_id, ud)),
           int(st.get("round_no", 0) or 0), int(st.get("next_group_index", 0) or 0),
           active, total, len(rej.get("approved") or []),
           settings["chunk_size"],
           _format_gap_label(settings["round_gap_minutes"]),
           esc(_next_round_text(ud.user_id, ud)),
           int(rej.get("joined_count", 0) or 0), int(rej.get("left_count", 0) or 0),
           int(rej.get("failed_count", 0) or 0), int(rej.get("flood_wait_count", 0) or 0),
           esc(log_channel_display(rej)), mode_label,
           "ON" if settings["notifications"] else "OFF",
           _fmt_time(st.get("last_round_time")))
    )


def stats_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔄  Refresh", callback_data="rejoin_stats"),
         InlineKeyboardButton("🔙  Back to Join Cycle", callback_data="menu_rejoin")],
    ])


def render_settings_text(ud, notice=None):
    proxy = ud.data.get("proxy", {}) or {}
    lines = ["⚙️  <b>SETTINGS</b>", "━━━━━━━━━━━━━━━━━━━━", ""]
    if notice:
        lines += [notice, ""]
    lines.append("🌐  Proxy: <b>%s</b>" % esc(_proxy_status_text(proxy)))
    if ud.user_id == OWNER_ID:
        lines.append("👥  Authorized users: <b>%d</b>" % len(AUTHORIZED_USERS))
    lines += ["", "Choose an option below."]
    return "\n".join(lines)


def settings_menu(ud):
    proxy = ud.data.get("proxy", {}) or {}
    rows = []
    proxy_label = "🌐  Proxy: ON — Configure" if proxy.get("enabled") else "🌐  Proxy: OFF — Configure"
    rows.append([InlineKeyboardButton(proxy_label, callback_data="set_proxy")])
    if proxy.get("enabled"):
        rows.append([InlineKeyboardButton("🚫  Disable Proxy", callback_data="proxy_off")])
    if ud.user_id == OWNER_ID:
        rows.append([InlineKeyboardButton("👥  Authorized Users (%d)" % len(AUTHORIZED_USERS),
                                          callback_data="auth_users")])
    rows.append([InlineKeyboardButton("♻️  Reset", callback_data="reset_menu")])
    rows.append([InlineKeyboardButton("🔙  Back", callback_data="back_main")])
    return InlineKeyboardMarkup(rows)


def proxy_prompt_text(ud):
    proxy = ud.data.get("proxy", {}) or {}
    return (
        "🌐  <b>PROXY CONFIG</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        "Current: <b>%s</b>\n\n"
        "Send:\n"
        "<code>host port</code>\n"
        "or <code>host port username password</code>\n"
        "or <code>off</code> to disable.\n\n"
        "Proxy type: SOCKS5."
        % esc(_proxy_status_text(proxy))
    )


def proxy_prompt_menu():
    return InlineKeyboardMarkup([[InlineKeyboardButton("🔙  Back to Settings",
                                                       callback_data="menu_settings")]])


def render_reset_menu(ud, notice=None):
    lines = ["♻️  <b>RESET</b>", "━━━━━━━━━━━━━━━━━━━━", ""]
    if notice:
        lines += [notice, ""]
    lines += [
        "<b>Reset Join Cycle Settings</b>",
        "Restores chunk 2, round gap 5 min, delays 3 sec, retries 2,",
        "flood retry ON, log mode Round Summary, notifications ON.",
        "Keeps accounts, links and verified log channel.",
        "",
        "<b>Reset Statistics</b>",
        "Zeroes joined / left / failed / flood-wait counters.",
        "Keeps accounts, links, settings and current cycle position.",
    ]
    return "\n".join(lines)


def reset_menu_markup():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("♻️  Reset Join Cycle Settings", callback_data="reset_settings_confirm")],
        [InlineKeyboardButton("📊  Reset Statistics", callback_data="reset_stats_confirm")],
        [InlineKeyboardButton("🔙  Back to Settings", callback_data="menu_settings")],
    ])


def render_proxy_prompt_menu():
    return proxy_prompt_menu()


def render_auth_users_screen():
    lines = ["👥  <b>AUTHORIZED USERS</b>", "━━━━━━━━━━━━━━━━━━━━", "",
             "👑  Owner: <code>%s</code>" % OWNER_ID, ""]
    if AUTHORIZED_USERS:
        for i, uid in enumerate(sorted(AUTHORIZED_USERS)):
            lines.append("%d. <code>%s</code>" % (i + 1, uid))
    else:
        lines.append("<i>No additional authorized users.</i>")
    rows = [[InlineKeyboardButton("➕  Add User", callback_data="auth_user_add")]]
    for uid in sorted(AUTHORIZED_USERS):
        rows.append([InlineKeyboardButton("❌  Remove %s" % uid,
                                          callback_data="auth_user_rm_%s" % uid)])
    rows.append([InlineKeyboardButton("🔙  Back to Settings", callback_data="menu_settings")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def help_text():
    return (
        "❓  <b>HELP</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        "<b>How Join Cycle works</b>\n"
        "• Active accounts run in parallel. Every round, each account leaves its "
        "previous chunk and joins the next circular chunk of approved links.\n"
        "• <b>Chunk size</b> = groups per account per round.\n"
        "• <b>Round gap</b> = wait after a round finishes before the next round starts. "
        "It is separate from join/leave delays.\n"
        "• <b>Join delay</b> and <b>Leave delay</b> apply between actions inside one account.\n"
        "• <b>Max retries</b> retries a FloodWait; the affected account waits, others continue.\n"
        "• A verified log channel is required to start.\n"
        "• <b>Link Filter</b> (main menu) Join Cycle se alag system hai: bulk "
        "links do, min members set karo (500 / 1000 / 5000 / custom), scan "
        "chalao — bot group/channel type aur exact members check karke "
        "output <code>.txt</code> file dega.\n\n"
        "<b>Accounts</b>\n"
        "• Add via phone + OTP (and 2FA password if enabled).\n"
        "• Toggle accounts ON/OFF. Invalid sessions show a Re-login button.\n"
        "• <b>Manage</b> per account: set name, set bio, set/remove DP, "
        "refresh profile — all applied on Telegram via that account.\n\n"
        "<b>Access</b>\n"
        "• Owner manages users from Settings → Authorized Users or commands:\n"
        "  <code>/adduser &lt;id&gt;</code>  <code>/removeuser &lt;id&gt;</code>  <code>/users</code>\n\n"
        "<b>Commands</b>\n"
        "/start — main menu\n"
        "/stats — Join Cycle statistics\n"
        "/cancel — cancel the current input\n"
        "/backup — download a zip of your data\n"
        "/restore — reply to a backup zip to restore\n"
        "/storage — Telegram storage status / reconnect\n"
        "/adduser, /removeuser, /users — owner only"
    )


def menu_logs_text(ud, user_id):
    lines = []
    try:
        log_file = DATA_DIR / ("%s_activity.log" % user_id)
        if log_file.exists():
            with open(log_file, "r", encoding="utf-8", errors="replace") as f:
                raw = f.readlines()[-15:]
            lines = [ln.strip() for ln in raw if ln.strip()]
    except Exception:
        lines = []
    body = "\n".join("•  %s" % esc(line[:220]) for line in lines) if lines else "<i>No activity recorded yet.</i>"
    return "📜  <b>ACTIVITY LOG</b>\n━━━━━━━━━━━━━━━━━━━━\n\n" + body


def logs_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔄  Refresh", callback_data="menu_logs"),
         InlineKeyboardButton("📊  Dashboard", callback_data="menu_dashboard")],
        [InlineKeyboardButton("🔙  Back", callback_data="back_main")],
    ])


# ═══════════════════════════════════════════════════════════════════
# LINK BULK ADD
# ═══════════════════════════════════════════════════════════════════

def _add_approved_links(ud, links):
    """Bulk-add links in O(n) using sets, keeping approved order."""
    rej = ud.data["rej"]
    approved = rej.setdefault("approved", [])
    seen = set(approved)
    denied = list(rej.get("denied") or [])
    denied_set = set(denied)
    removed_denied = set()
    added = 0
    for link in links:
        if link in denied_set:
            removed_denied.add(link)
        if link not in seen:
            seen.add(link)
            approved.append(link)
            added += 1
    if removed_denied:
        rej["denied"] = [x for x in denied if x not in removed_denied]
    return added


# ═══════════════════════════════════════════════════════════════════
# LINK FILTER SYSTEM (separate from Join Cycle)
# ═══════════════════════════════════════════════════════════════════
# Member counts are fetched through a logged-in Telegram *account*
# (MTProto/Telethon), never through the Bot API: a bot token cannot see
# member counts of groups/channels it does not administer.

LINK_KINDS = ("group", "channel", "channel_discussion")
LINK_KIND_LABELS = {
    "group": "Groups",
    "channel": "Channels",
    "channel_discussion": "Channels with discussion group",
}
LINK_KIND_ICONS = {
    "group": "👥",
    "channel": "📢",
    "channel_discussion": "💬",
}


def _filter_meta(rej):
    meta = rej.get("filter_meta")
    if not isinstance(meta, dict):
        meta = {}
        rej["filter_meta"] = meta
    return meta


def _filter_min_members(rej):
    try:
        value = int((rej or {}).get("filter_min_members", 500) or 500)
    except Exception:
        value = 500
    return max(0, min(value, 100000000))


def _add_filter_links(ud, links):
    """Bulk-add links to the Link Filter pool (separate from Approved)."""
    rej = ud.data.setdefault("rej", {})
    pool = rej.setdefault("filter_links", [])
    seen = set(pool)
    added = 0
    for link in links:
        if link not in seen:
            seen.add(link)
            pool.append(link)
            added += 1
    return added


def _fmt_count(number):
    try:
        number = int(number or 0)
    except Exception:
        return "0"
    if number >= 1000000:
        return "%.1fM" % (number / 1000000.0)
    if number >= 1000:
        return "%.1fk" % (number / 1000.0)
    return str(number)


def _filter_type_counts(ud):
    """Per-type counts for the Link Filter pool (scanned links only)."""
    rej = (ud.data.get("rej") or {})
    counts = {"group": 0, "channel": 0, "channel_discussion": 0,
              "scanned": 0, "unscanned": 0}
    meta = _filter_meta(rej)
    for link in rej.get("filter_links") or []:
        info = meta.get(link)
        if not isinstance(info, dict) or info.get("status") == "error":
            counts["unscanned"] += 1
            continue
        counts["scanned"] += 1
        kind = info.get("kind")
        if kind in LINK_KINDS:
            counts[kind] += 1
        else:
            counts["unscanned"] += 1
            counts["scanned"] -= 1
    return counts


def _filter_matched_links(ud):
    """Links whose exact members >= current min and type is known."""
    rej = (ud.data.get("rej") or {})
    minimum = _filter_min_members(rej)
    meta = _filter_meta(rej)
    matched = []
    for link in rej.get("filter_links") or []:
        info = meta.get(link)
        if not isinstance(info, dict) or info.get("status") == "error":
            continue
        if info.get("kind") not in LINK_KINDS:
            continue
        members = info.get("members")
        if isinstance(members, int) and members >= minimum:
            matched.append(link)
    return matched


def _meta_from_entity_attrs(entity, meta):
    meta["title"] = (getattr(entity, "title", "") or
                     getattr(entity, "username", "") or "")
    return meta


async def _fill_meta_from_entity(client, entity, meta):
    _meta_from_entity_attrs(entity, meta)
    members = getattr(entity, "participants_count", None)
    linked_chat_id = None
    try:
        if type(entity).__name__ == "Chat":
            full = await client(GetFullChatRequest(entity.id))
            members = full.full_chat.participants_count
        else:
            full = await client(GetFullChannelRequest(entity))
            members = full.full_chat.participants_count
            linked_chat_id = getattr(full.full_chat, "linked_chat_id", None)
    except FloodWaitError:
        raise
    except Exception:
        pass  # fall back to the count carried by the entity itself
    if not (isinstance(members, int) and members >= 0):
        # Second exact source: participants request with limit=0 returns
        # the total count without downloading the participant list.
        try:
            part = await client(GetParticipantsRequest(
                entity, ChannelParticipantsRecent(), 0, 0, 0))
            members = getattr(part, "count", None)
        except FloodWaitError:
            raise
        except Exception:
            pass
    if isinstance(members, int) and members >= 0:
        meta["members"] = members
    if getattr(entity, "broadcast", None):
        meta["kind"] = "channel_discussion" if linked_chat_id else "channel"
    elif getattr(entity, "megagroup", None) or type(entity).__name__ == "Chat":
        meta["kind"] = "group"
    else:
        meta["kind"] = "unknown"
    return meta


async def classify_link_with_client(client, link):
    """Classify one link (group/channel/discussion) + exact member count."""
    meta = {"kind": "unknown", "members": None, "title": "",
            "status": "ok", "error": ""}
    try:
        if "t.me/+" in link or "joinchat" in link:
            invite_hash = link.rstrip("/").split("/")[-1].replace("+", "")
            inv = await client(CheckChatInviteRequest(invite_hash))
            if isinstance(inv, ChatInviteAlready):
                await _fill_meta_from_entity(client, inv.chat, meta)
            else:
                meta["title"] = getattr(inv, "title", "") or ""
                count = getattr(inv, "participants_count", None)
                if isinstance(count, int) and count >= 0:
                    meta["members"] = count
                if getattr(inv, "broadcast", None):
                    meta["kind"] = "channel"
                elif getattr(inv, "megagroup", None):
                    meta["kind"] = "group"
            return meta
        entity = None
        last_exc = None
        for attempt in range(2):
            try:
                entity = await client.get_entity(link)
                break
            except FloodWaitError:
                raise
            except Exception as e:
                last_exc = e
                if attempt == 0:
                    await asyncio.sleep(2)
        if entity is None:
            raise last_exc or RuntimeError("could not resolve link")
        await _fill_meta_from_entity(client, entity, meta)
        return meta
    except FloodWaitError:
        raise
    except Exception as e:
        meta["status"] = "error"
        meta["error"] = type(e).__name__
        meta["kind"] = "unknown"
        return meta


async def run_link_filter_scan(uid, ud, bot=None, client_factory=None, sleeper=None):
    """Scan the Link Filter pool through ONE logged-in account.

    For every link: resolve type (group / channel / channel+discussion)
    and exact participants_count via MTProto, store in ``filter_meta``.
    Afterwards computes the matched output (>= min members). Progress is
    saved every 20 links and a DM summary is always sent (error or not).
    """
    rej = ud.data.setdefault("rej", {})
    sleeper = sleeper or asyncio.sleep
    result = {"scanned": 0, "failed": 0, "stopped": False,
              "error": "", "matched": 0, "counts": {}}

    async def dm(text):
        if bot is None:
            return
        try:
            await bot.send_message(chat_id=uid, text=text,
                                   parse_mode=ParseMode.HTML)
        except Exception as e:
            logger.debug("Link filter DM failed: %s", e)

    phone = get_active_phone(ud)
    if not phone:
        result["error"] = ("No active account with a saved session. "
                           "Add/login an account first.")
        await dm("❌  <b>Link Filter scan nahi hua</b>\n%s"
                 % esc(result["error"]))
        return result
    factory = client_factory or get_client
    try:
        client = await factory(phone, ud)
    except asyncio.CancelledError:
        raise
    except Exception as e:
        result["error"] = "Could not connect account: %s" % _short_err(e, 120)
        await dm("❌  <b>Link Filter scan nahi hua</b>\n%s"
                 % esc(result["error"]))
        return result
    if not client:
        result["error"] = "Account session invalid hai — Accounts se re-login karo."
        await dm("❌  <b>Link Filter scan nahi hua</b>\n%s"
                 % esc(result["error"]))
        return result
    meta = _filter_meta(rej)
    links = list(rej.get("filter_links") or [])
    try:
        for index, link in enumerate(links):
            if rej.get("filter_scan_stop"):
                result["stopped"] = True
                break
            try:
                info = await classify_link_with_client(client, link)
            except FloodWaitError as e:
                meta[link] = {"kind": "unknown", "members": None, "title": "",
                              "status": "error", "error": "flood",
                              "checked_at": utc_now_iso()}
                result["error"] = ("Telegram FloodWait %ss — scan ruka, "
                                   "progress save hai. Kuch der baad dobara "
                                   "Scan dabao." % int(
                                       getattr(e, "seconds", 0) or 0))
                result["stopped"] = True
                break
            info["checked_at"] = utc_now_iso()
            meta[link] = info
            result["scanned"] += 1
            if info.get("status") == "error":
                result["failed"] += 1
            if result["scanned"] % 20 == 0:
                ud.save()
            if index < len(links) - 1:
                await sleeper(1)
    finally:
        try:
            disc = getattr(client, "disconnect", None)
            if callable(disc):
                res = disc()
                if hasattr(res, "__await__"):
                    await res
        except Exception:
            pass
    rej["filter_scanned_at"] = utc_now_iso()
    rej["filter_scan_stop"] = False
    rej["filter_output"] = _filter_matched_links(ud)
    ud.save()
    counts = _filter_type_counts(ud)
    result["counts"] = counts
    result["matched"] = len(rej["filter_output"])
    log_activity(uid, "Link filter scan: %d scanned, %d failed, %d matched >=%d"
                 % (result["scanned"], result["failed"],
                    result["matched"], _filter_min_members(rej)))
    summary = ("🔎  <b>Link Filter scan finished</b>\n"
               "━━━━━━━━━━━━━━━━━━━━\n"
               "📥  Input: %d  •  🔎 Scanned: %d  •  ❌ Failed: %d\n"
               "👥  Groups: %d  •  📢 Channels: %d  •  💬 Channel+Discussion: %d\n"
               "🎯  Min members: %d+\n"
               "✅  <b>Matched: %d link(s)</b> — Link Filter screen par "
               "<b>Download output .txt</b> dabao, file mil jayegi."
               % (len(links), result["scanned"], result["failed"],
                  counts["group"], counts["channel"],
                  counts["channel_discussion"],
                  _filter_min_members(rej), result["matched"]))
    if result["error"]:
        summary = ("⚠️  <b>Scan beech me ruka</b>\n<code>%s</code>\n\n%s"
                   % (esc(result["error"]), summary))
    await dm(summary)
    return result


async def _link_filter_background(uid, ud, bot):
    try:
        await run_link_filter_scan(uid, ud, bot=bot)
    except asyncio.CancelledError:
        raise
    except Exception as e:
        logger.warning("Link filter task failed for %s: %s", uid, e)
    finally:
        tasks = active_tasks.get(uid) or {}
        current = asyncio.current_task()
        if tasks.get("linkfilter") is current:
            tasks.pop("linkfilter", None)


# ═══════════════════════════════════════════════════════════════════
# CALLBACKS & SCREEN FLOWS
# ═══════════════════════════════════════════════════════════════════

async def _edit(query, text, markup=None):
    try:
        await query.edit_message_text(text, parse_mode=ParseMode.HTML,
                                      reply_markup=markup,
                                      disable_web_page_preview=True)
    except Exception as e:
        low = str(e).lower()
        if "not modified" in low:
            return
        logger.debug("Could not edit message: %s", e)


async def _cleanup_pending_sessions(context):
    for key in list((context.user_data or {}).keys()):
        if not key.startswith("session_"):
            continue
        client = context.user_data.pop(key, None)
        if client is not None:
            try:
                disc = getattr(client, "disconnect", None)
                if callable(disc):
                    res = disc()
                    if hasattr(res, "__await__"):
                        await res
            except Exception:
                pass


def _cancel_markup(callback_data="menu_rejoin", label="❌  Cancel"):
    return InlineKeyboardMarkup([[InlineKeyboardButton(label,
                                                       callback_data=callback_data)]])


async def button_handler(update, context):
    query = update.callback_query
    if not query:
        return None
    user = query.from_user
    uid = user.id if user else 0
    if not is_authorized(uid):
        try:
            await query.answer("⛔ Unauthorized.", show_alert=True)
        except Exception:
            pass
        return None
    chat = getattr(update, "effective_chat", None)
    if chat is not None and getattr(chat, "type", "private") != "private":
        return None

    data = query.data or ""
    ud = get_user_data(uid)
    rej = ud.data.setdefault("rej", {})
    ensure_join_cycle_state(ud)

    await _cleanup_pending_sessions(context)
    context.user_data.pop("_state", None)
    context.user_data.pop("_temp", None)
    context.user_data.pop("_auto_state", None)

    answered = False

    async def answer(text=None, alert=False):
        nonlocal answered
        if answered:
            return
        answered = True
        try:
            await query.answer(text, show_alert=alert)
        except Exception as e:
            logger.debug("Callback answer failed: %s", e)

    try:
        # ── Navigation ────────────────────────────────────────────
        if data == "back_main":
            await _edit(query, render_home_text(ud), main_menu())

        elif data == "menu_dashboard":
            await _edit(query, render_dashboard_text(ud), dashboard_menu())

        elif data == "menu_accounts":
            await _edit(query, render_accounts_text(ud), accounts_menu(ud))

        elif data in ("menu_rejoin", "rejoin_refresh"):
            await _edit(query, render_rejoin_text(ud), rejoin_menu(ud))

        elif data == "menu_logs":
            await _edit(query, menu_logs_text(ud, uid), logs_menu())

        elif data == "menu_help":
            await _edit(query, help_text(),
                        InlineKeyboardMarkup([[InlineKeyboardButton("🔙  Back", callback_data="back_main")]]))

        elif data == "menu_settings":
            await _edit(query, render_settings_text(ud), settings_menu(ud))

        # ── Accounts ──────────────────────────────────────────────
        elif data == "add_account":
            context.user_data["_state"] = PHONE
            await _edit(query,
                        "📱  <b>ADD ACCOUNT</b>\n"
                        "━━━━━━━━━━━━━━━━━━━━\n\n"
                        "Send the phone number in international format:\n"
                        "<code>+919876543210</code>\n\n"
                        "Telegram will send a login code to this account.",
                        _cancel_markup("menu_accounts"))

        elif data.startswith("toggle_acc_"):
            phone = data[len("toggle_acc_"):]
            accs = ud.data.get("acc") or {}
            info = accs.get(phone)
            if not isinstance(info, dict):
                await _edit(query, render_accounts_text(ud), accounts_menu(ud))
                await answer("Account not found.", alert=True)
            else:
                new_state = not bool(info.get("active", True))
                info["active"] = new_state
                ud.save()
                log_activity(uid, "Account %s %s" %
                             (phone, "enabled" if new_state else "disabled"))
                await _edit(query, render_accounts_text(ud), accounts_menu(ud))
                await answer("Account %s: %s" % (phone, "ON" if new_state else "OFF"))

        elif data.startswith("rem_acc_"):
            phone = data[len("rem_acc_"):]
            accs = ud.data.get("acc") or {}
            if phone in accs:
                del accs[phone]
                ud.save()
                log_activity(uid, "Removed account %s" % phone)
                await _edit(query, render_accounts_text(ud), accounts_menu(ud))
                await answer("Account removed.")
            else:
                await _edit(query, render_accounts_text(ud), accounts_menu(ud))
                await answer("Account not found.", alert=True)

        elif data.startswith("relogin_acc_"):
            phone = data[len("relogin_acc_"):]
            accs = ud.data.get("acc") or {}
            if phone not in accs:
                await _edit(query,
                            "❌  <b>Account not found.</b>\n"
                            "Add the account first.",
                            accounts_menu(ud))
                await answer("Account not found.", alert=True)
            else:
                client = None
                try:
                    client = TelegramClient(StringSession(), API_ID, API_HASH)
                    await client.connect()
                    await client.send_code_request(phone)
                    context.user_data["session_%s" % phone] = client
                    context.user_data["_temp"] = {"phone": phone, "relogin": True}
                    context.user_data["_state"] = OTP
                    log_activity(uid, "Re-login OTP requested for %s" % phone)
                    await _edit(query,
                                "📱  <b>RE-LOGIN — OTP CODE</b>\n"
                                "━━━━━━━━━━━━━━━━━━━━\n"
                                "Account: <code>%s</code>\n\n"
                                "Send the login code from Telegram (spaces allowed):\n"
                                "<code>1 2 3 4 5 6</code>\n\n"
                                "If the account has 2FA, you will be asked for the password next."
                                % esc(phone),
                                _cancel_markup("menu_accounts"))
                except Exception as e:
                    if client is not None:
                        try:
                            await client.disconnect()
                        except Exception:
                            pass
                    logger.warning("Re-login request failed for %s: %s", phone, e)
                    await _edit(query,
                                "❌  <b>Re-login failed</b>\n"
                                "━━━━━━━━━━━━━━━━━━━━\n"
                                "<code>%s</code>" % esc(str(e)[:160]),
                                accounts_menu(ud))
                    await answer("Re-login failed.", alert=True)

        # ── Account profile management ────────────────────────────
        elif data.startswith("accm_"):
            phone = data[len("accm_"):]
            if phone not in (ud.data.get("acc") or {}):
                await _edit(query, render_accounts_text(ud), accounts_menu(ud))
                await answer("Account not found.", alert=True)
            else:
                await _edit(query, render_account_manage_text(ud, phone),
                            account_manage_menu(phone))

        elif data.startswith("accname_"):
            phone = data[len("accname_"):]
            context.user_data["_state"] = ACC_NAME
            context.user_data["_temp"] = {"phone": phone}
            await _edit(query,
                        "✏️  <b>SET ACCOUNT NAME</b>\n"
                        "━━━━━━━━━━━━━━━━━━━━\n"
                        "Send the new first name (add last name after a space "
                        "if you want one):\n"
                        "<code>NewName LastName</code>",
                        _cancel_markup("accm_%s" % phone))

        elif data.startswith("accbio_"):
            phone = data[len("accbio_"):]
            context.user_data["_state"] = ACC_BIO
            context.user_data["_temp"] = {"phone": phone}
            await _edit(query,
                        "📝  <b>SET ACCOUNT BIO</b>\n"
                        "━━━━━━━━━━━━━━━━━━━━\n"
                        "Send the new bio/about text for this account:",
                        _cancel_markup("accm_%s" % phone))

        elif data.startswith("accphoto_"):
            phone = data[len("accphoto_"):]
            context.user_data["_state"] = ACC_PHOTO
            context.user_data["_temp"] = {"phone": phone}
            await _edit(query,
                        "🖼️  <b>SET PROFILE PHOTO (DP)</b>\n"
                        "━━━━━━━━━━━━━━━━━━━━\n"
                        "Send a photo (or an image file). It will become "
                        "this account's profile photo on Telegram.",
                        _cancel_markup("accm_%s" % phone))

        elif data.startswith("accrefresh_"):
            phone = data[len("accrefresh_"):]
            try:
                await _refresh_account_profile(phone, ud)
                await _edit(query,
                            render_account_manage_text(
                                ud, phone,
                                notice="✅  <b>Profile refreshed from Telegram.</b>"),
                            account_manage_menu(phone))
                await answer("Profile refreshed.")
                log_activity(uid, "Refreshed profile for %s" % phone)
            except Exception as e:
                await _edit(query,
                            render_account_manage_text(
                                ud, phone,
                                notice="❌  <b>Refresh failed:</b> <code>%s</code>"
                                % esc(_short_err(e, 140))),
                            account_manage_menu(phone))
                await answer("Refresh failed.", alert=True)

        elif data.startswith("accdeldp_"):
            phone = data[len("accdeldp_"):]
            accs = ud.data.get("acc") or {}
            info = accs.get(phone) if isinstance(accs.get(phone), dict) else {}

            async def _remove_dp(client):
                me = await client.get_me()
                photos = await client(GetUserPhotosRequest(
                    user_id=me, offset=0, max_id=0, limit=1))
                items = list(getattr(photos, "photos", []) or [])
                if not items:
                    return False
                await client(DeletePhotosRequest(items[:1]))
                return True

            try:
                removed = await _run_with_account(phone, ud, _remove_dp)
                info["has_photo"] = False
                ud.save()
                await _edit(query,
                            render_account_manage_text(
                                ud, phone,
                                notice=("✅  <b>Profile photo removed.</b>"
                                        if removed else
                                        "ℹ️  <b>No profile photo found.</b>")),
                            account_manage_menu(phone))
                await answer("Profile photo removed." if removed
                             else "No profile photo found.")
                log_activity(uid, "Removed DP for %s" % phone)
            except Exception as e:
                await _edit(query,
                            render_account_manage_text(
                                ud, phone,
                                notice="❌  <b>Could not remove DP:</b> <code>%s</code>"
                                % esc(_short_err(e, 140))),
                            account_manage_menu(phone))
                await answer("Could not remove DP.", alert=True)

        # ── Join Cycle controls ───────────────────────────────────
        elif data == "rejoin_start":
            status = rejoin_status(uid, ud)
            if status == "running":
                await _edit(query, render_rejoin_text(ud), rejoin_menu(ud))
                await answer("Join Cycle is already running.", alert=True)
            else:
                ok, msg = await start_rejoin_cycle(uid, ud, context.bot)
                if not ok:
                    log_activity(uid, "Join Cycle start blocked: %s" % msg[:120])
                    await _edit(query,
                                render_rejoin_text(
                                    ud, notice="❌  <b>Cannot start:</b> %s" % esc(msg)),
                                rejoin_menu(ud))
                    await answer("Cannot start Join Cycle.", alert=True)
                else:
                    log_activity(uid, "Join Cycle %s" % msg)
                    notice = ("✅  <b>Cycle resumed.</b>" if msg == "resumed"
                              else "✅  <b>Cycle started.</b>")
                    await _edit(query, render_rejoin_text(ud, notice=notice),
                                rejoin_menu(ud))
                    await answer("Cycle resumed." if msg == "resumed" else "Cycle started.")

        elif data == "rejoin_stop":
            live = task_alive(uid, "rej") or any_task_alive(uid, "rej_")
            in_round = bool(rej.get("round_in_progress"))
            rej["running"] = False
            rej["paused"] = False
            ud.save()
            log_activity(uid, "Join Cycle STOP requested")
            if live and in_round:
                notice = ("⏳  <b>Stopping after current round.</b>\n"
                          "The current round will finish safely, then the cycle stops.")
            else:
                notice = "⏹️  <b>Stopped.</b> Cycle stopped; state is saved."
            await _edit(query, render_rejoin_text(ud, notice=notice), rejoin_menu(ud))
            await answer("Stopping after round." if (live and in_round) else "Stopped.")

        elif data == "rejoin_pause":
            status = rejoin_status(uid, ud)
            if status in ("paused", "paused_idle"):
                ok, msg = await start_rejoin_cycle(uid, ud, context.bot)
                if not ok:
                    await _edit(query,
                                render_rejoin_text(
                                    ud, notice="❌  <b>Cannot resume:</b> %s" % esc(msg)),
                                rejoin_menu(ud))
                    await answer("Cannot resume Join Cycle.", alert=True)
                else:
                    log_activity(uid, "Join Cycle %s" % msg)
                    await _edit(query,
                                render_rejoin_text(ud, notice="✅  <b>Cycle resumed.</b>"),
                                rejoin_menu(ud))
                    await answer("Cycle resumed.")
            elif status == "pausing":
                rej["paused"] = False
                ud.save()
                log_activity(uid, "Join Cycle pause cancelled")
                await _edit(query,
                            render_rejoin_text(
                                ud, notice="▶️  <b>Pause cancelled.</b> The round continues."),
                            rejoin_menu(ud))
                await answer("Pause cancelled.")
            elif status == "running":
                rej["paused"] = True
                ud.save()
                log_activity(uid, "Join Cycle pause requested")
                if rej.get("round_in_progress"):
                    notice = ("⏸️  <b>Pause requested.</b>\n"
                              "The current round will finish, then the cycle pauses.")
                else:
                    notice = ("⏸️  <b>Pause requested.</b>\n"
                              "The cycle will pause at the next safe point.")
                await _edit(query, render_rejoin_text(ud, notice=notice), rejoin_menu(ud))
                await answer("Pause requested.")
            elif status == "stopping":
                await _edit(query, render_rejoin_text(ud), rejoin_menu(ud))
                await answer("Stopping after the current round.", alert=True)
            else:
                await _edit(query, render_rejoin_text(ud), rejoin_menu(ud))
                await answer("Cycle is not running.", alert=True)

        elif data == "rejoin_settings":
            await _edit(query, render_rejoin_settings_text(ud), rejoin_settings_menu(ud))

        elif data == "rejoin_log_settings":
            await _edit(query, render_log_settings_text(ud), log_settings_menu(ud))

        elif data == "rejoin_set_chunk":
            context.user_data["_state"] = SET_CHUNK_SIZE
            await _edit(query,
                        "🧩  <b>CHUNK SIZE</b>\n"
                        "━━━━━━━━━━━━━━━━━━━━\n"
                        "Groups each account joins/leaves per round.\n\n"
                        "Range: <b>1–10</b>  •  Default: <b>2</b>\n"
                        "Send a number:",
                        _cancel_markup("rejoin_settings"))

        elif data == "rejoin_set_round_gap":
            context.user_data["_state"] = SET_ROUND_GAP
            await _edit(query,
                        "⏱️  <b>ROUND GAP</b>\n"
                        "━━━━━━━━━━━━━━━━━━━━\n"
                        "Wait time between the end of one completed round and the start of the next.\n"
                        "This is separate from join/leave delays.\n\n"
                        "Range: <b>1–120 minutes</b>  •  Default: <b>5 min</b>\n"
                        "Send minutes (for example <code>5</code> or <code>5m</code>):",
                        _cancel_markup("rejoin_settings"))

        elif data == "rejoin_set_join_delay":
            context.user_data["_state"] = SET_JOIN_DELAY
            await _edit(query,
                        "➕  <b>JOIN DELAY</b>\n"
                        "━━━━━━━━━━━━━━━━━━━━\n"
                        "Delay between joins inside one account.\n\n"
                        "Range: <b>1–60 seconds</b>  •  Default: <b>3 sec</b>\n"
                        "Send seconds (for example <code>3</code> or <code>3s</code>):",
                        _cancel_markup("rejoin_settings"))

        elif data == "rejoin_set_leave_delay":
            context.user_data["_state"] = SET_LEAVE_DELAY
            await _edit(query,
                        "➖  <b>LEAVE DELAY</b>\n"
                        "━━━━━━━━━━━━━━━━━━━━\n"
                        "Delay between leaves inside one account.\n\n"
                        "Range: <b>1–60 seconds</b>  •  Default: <b>3 sec</b>\n"
                        "Send seconds (for example <code>3</code> or <code>3s</code>):",
                        _cancel_markup("rejoin_settings"))

        elif data == "rejoin_set_max_retries":
            context.user_data["_state"] = SET_MAX_RETRIES
            await _edit(query,
                        "🔂  <b>MAX RETRIES</b>\n"
                        "━━━━━━━━━━━━━━━━━━━━\n"
                        "How many times a FloodWait is retried before the action fails.\n\n"
                        "Range: <b>0–5</b>  •  Default: <b>2</b>\n"
                        "Send a number:",
                        _cancel_markup("rejoin_settings"))

        elif data == "rejoin_retry_toggle":
            rej["retry_on_flood"] = not bool(rej.get("retry_on_flood", True))
            ud.save()
            status = "ON" if rej["retry_on_flood"] else "OFF"
            log_activity(uid, "Flood retry: %s" % status)
            await _edit(query, render_rejoin_settings_text(ud), rejoin_settings_menu(ud))
            await answer("Flood retry: %s" % status)

        # ── Log settings ──────────────────────────────────────────
        elif data == "rejoin_logmode_cycle":
            modes = list(JOIN_CYCLE_LOG_MODES)
            cur = rej.get("log_mode", "round_summary")
            nxt = modes[(modes.index(cur) + 1) % len(modes)] if cur in modes else "round_summary"
            rej["log_mode"] = nxt
            ud.save()
            log_activity(uid, "Log mode set to %s" % nxt)
            await _edit(query, render_log_settings_text(ud), log_settings_menu(ud))
            await answer("Log mode: %s" % LOG_MODE_LABELS.get(nxt, nxt))

        elif data == "rejoin_notify_toggle":
            rej["notifications"] = not bool(rej.get("notifications", True))
            ud.save()
            status = "ON" if rej["notifications"] else "OFF"
            log_activity(uid, "Notifications: %s" % status)
            await _edit(query, render_log_settings_text(ud), log_settings_menu(ud))
            await answer("Notifications: %s" % status)

        elif data == "rejoin_set_log_channel":
            context.user_data["_state"] = SET_LOG_CHANNEL
            await _edit(query,
                        "📢  <b>SET LOG CHANNEL</b>\n"
                        "━━━━━━━━━━━━━━━━━━━━\n"
                        "Send a channel ID, @username or link for the log channel.\n\n"
                        "Examples:\n"
                        "<code>-1001234567890</code>\n"
                        "<code>@mychannel</code>\n"
                        "<code>https://t.me/mychannel</code>\n\n"
                        "The bot must be an admin / allowed to post there.\n"
                        "The channel is saved only after a real test message succeeds.\n"
                        "Invite links (<code>t.me/+...</code>) are not supported.",
                        _cancel_markup("rejoin_log_settings"))

        elif data == "rejoin_test_log_channel":
            lcid = str(rej.get("log_channel_id") or "").strip()
            if not lcid:
                await _edit(query,
                            render_log_settings_text(
                                ud, notice="❌  <b>No log channel is set.</b> Set and verify one first."),
                            log_settings_menu(ud))
                await answer("Log channel is not set.", alert=True)
            else:
                ok, err = await validate_log_channel(context.bot, lcid, test_send=True)
                if ok:
                    rej["log_channel_ok"] = True
                    ud.save()
                    notice = ("✅  <b>Test message sent.</b>\n"
                              "Bot can post in <code>%s</code>." % esc(lcid))
                    await _edit(query, render_log_settings_text(ud, notice=notice),
                                log_settings_menu(ud))
                    await answer("Test message sent.")
                else:
                    rej["log_channel_ok"] = False
                    ud.save()
                    notice = ("❌  <b>Test failed:</b> %s\n"
                              "The channel is not marked as verified." % esc(err))
                    await _edit(query, render_log_settings_text(ud, notice=notice),
                                log_settings_menu(ud))
                    await answer("Log channel test failed.", alert=True)

        # ── Approved links ────────────────────────────────────────
        elif data == "menu_linkfilter":
            await _edit(query, render_link_filter_text(ud), link_filter_menu(ud))

        elif data == "linkfilter_add":
            context.user_data["_state"] = FILTER_LINKS
            await _edit(query,
                        "🔎  <b>LINK FILTER — ADD LINKS</b>\n"
                        "━━━━━━━━━━━━━━━━━━━━\n"
                        "Telegram links bhejo (ek line me ek, ya spaces/commas separated):\n\n"
                        "<code>https://t.me/groupname</code>\n"
                        "<code>https://t.me/+invitehash</code>\n"
                        "<code>@groupname</code>\n\n"
                        "Ye links Join Cycle me nahi jayenge — sirf filter ke liye hain.",
                        _cancel_markup("menu_linkfilter"))

        elif data == "linkfilter_import":
            context.user_data["_state"] = FILTER_FILE
            await _edit(query,
                        "📂  <b>LINK FILTER — IMPORT .txt</b>\n"
                        "━━━━━━━━━━━━━━━━━━━━\n"
                        "Bulk links wali <code>.txt</code> file upload karo. "
                        "Saare links ek saath filter pool me add ho jayenge.",
                        _cancel_markup("menu_linkfilter"))

        elif data == "linkfilter_min_custom":
            context.user_data["_state"] = FILTER_MIN
            await _edit(query,
                        "🎯  <b>CUSTOM MIN MEMBERS</b>\n"
                        "━━━━━━━━━━━━━━━━━━━━\n"
                        "Number bhejo — sirf utne ya usse zyada members wale "
                        "groups/channels output me aayenge:",
                        _cancel_markup("menu_linkfilter"))

        elif data.startswith("linkfilter_min_"):
            try:
                value = int(data[len("linkfilter_min_"):])
            except Exception:
                value = 500
            rej["filter_min_members"] = max(0, min(value, 100000000))
            ud.save()
            log_activity(uid, "Link filter min members: %d" % value)
            await _edit(query,
                        render_link_filter_text(
                            ud, notice="🎯  <b>Min members set: %d+</b>" % value),
                        link_filter_menu(ud))
            await answer("Min members: %d+" % value)

        elif data == "linkfilter_scan":
            if task_alive(uid, "linkfilter"):
                await _edit(query,
                            render_link_filter_text(
                                ud, notice="ℹ️  <b>Ek scan already chal raha hai.</b>"),
                            link_filter_menu(ud))
                await answer("Scan already running.", alert=True)
            elif task_alive(uid, "rej") or any_task_alive(uid, "rej_"):
                await _edit(query,
                            render_link_filter_text(
                                ud, notice="⚠️  <b>Join Cycle chal raha hai.</b> "
                                           "Scan ek logged-in account se hota hai — "
                                           "pehle Join Cycle STOP karo, phir scan chalao."),
                            link_filter_menu(ud))
                await answer("Stop Join Cycle first.", alert=True)
            elif not get_active_phone(ud):
                await _edit(query,
                            render_link_filter_text(
                                ud, notice="❌  <b>Active account nahi hai.</b> "
                                           "Pehle account add/login karo — members "
                                           "account (MTProto) se fetch hote hain."),
                            link_filter_menu(ud))
                await answer("No active account.", alert=True)
            elif not (rej.get("filter_links") or []):
                await _edit(query,
                            render_link_filter_text(
                                ud, notice="ℹ️  <b>Pehle links add/import karo.</b>"),
                            link_filter_menu(ud))
                await answer("No filter links.", alert=True)
            else:
                rej["filter_scan_stop"] = False
                ud.save()
                task = asyncio.create_task(_link_filter_background(uid, ud, context.bot))
                active_tasks.setdefault(uid, {})["linkfilter"] = task
                await _edit(query,
                            render_link_filter_text(
                                ud, notice="🔎  <b>Scan started.</b> Har link ka "
                                           "type + exact members check ho raha hai. "
                                           "Khatam hone par DM aayega."),
                            link_filter_menu(ud))
                await answer("Link filter scan started.")
                log_activity(uid, "Link filter scan started (%d links)"
                             % len(rej.get("filter_links") or []))

        elif data == "linkfilter_stop":
            rej["filter_scan_stop"] = True
            ud.save()
            await _edit(query,
                        render_link_filter_text(
                            ud, notice="⏹  <b>Stop requested.</b> Current link ke "
                                       "baad scan rukega, progress save rahega."),
                        link_filter_menu(ud))
            await answer("Scan stop requested.")

        elif data == "linkfilter_download":
            matched = _filter_matched_links(ud)
            minimum = _filter_min_members(rej)
            if not matched:
                await _edit(query,
                            render_link_filter_text(
                                ud, notice="ℹ️  <b>Output khaali hai.</b> Pehle "
                                           "Scan & Filter chalao, ya min members kam karo."),
                            link_filter_menu(ud))
                await answer("No matched links.", alert=True)
            else:
                content = "\n".join(matched) + "\n"
                buf = io.BytesIO(content.encode("utf-8"))
                await context.bot.send_document(
                    chat_id=uid, document=buf,
                    filename="filtered_links_%dplus.txt" % minimum,
                    caption="🔎  Link Filter output — %d link(s) with %d+ members"
                            % (len(matched), minimum))
                await _edit(query,
                            render_link_filter_text(
                                ud, notice="📄  <b>Output file bhej di (%d links).</b>"
                                           % len(matched)),
                            link_filter_menu(ud))
                await answer("Output file sent.")
                log_activity(uid, "Downloaded filter output (%d links)" % len(matched))

        elif data == "linkfilter_clear":
            rej["filter_links"] = []
            rej["filter_meta"] = {}
            rej["filter_output"] = []
            ud.save()
            log_activity(uid, "Cleared link filter pool")
            await _edit(query,
                        render_link_filter_text(
                            ud, notice="🗑  <b>Filter pool clear ho gaya.</b>"),
                        link_filter_menu(ud))
            await answer("Filter pool cleared.")

        elif data == "rejoin_links":
            context.user_data["links_page"] = 0
            txt, kb = render_links_screen(ud, 0)
            await _edit(query, txt, kb)

        elif data.startswith("links_page_"):
            try:
                page = int(data[len("links_page_"):])
            except Exception:
                page = 0
            context.user_data["links_page"] = page
            txt, kb = render_links_screen(ud, page)
            await _edit(query, txt, kb)

        elif data.startswith("links_remove_"):
            try:
                idx = int(data[len("links_remove_"):])
            except Exception:
                idx = -1
            links = rej.get("approved") or []
            if 0 <= idx < len(links):
                removed = links.pop(idx)
                ud.save()
                log_activity(uid, "Removed approved link %s" % str(removed)[:60])
                page = int(context.user_data.get("links_page", 0) or 0)
                while page > 0 and page * 8 >= len(links):
                    page -= 1
                context.user_data["links_page"] = page
                txt, kb = render_links_screen(
                    ud, page, notice="🗑  Removed <code>%s</code>." % esc(str(removed)[:90]))
                await _edit(query, txt, kb)
                await answer("Link removed.")
            else:
                await answer("Link not found.", alert=True)

        elif data == "rejoin_send_links":
            context.user_data["_state"] = SEND_LINKS
            await _edit(query,
                        "🔗  <b>ADD LINKS</b>\n"
                        "━━━━━━━━━━━━━━━━━━━━\n"
                        "Send Telegram group links (one per line, or separated by spaces/commas):\n\n"
                        "<code>https://t.me/groupname</code>\n"
                        "<code>t.me/+invitehash</code>\n"
                        "<code>@groupname</code>\n\n"
                        "⚠️ Telegram message limit is 4096 characters. For a large list use "
                        "<b>Import File</b> instead of pasting.",
                        _cancel_markup("rejoin_links"))

        elif data == "rejoin_import_file":
            context.user_data["_state"] = WAIT_FILE
            await _edit(query,
                        "📂  <b>IMPORT LINKS</b>\n"
                        "━━━━━━━━━━━━━━━━━━━━\n"
                        "Upload a <code>.txt</code> file containing Telegram links (one per line).\n\n"
                        "Large lists are added in bulk automatically — no per-link confirmation.\n"
                        "Telegram bot file limit: up to 20 MB.",
                        _cancel_markup("rejoin_links"))

        elif data == "rejoin_export":
            approved = rej.get("approved") or []
            if not approved:
                txt, kb = render_links_screen(ud, 0)
                await _edit(query, txt, kb)
                await answer("No approved links to export.", alert=True)
            else:
                content = "\n".join(approved) + "\n"
                buf = io.BytesIO(content.encode("utf-8"))
                await context.bot.send_document(
                    chat_id=uid,
                    document=buf,
                    filename="approved_links.txt",
                    caption="📋  Approved links — %d" % len(approved))
                txt, kb = render_links_screen(ud, 0)
                await _edit(query, txt, kb)
                await answer("Approved links exported.")
                log_activity(uid, "Exported %d approved links" % len(approved))

        elif data == "rejoin_clear_links":
            rej["approved"] = []
            rej["denied"] = []
            rej["excluded_links"] = []
            ud.save()
            context.user_data["links_page"] = 0
            log_activity(uid, "Cleared approved links")
            txt, kb = render_links_screen(ud, 0, notice="🗑  <b>Approved links cleared.</b>")
            await _edit(query, txt, kb)
            await answer("Approved links cleared.")

        elif data == "rejoin_stats":
            await _edit(query, render_stats_text(ud), stats_menu())

        # ── Settings: proxy, access, reset ────────────────────────
        elif data == "set_proxy":
            context.user_data["_state"] = PROXY_HOST
            await _edit(query, proxy_prompt_text(ud), proxy_prompt_menu())

        elif data == "proxy_off":
            proxy = ud.data.setdefault("proxy", default_proxy_data())
            proxy["enabled"] = False
            ud.save()
            log_activity(uid, "Proxy disabled")
            await _edit(query,
                        render_settings_text(ud, notice="🌐  <b>Proxy disabled.</b>"),
                        settings_menu(ud))
            await answer("Proxy disabled.")

        elif data == "auth_users":
            if uid != OWNER_ID:
                await _edit(query, render_settings_text(ud), settings_menu(ud))
                await answer("Only the owner can manage authorized users.", alert=True)
            else:
                txt, kb = render_auth_users_screen()
                await _edit(query, txt, kb)

        elif data == "auth_user_add":
            if uid != OWNER_ID:
                await _edit(query, render_settings_text(ud), settings_menu(ud))
                await answer("Only the owner can add users.", alert=True)
            else:
                context.user_data["_state"] = AUTH_USER_ADD
                await _edit(query,
                            "👤  <b>ADD AUTHORIZED USER</b>\n"
                            "━━━━━━━━━━━━━━━━━━━━\n"
                            "Send the numeric Telegram user ID to authorize:",
                            _cancel_markup("auth_users"))

        elif data.startswith("auth_user_rm_"):
            if uid != OWNER_ID:
                await _edit(query, render_settings_text(ud), settings_menu(ud))
                await answer("Only the owner can remove users.", alert=True)
            else:
                try:
                    target = int(data[len("auth_user_rm_"):])
                except Exception:
                    target = 0
                if target in AUTHORIZED_USERS:
                    AUTHORIZED_USERS.discard(target)
                    save_authorized_users()
                    log_activity(OWNER_ID, "Removed authorized user: %s" % target)
                    txt, kb = render_auth_users_screen()
                    await _edit(query, "✅  <b>User removed.</b>\n\n" + txt, kb)
                    await answer("User removed.")
                else:
                    txt, kb = render_auth_users_screen()
                    await _edit(query, txt, kb)
                    await answer("User not found.", alert=True)

        elif data == "reset_menu":
            await _edit(query, render_reset_menu(ud), reset_menu_markup())

        elif data == "reset_settings_confirm":
            live = task_alive(uid, "rej") or any_task_alive(uid, "rej_") \
                or rejoin_status(uid, ud) in ("running", "pausing", "stopping")
            if live:
                await _edit(query,
                            render_reset_menu(
                                ud, notice="❌  <b>Cannot reset while the cycle is active.</b>\n"
                                           "Stop Join Cycle first, then reset settings."),
                            reset_menu_markup())
                await answer("Stop the cycle first.", alert=True)
            else:
                rej["chunk_size"] = DEFAULT_CHUNK_SIZE
                rej["round_gap_minutes"] = DEFAULT_ROUND_GAP_MINUTES
                rej["join_delay"] = DEFAULT_JOIN_DELAY
                rej["leave_delay"] = DEFAULT_LEAVE_DELAY
                rej["max_retries"] = DEFAULT_MAX_RETRIES
                rej["retry_on_flood"] = True
                rej["log_mode"] = "round_summary"
                rej["notifications"] = True
                rej["running"] = False
                rej["paused"] = False
                rej["last_error"] = ""
                st = ensure_join_cycle_state(ud)
                st["chunk_size"] = DEFAULT_CHUNK_SIZE
                st["round_gap_minutes"] = DEFAULT_ROUND_GAP_MINUTES
                ud.save()
                log_activity(uid, "Reset Join Cycle settings")
                await _edit(query,
                            render_reset_menu(
                                ud, notice="✅  <b>Join Cycle settings reset to defaults.</b>"),
                            reset_menu_markup())
                await answer("Settings reset.")

        elif data == "reset_stats_confirm":
            rej["joined_count"] = 0
            rej["left_count"] = 0
            rej["failed_count"] = 0
            rej["flood_wait_count"] = 0
            ud.save()
            log_activity(uid, "Reset Join Cycle statistics")
            await _edit(query,
                        render_reset_menu(
                            ud, notice="✅  <b>Statistics reset to zero.</b>"),
                        reset_menu_markup())
            await answer("Statistics reset.")

        # ── Restart resume prompt ─────────────────────────────────
        elif data == "resume_all":
            ok, msg = await start_rejoin_cycle(uid, ud, context.bot)
            if not ok:
                await _edit(query,
                            render_rejoin_text(
                                ud, notice="❌  <b>Cannot resume:</b> %s" % esc(msg)),
                            rejoin_menu(ud))
                await answer("Cannot resume Join Cycle.", alert=True)
            else:
                log_activity(uid, "Join Cycle %s after restart" % msg)
                await _edit(query,
                            render_rejoin_text(ud, notice="✅  <b>Cycle resumed.</b>"),
                            rejoin_menu(ud))
                await answer("Cycle resumed.")

        elif data == "resume_stop":
            rej["running"] = False
            rej["paused"] = False
            ud.save()
            log_activity(uid, "Declined resume after restart")
            await _edit(query, render_home_text(ud), main_menu())
            await answer("Cycle remains stopped.")

        else:
            await answer("This action is no longer available.", alert=True)

    except Exception as e:
        logger.error("Button handler error: %s", e, exc_info=True)
        try:
            await _edit(query,
                        "❌  <b>Action failed</b>\n<code>%s</code>" % esc(str(e)[:180]),
                        InlineKeyboardMarkup([[InlineKeyboardButton("🔙  Back", callback_data="back_main")]]))
        except Exception:
            pass
    finally:
        if not answered:
            await answer()

# ═══════════════════════════════════════════════════════════════════
# MESSAGE INPUT HANDLING
# ═══════════════════════════════════════════════════════════════════

def _cleanup_context_sessions(context):
    sessions = []
    for key in list((context.user_data or {}).keys()):
        if key.startswith("session_"):
            client = context.user_data.pop(key, None)
            if client is not None:
                sessions.append(client)
    return sessions


async def _close_sessions(sessions):
    for client in sessions:
        try:
            disc = getattr(client, "disconnect", None)
            if callable(disc):
                res = disc()
                if hasattr(res, "__await__"):
                    await res
        except Exception:
            pass


async def _save_logged_in_account(uid, ud, context, phone, client, me, relogin):
    ss = StringSession.save(client.session)
    accs = ud.data.setdefault("acc", {})
    existing = accs.get(phone) if isinstance(accs.get(phone), dict) else {}
    info = dict(existing)
    info["ss"] = ss
    info["active"] = True
    name = ("%s %s" % (getattr(me, "first_name", "") or "",
                       getattr(me, "last_name", "") or "")).strip()
    if name:
        info["name"] = name
    if not info.get("added"):
        info["added"] = datetime.now().isoformat()
    accs[phone] = info
    ud.save()
    context.user_data["_state"] = None
    context.user_data.pop("_temp", None)
    context.user_data.pop("session_%s" % phone, None)
    await _close_sessions([client])
    text = (
        "✅  <b>Account %s!</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "📱  <code>%s</code>\n"
        "👤  %s"
        % ("Re-logged In" if relogin else "Added", esc(phone), esc(name or "—"))
    )
    await context.bot.send_message(chat_id=uid, text=text,
                                   parse_mode=ParseMode.HTML,
                                   reply_markup=accounts_menu(ud))
    log_activity(uid, "%s account %s" % ("Re-logged in" if relogin else "Added", phone))
    logger.info("%s account %s", "Re-logged in" if relogin else "Added", phone)


async def message_handler(update, context):
    """Handle private text / document inputs for the Join Cycle bot."""
    user = update.effective_user
    message = update.message
    if not user or not message:
        return None
    uid = user.id
    if not is_authorized(uid):
        return None
    chat = getattr(update, "effective_chat", None)
    if chat is not None and getattr(chat, "type", "private") != "private":
        return None

    ud = get_user_data(uid)
    state = context.user_data.get("_state") if context.user_data else None
    msg = (message.text or message.caption or "").strip()
    if not msg and not message.document and not getattr(message, "photo", None):
        return None

    def keep(next_state):
        context.user_data["_state"] = next_state
        return next_state

    def done():
        context.user_data["_state"] = None
        context.user_data.pop("_temp", None)
        return None

    async def reply(text, markup=None):
        await message.reply_text(text, parse_mode=ParseMode.HTML,
                                 reply_markup=markup,
                                 disable_web_page_preview=True)

    # ── Account login: phone ─────────────────────────────────────
    if state == PHONE:
        phone = re.sub(r"[\s\-\(\)]", "", msg)
        if not re.fullmatch(r"\+?\d{7,15}", phone):
            await reply("❌  <b>Invalid phone number.</b>\n"
                        "Send it in international format, for example:\n"
                        "<code>+919876543210</code>",
                        _cancel_markup("menu_accounts"))
            return keep(PHONE)
        client = None
        try:
            client = TelegramClient(StringSession(), API_ID, API_HASH)
            await asyncio.wait_for(client.connect(), timeout=45)
            await asyncio.wait_for(client.send_code_request(phone), timeout=45)
        except Exception as e:
            if client is not None:
                await _close_sessions([client])
            logger.warning("send_code_request failed for %s: %s", phone, e)
            await reply("❌  <b>Could not send the login code.</b>\n"
                        "<code>%s</code>\n\nCheck the number and try again."
                        % esc(_short_err(e, 160)),
                        _cancel_markup("menu_accounts"))
            return keep(PHONE)
        context.user_data["session_%s" % phone] = client
        context.user_data["_temp"] = {"phone": phone,
                                      "relogin": phone in (ud.data.get("acc") or {})}
        context.user_data["_state"] = OTP
        await reply("📱  <b>LOGIN CODE</b>\n"
                    "━━━━━━━━━━━━━━━━━━━━\n"
                    "Account: <code>%s</code>\n\n"
                    "Send the code Telegram just sent (spaces allowed):\n"
                    "<code>1 2 3 4 5 6</code>" % esc(phone),
                    _cancel_markup("menu_accounts"))
        return OTP

    # ── Account login: OTP code ──────────────────────────────────
    if state == OTP:
        temp = context.user_data.get("_temp") or {}
        phone = temp.get("phone")
        client = context.user_data.get("session_%s" % phone) if phone else None
        if not phone or client is None:
            context.user_data["_state"] = None
            context.user_data.pop("_temp", None)
            await reply("❌  <b>Login session expired.</b>\n"
                        "Start again from Accounts → Add Account or Re-login.",
                        accounts_menu(ud))
            return None
        code = re.sub(r"[\s\-]", "", msg)
        if not code.isdigit():
            await reply("❌  Send the numeric login code, e.g. <code>12345</code>.",
                        _cancel_markup("menu_accounts"))
            return keep(OTP)
        try:
            await client.sign_in(phone=phone, code=code)
            me = await client.get_me()
            await _save_logged_in_account(uid, ud, context, phone, client, me,
                                          bool(temp.get("relogin")))
            return None
        except SessionPasswordNeededError:
            context.user_data["_state"] = PASSWORD
            await reply("🔐  <b>2FA PASSWORD</b>\n"
                        "━━━━━━━━━━━━━━━━━━━━\n"
                        "This account has two-step verification enabled.\n"
                        "Send the account password:",
                        _cancel_markup("menu_accounts"))
            return PASSWORD
        except (PhoneCodeInvalidError, PhoneCodeExpiredError) as e:
            expired = isinstance(e, PhoneCodeExpiredError)
            if expired:
                sessions = _cleanup_context_sessions(context)
                await _close_sessions(sessions)
                done()
                await reply("❌  <b>Code expired.</b>\n"
                            "Start again from Accounts → Add Account.",
                            accounts_menu(ud))
                return None
            await reply("❌  <b>Invalid code.</b>\n"
                        "Check the code and send it again (or /cancel).",
                        _cancel_markup("menu_accounts"))
            return keep(OTP)
        except Exception as e:
            logger.warning("OTP sign-in failed for %s: %s", phone, e)
            await reply("❌  <b>Login failed:</b> <code>%s</code>\n"
                        "Try the code again or /cancel." % esc(_short_err(e, 160)),
                        _cancel_markup("menu_accounts"))
            return keep(OTP)

    # ── Account login: 2FA password ──────────────────────────────
    if state == PASSWORD:
        temp = context.user_data.get("_temp") or {}
        phone = temp.get("phone")
        client = context.user_data.get("session_%s" % phone) if phone else None
        if not phone or client is None:
            context.user_data["_state"] = None
            context.user_data.pop("_temp", None)
            await reply("❌  <b>Login session expired.</b>\n"
                        "Start again from Accounts → Add Account or Re-login.",
                        accounts_menu(ud))
            return None
        try:
            await client.sign_in(phone=phone, password=msg)
            me = await client.get_me()
            await _save_logged_in_account(uid, ud, context, phone, client, me,
                                          bool(temp.get("relogin")))
            return None
        except Exception as e:
            logger.warning("2FA sign-in failed for %s: %s", phone, e)
            await reply("❌  <b>Password rejected:</b> <code>%s</code>\n"
                        "Send the password again or /cancel." % esc(_short_err(e, 160)),
                        _cancel_markup("menu_accounts"))
            return keep(PASSWORD)

    # ── Proxy input ──────────────────────────────────────────────
    if state == PROXY_HOST:
        if msg.strip().lower() == "off":
            proxy = ud.data.setdefault("proxy", default_proxy_data())
            proxy["enabled"] = False
            ud.save()
            log_activity(uid, "Proxy disabled")
            done()
            await reply("🌐  <b>Proxy disabled.</b>", settings_menu(ud))
            return None
        parts = msg.split()
        if len(parts) < 2:
            await reply("❌  <b>Invalid proxy format.</b>\n"
                        "Use <code>host port</code> or "
                        "<code>host port username password</code>,\n"
                        "or send <code>off</code> to disable.",
                        proxy_prompt_menu())
            return keep(PROXY_HOST)
        host = parts[0]
        try:
            port = int(parts[1])
            if not (1 <= port <= 65535):
                raise ValueError("port range")
        except Exception:
            await reply("❌  <b>Invalid port.</b> Use a number between 1 and 65535.\n"
                        "Format: <code>host port</code> or "
                        "<code>host port username password</code>.",
                        proxy_prompt_menu())
            return keep(PROXY_HOST)
        proxy = ud.data.setdefault("proxy", default_proxy_data())
        proxy["host"] = host
        proxy["port"] = port
        proxy["type"] = "socks5"
        if len(parts) >= 4:
            proxy["username"] = parts[2]
            proxy["password"] = parts[3]
        else:
            proxy["username"] = ""
            proxy["password"] = ""
        proxy["enabled"] = True
        ud.save()
        log_activity(uid, "Proxy enabled: %s:%d" % (host, port))
        done()
        await reply("✅  <b>Proxy enabled.</b>\n<code>%s:%d</code>"
                    % (esc(host), port), settings_menu(ud))
        return None

    # ── Join Cycle setting inputs ────────────────────────────────
    if state in (SET_CHUNK_SIZE, SET_ROUND_GAP, SET_JOIN_DELAY,
                 SET_LEAVE_DELAY, SET_MAX_RETRIES):
        raw = msg.strip().lower()
        raw = raw.replace("minutes", "").replace("minute", "").replace("min", "")
        raw = raw.replace("seconds", "").replace("second", "").replace("sec", "")
        raw = raw.replace("m", "") if state == SET_ROUND_GAP else raw
        raw = raw.replace("s", "") if state in (SET_JOIN_DELAY, SET_LEAVE_DELAY) else raw
        try:
            value = int(raw.strip())
        except Exception:
            value = None
        if state == SET_CHUNK_SIZE:
            lo, hi, field, label = 1, 10, "chunk_size", "Chunk size"
            ok_text = "Chunk size set to <b>%d</b>." % (value or 0)
            err_text = "❌  Invalid chunk size. Range <b>1–10</b>. Try again:"
        elif state == SET_ROUND_GAP:
            lo, hi, field, label = 1, 120, "round_gap_minutes", "Round gap"
            ok_text = "Round gap set to <b>%dm</b>." % (value or 0)
            err_text = "❌  Invalid round gap. Range <b>1–120 minutes</b>. Try again:"
        elif state == SET_JOIN_DELAY:
            lo, hi, field, label = 1, 60, "join_delay", "Join delay"
            ok_text = "Join delay set to <b>%ds</b>." % (value or 0)
            err_text = "❌  Invalid join delay. Range <b>1–60 seconds</b>. Try again:"
        elif state == SET_LEAVE_DELAY:
            lo, hi, field, label = 1, 60, "leave_delay", "Leave delay"
            ok_text = "Leave delay set to <b>%ds</b>." % (value or 0)
            err_text = "❌  Invalid leave delay. Range <b>1–60 seconds</b>. Try again:"
        else:
            lo, hi, field, label = 0, 5, "max_retries", "Max retries"
            ok_text = "Max retries set to <b>%d</b>." % (value if value is not None else 0)
            err_text = "❌  Invalid max retries. Range <b>0–5</b>. Try again:"
        if value is None or not (lo <= value <= hi):
            await reply(err_text, _cancel_markup("rejoin_settings"))
            return keep(state)
        rej = ud.data.setdefault("rej", {})
        rej[field] = value
        if field == "chunk_size":
            ensure_join_cycle_state(ud)["chunk_size"] = value
        elif field == "round_gap_minutes":
            ensure_join_cycle_state(ud)["round_gap_minutes"] = value
        ud.save()
        log_activity(uid, "%s: %s" % (label, value))
        done()
        await reply("✅  <b>%s</b>" % ok_text, rejoin_settings_menu(ud))
        return None

    # ── Log channel input: validate BEFORE saving ────────────────
    if state == SET_LOG_CHANNEL:
        raw = msg.strip()
        low = raw.lower()
        if "t.me/+" in low or "joinchat" in low:
            await reply("❌  <b>Invite links are not supported.</b>\n"
                        "Send a numeric channel ID (e.g. <code>-1001234567890</code>) "
                        "or <code>@channelusername</code>.\n\n"
                        "Nothing was saved. Try again or /cancel.",
                        _cancel_markup("rejoin_log_settings"))
            return keep(SET_LOG_CHANNEL)
        chat_id = parse_log_channel(raw)
        if chat_id is None:
            await reply("❌  <b>Invalid channel.</b>\n"
                        "Send a numeric ID like <code>-1001234567890</code> "
                        "or a public username like <code>@mychannel</code>.\n\n"
                        "Nothing was saved. Try again or /cancel.",
                        _cancel_markup("rejoin_log_settings"))
            return keep(SET_LOG_CHANNEL)
        normalized = str(chat_id)
        ok, err = await validate_log_channel(context.bot, chat_id, test_send=True)
        if not ok:
            logger.warning("Log channel rejected for %s: %s (%s)",
                           uid, normalized, err)
            await reply("❌  <b>Log channel rejected — nothing was saved.</b>\n"
                        "━━━━━━━━━━━━━━━━━━━━\n"
                        "Channel: <code>%s</code>\n"
                        "Reason: %s\n\n"
                        "The bot must be an administrator in the channel with "
                        "permission to post messages, and the channel must be "
                        "accessible to the bot.\n\n"
                        "Send another channel ID / username, or /cancel."
                        % (esc(normalized), esc(err)),
                        _cancel_markup("rejoin_log_settings"))
            return keep(SET_LOG_CHANNEL)
        rej = ud.data.setdefault("rej", {})
        rej["log_channel_id"] = normalized
        rej["log_channel_ok"] = True
        ud.save()
        log_activity(uid, "Verified log channel: %s" % normalized)
        done()
        await reply("✅  <b>Log channel verified and saved.</b>\n"
                    "━━━━━━━━━━━━━━━━━━━━\n"
                    "📢  <code>%s</code>\n\n"
                    "A real test message was posted successfully.\n"
                    "Round logs will be sent here when Notifications are ON."
                    % esc(normalized), log_settings_menu(ud))
        return None

    # ── Account profile: name / bio / photo ───────────────────────
    if state in (ACC_NAME, ACC_BIO, ACC_PHOTO):
        temp = context.user_data.get("_temp") or {}
        phone = temp.get("phone")
        accs = ud.data.get("acc") or {}
        info = accs.get(phone) if isinstance(accs.get(phone), dict) else None
        if not phone or info is None:
            done()
            await reply("❌  <b>Account not found.</b> Open Accounts → Manage first.",
                        accounts_menu(ud))
            return None
        back_markup = account_manage_menu(phone)
        if state == ACC_NAME:
            new_name = msg.strip()
            if not new_name:
                await reply("✏️  Send the new name as text, or /cancel.",
                            _cancel_markup("accm_%s" % phone))
                return keep(ACC_NAME)
            parts = new_name.split(None, 1)
            first_name = parts[0][:64]
            last_name = parts[1][:64] if len(parts) > 1 else ""

            async def _set_name(client):
                await client(UpdateProfileRequest(
                    first_name=first_name, last_name=last_name))

            try:
                await _run_with_account(phone, ud, _set_name)
            except Exception as e:
                await reply("❌  <b>Could not set name:</b> <code>%s</code>\n"
                            "Try again or /cancel." % esc(_short_err(e, 140)),
                            _cancel_markup("accm_%s" % phone))
                return keep(ACC_NAME)
            info["name"] = ("%s %s" % (first_name, last_name)).strip()
            ud.save()
            log_activity(uid, "Set name for %s" % phone)
            done()
            await reply(render_account_manage_text(
                ud, phone, notice="✅  <b>Name updated on Telegram.</b>"),
                back_markup)
            return None
        if state == ACC_BIO:
            new_bio = msg.strip()
            if not new_bio:
                await reply("📝  Send the bio text, or /cancel.",
                            _cancel_markup("accm_%s" % phone))
                return keep(ACC_BIO)
            if len(new_bio) > 140:
                await reply("❌  <b>Bio is too long</b> (%d characters, max 140)."
                            % len(new_bio),
                            _cancel_markup("accm_%s" % phone))
                return keep(ACC_BIO)

            async def _set_bio(client):
                await client(UpdateProfileRequest(about=new_bio))

            try:
                await _run_with_account(phone, ud, _set_bio)
            except Exception as e:
                await reply("❌  <b>Could not set bio:</b> <code>%s</code>\n"
                            "Telegram may reject it for length/format. Try again or /cancel."
                            % esc(_short_err(e, 140)),
                            _cancel_markup("accm_%s" % phone))
                return keep(ACC_BIO)
            info["bio"] = new_bio
            ud.save()
            log_activity(uid, "Set bio for %s" % phone)
            done()
            await reply(render_account_manage_text(
                ud, phone, notice="✅  <b>Bio updated on Telegram.</b>"),
                back_markup)
            return None
        # ACC_PHOTO
        raw_photo = None
        try:
            photos = getattr(message, "photo", None) or []
            if photos:
                tg_file = await photos[-1].get_file()
                raw_photo = bytes(await tg_file.download_as_bytearray())
            elif message.document:
                mime = (getattr(message.document, "mime_type", "") or "").lower()
                fname = (getattr(message.document, "file_name", "") or "").lower()
                if mime.startswith("image/") or fname.endswith(
                        (".jpg", ".jpeg", ".png", ".webp")):
                    tg_file = await message.document.get_file()
                    raw_photo = bytes(await tg_file.download_as_bytearray())
        except Exception as e:
            await reply("❌  <b>Could not read the photo:</b> <code>%s</code>"
                        % esc(_short_err(e, 140)),
                        _cancel_markup("accm_%s" % phone))
            return keep(ACC_PHOTO)
        if not raw_photo:
            await reply("🖼️  Please send a <b>photo</b> (or an image file), or /cancel.",
                        _cancel_markup("accm_%s" % phone))
            return keep(ACC_PHOTO)

        async def _set_photo(client):
            uploaded = await client.upload_file(io.BytesIO(raw_photo))
            await client(UploadProfilePhotoRequest(uploaded))

        try:
            await _run_with_account(phone, ud, _set_photo)
        except Exception as e:
            await reply("❌  <b>Could not set DP:</b> <code>%s</code>\n"
                        "Try another image or /cancel." % esc(_short_err(e, 140)),
                        _cancel_markup("accm_%s" % phone))
            return keep(ACC_PHOTO)
        info["has_photo"] = True
        ud.save()
        log_activity(uid, "Set DP for %s" % phone)
        done()
        await reply(render_account_manage_text(
            ud, phone, notice="✅  <b>Profile photo updated on Telegram.</b>"),
            back_markup)
        return None

    # ── Link Filter: text links / file import / custom minimum ────
    if state == FILTER_LINKS:
        raw = message.text or message.caption or ""
        if len(raw) >= 3900:
            done()
            await reply(
                "⚠️  <b>Message is too long for Telegram.</b>\n"
                "Badi list ke liye <b>Import .txt file</b> use karo.",
                InlineKeyboardMarkup([
                    [InlineKeyboardButton("📂  Import .txt", callback_data="linkfilter_import")],
                    [InlineKeyboardButton("🔙  Back to Link Filter", callback_data="menu_linkfilter")],
                ]))
            return None
        links = normalize_link(raw)
        if not links:
            await reply("❌  <b>No valid Telegram links found.</b>\n"
                        "Try again or /cancel.", _cancel_markup("menu_linkfilter"))
            return keep(FILTER_LINKS)
        added = _add_filter_links(ud, links)
        ud.save()
        done()
        total = len((ud.data.get("rej") or {}).get("filter_links") or [])
        notice = ("✅  <b>Added %d new link(s).</b>\n"
                  "Total filter links: <b>%d</b>." % (added, total))
        log_activity(uid, "Link filter: added %d links (total %d)" % (added, total))
        await reply(render_link_filter_text(ud, notice=notice),
                    link_filter_menu(ud))
        return None

    if state == FILTER_FILE:
        if not message.document:
            await reply("📂  Please upload a <code>.txt</code> file with links, "
                        "or /cancel.", _cancel_markup("menu_linkfilter"))
            return keep(FILTER_FILE)
        if (getattr(message.document, "file_size", 0) or 0) > 20 * 1024 * 1024:
            await reply("❌  <b>File is too large.</b> Split it and upload again.",
                        _cancel_markup("menu_linkfilter"))
            return keep(FILTER_FILE)
        try:
            tg_file = await message.document.get_file()
            raw_bytes = await tg_file.download_as_bytearray()
            text = decode_link_file(raw_bytes)
        except Exception as e:
            await reply("❌  <b>Could not read the file.</b>\n<code>%s</code>"
                        % esc(_short_err(e, 140)), _cancel_markup("menu_linkfilter"))
            return keep(FILTER_FILE)
        links = normalize_link(text)
        if not links:
            mentions = (text.lower().count("t.me")
                        + text.lower().count("telegram.me"))
            await reply(
                "❌  <b>No valid links found in the file.</b>\n"
                "Scanned %d characters, found %d <code>t.me</code> mention(s). "
                "Plain .txt file with joinable links upload karo, ya /cancel."
                % (len(text), mentions),
                _cancel_markup("menu_linkfilter"))
            return keep(FILTER_FILE)
        added = _add_filter_links(ud, links)
        ud.save()
        done()
        total = len((ud.data.get("rej") or {}).get("filter_links") or [])
        notice = ("✅  <b>Imported %d link(s), added %d new.</b>\n"
                  "Total filter links: <b>%d</b>." % (len(links), added, total))
        log_activity(uid, "Link filter import: %d links (added %d, total %d)"
                     % (len(links), added, total))
        await reply(render_link_filter_text(ud, notice=notice),
                    link_filter_menu(ud))
        return None

    if state == FILTER_MIN:
        digits = re.sub(r"[^\d]", "", msg or "")
        try:
            value = int(digits)
            if not (0 <= value <= 100000000):
                raise ValueError("range")
        except Exception:
            await reply("❌  <b>Invalid number.</b> Sirf digits bhejo, jaise "
                        "<code>2000</code>, ya /cancel.",
                        _cancel_markup("menu_linkfilter"))
            return keep(FILTER_MIN)
        rej = ud.data.setdefault("rej", {})
        rej["filter_min_members"] = value
        ud.save()
        log_activity(uid, "Link filter custom min: %d" % value)
        done()
        await reply(render_link_filter_text(
            ud, notice="🎯  <b>Min members set: %d+</b>" % value),
            link_filter_menu(ud))
        return None

    # ── Links: manual text input ─────────────────────────────────
    if state == SEND_LINKS:
        raw = message.text or message.caption or ""
        if len(raw) >= 3900:
            done()
            await reply(
                "⚠️  <b>Message is too long for Telegram.</b>\n"
                "Telegram truncates text messages at 4096 characters, so a large "
                "link list pasted here would be cut off.\n\n"
                "Please upload a <code>.txt</code> file via <b>Import File</b>.",
                InlineKeyboardMarkup([
                    [InlineKeyboardButton("📂  Import File", callback_data="rejoin_import_file")],
                    [InlineKeyboardButton("🔙  Back to Links", callback_data="rejoin_links")],
                ]))
            return None
        links = normalize_link(raw)
        if not links:
            await reply("❌  <b>No valid Telegram links found.</b>\n"
                        "Send links like <code>https://t.me/groupname</code>, "
                        "<code>t.me/+invitehash</code> or <code>@groupname</code>.\n\n"
                        "Try again or /cancel.", _cancel_markup("rejoin_links"))
            return keep(SEND_LINKS)
        added = _add_approved_links(ud, links)
        ud.save()
        done()
        total = len((ud.data.get("rej") or {}).get("approved") or [])
        if added:
            notice = ("✅  <b>Added %d new link(s).</b>\nTotal approved: <b>%d</b>."
                      % (added, total))
            log_activity(uid, "Added %d links (total %d)" % (added, total))
        else:
            notice = ("ℹ️  <b>All links were already approved.</b>\n"
                      "Total approved: <b>%d</b>." % total)
        txt, kb = render_links_screen(ud, 0, notice=notice)
        await reply(txt, kb)
        return None

    # ── Links: file import ───────────────────────────────────────
    # A plain .txt document is accepted even outside the import state, so
    # sending the file can never be silently ignored because a state expired.
    if state == WAIT_FILE or (state is None and message.document
                               and _is_text_link_document(message.document)):
        if not message.document:
            await reply("📂  Please upload a <code>.txt</code> file with links, "
                        "or /cancel.", _cancel_markup("rejoin_links"))
            return keep(WAIT_FILE)
        if (getattr(message.document, "file_size", 0) or 0) > 20 * 1024 * 1024:
            await reply("❌  <b>File is too large.</b>\n"
                        "Telegram bot downloads are limited to 20 MB. "
                        "Split the file into smaller parts and upload again.",
                        _cancel_markup("rejoin_links"))
            return keep(WAIT_FILE)
        try:
            tg_file = await message.document.get_file()
            raw_bytes = await tg_file.download_as_bytearray()
            text = decode_link_file(raw_bytes)
        except Exception as e:
            await reply("❌  <b>Could not read the file.</b>\n<code>%s</code>"
                        % esc(_short_err(e, 140)), _cancel_markup("rejoin_links"))
            return keep(WAIT_FILE)
        links = normalize_link(text)
        if not links:
            mentions = (text.lower().count("t.me")
                        + text.lower().count("telegram.me"))
            await reply(
                "❌  <b>No valid links found in the file.</b>\n"
                "Scanned %d characters, found %d <code>t.me</code> mention(s).\n\n"
                "Upload a plain <code>.txt</code> file with one joinable link "
                "per line, for example:\n"
                "<code>https://t.me/groupname</code>\n"
                "<code>https://t.me/+invitehash</code>\n"
                "<code>@groupname</code>\n\n"
                "A PDF renamed to .txt, a scanned/image file, or text without "
                "Telegram links will land here. Extract the text first, or "
                "/cancel."
                % (len(text), mentions),
                _cancel_markup("rejoin_links"))
            return keep(WAIT_FILE)
        added = _add_approved_links(ud, links)
        ud.save()
        done()
        total = len((ud.data.get("rej") or {}).get("approved") or [])
        if added:
            notice = ("✅  <b>Imported %d link(s), added %d new.</b>\n"
                      "Total approved: <b>%d</b>.\n"
                      "Tip: members/type filter chahiye ho to <b>Link Filter</b> "
                      "section se alag scan karke output .txt le lo."
                      % (len(links), added, total))
            log_activity(uid, "Imported %d links (added %d, total %d)"
                         % (len(links), added, total))
        else:
            notice = ("ℹ️  <b>All links in the file were already approved.</b>\n"
                      "Total approved: <b>%d</b>." % total)
        txt, kb = render_links_screen(ud, 0, notice=notice)
        await reply(txt, kb)
        return None

    # ── Authorized user input ────────────────────────────────────
    if state == AUTH_USER_ADD:
        if uid != OWNER_ID:
            done()
            await reply("❌  Only the owner can add authorized users.",
                        settings_menu(ud))
            return None
        try:
            new_uid = int(msg.strip())
            if new_uid <= 0:
                raise ValueError("negative")
        except Exception:
            await reply("❌  Invalid user ID. Send a numeric Telegram user ID:",
                        _cancel_markup("auth_users"))
            return keep(AUTH_USER_ADD)
        if new_uid in AUTHORIZED_USERS or new_uid == OWNER_ID:
            done()
            txt, kb = render_auth_users_screen()
            await reply("ℹ️  User <code>%s</code> is already authorized.\n\n%s"
                        % (new_uid, txt), kb)
            return None
        AUTHORIZED_USERS.add(new_uid)
        save_authorized_users()
        log_activity(OWNER_ID, "Added authorized user: %s" % new_uid)
        done()
        txt, kb = render_auth_users_screen()
        await reply("✅  Authorized user <code>%s</code> added.\n\n%s"
                    % (new_uid, txt), kb)
        return None

    return None


# ═══════════════════════════════════════════════════════════════════
# COMMANDS
# ═══════════════════════════════════════════════════════════════════

async def start_cmd(update, context):
    if not update.message or not update.effective_user:
        return
    uid = update.effective_user.id
    if not is_authorized(uid):
        await update.message.reply_text(
            "⛔  Unauthorized. Ask the bot owner for access.",
            parse_mode=ParseMode.HTML)
        return
    sessions = _cleanup_context_sessions(context)
    await _close_sessions(sessions)
    if context.user_data is not None:
        context.user_data["_state"] = None
        context.user_data.pop("_temp", None)
    ud = get_user_data(uid)
    await update.message.reply_text(
        render_home_text(ud), parse_mode=ParseMode.HTML,
        reply_markup=main_menu(), disable_web_page_preview=True)
    log_activity(uid, "Opened main menu")


async def stats_cmd(update, context):
    if not update.message or not update.effective_user:
        return
    uid = update.effective_user.id
    if not is_authorized(uid):
        return
    ud = get_user_data(uid)
    await update.message.reply_text(
        render_stats_text(ud), parse_mode=ParseMode.HTML,
        reply_markup=stats_menu(), disable_web_page_preview=True)


async def cancel_cmd(update, context):
    if not update.message or not update.effective_user:
        return
    uid = update.effective_user.id
    if not is_authorized(uid):
        return
    sessions = _cleanup_context_sessions(context)
    await _close_sessions(sessions)
    if context.user_data is not None:
        context.user_data["_state"] = None
        context.user_data.pop("_temp", None)
    await update.message.reply_text("❌  Cancelled.", parse_mode=ParseMode.HTML,
                                    reply_markup=main_menu())


async def adduser_cmd(update, context):
    if not update.message or not update.effective_user:
        return
    if update.effective_user.id != OWNER_ID:
        await update.message.reply_text("❌  Only the owner can add users.",
                                        parse_mode=ParseMode.HTML)
        return
    args = getattr(context, "args", None) or []
    if not args:
        await update.message.reply_text("Usage: <code>/adduser &lt;user_id&gt;</code>",
                                        parse_mode=ParseMode.HTML)
        return
    try:
        new_uid = int(args[0])
        if new_uid <= 0:
            raise ValueError
    except Exception:
        await update.message.reply_text("❌  Invalid user ID.",
                                        parse_mode=ParseMode.HTML)
        return
    if new_uid in AUTHORIZED_USERS or new_uid == OWNER_ID:
        await update.message.reply_text(
            "⚠️  User <code>%s</code> is already authorized." % new_uid,
            parse_mode=ParseMode.HTML)
        return
    AUTHORIZED_USERS.add(new_uid)
    save_authorized_users()
    log_activity(OWNER_ID, "Added authorized user: %s" % new_uid)
    await update.message.reply_text(
        "✅  Authorized user <code>%s</code> added." % new_uid,
        parse_mode=ParseMode.HTML)


async def removeuser_cmd(update, context):
    if not update.message or not update.effective_user:
        return
    if update.effective_user.id != OWNER_ID:
        await update.message.reply_text("❌  Only the owner can remove users.",
                                        parse_mode=ParseMode.HTML)
        return
    args = getattr(context, "args", None) or []
    if not args:
        await update.message.reply_text("Usage: <code>/removeuser &lt;user_id&gt;</code>",
                                        parse_mode=ParseMode.HTML)
        return
    try:
        target = int(args[0])
    except Exception:
        await update.message.reply_text("❌  Invalid user ID.",
                                        parse_mode=ParseMode.HTML)
        return
    if target not in AUTHORIZED_USERS:
        await update.message.reply_text(
            "⚠️  User <code>%s</code> is not authorized." % target,
            parse_mode=ParseMode.HTML)
        return
    AUTHORIZED_USERS.discard(target)
    save_authorized_users()
    log_activity(OWNER_ID, "Removed authorized user: %s" % target)
    await update.message.reply_text(
        "✅  Removed user <code>%s</code>." % target,
        parse_mode=ParseMode.HTML)


async def listusers_cmd(update, context):
    if not update.message or not update.effective_user:
        return
    if update.effective_user.id != OWNER_ID:
        await update.message.reply_text("❌  Only the owner can list users.",
                                        parse_mode=ParseMode.HTML)
        return
    if not AUTHORIZED_USERS:
        body = "<i>No additional authorized users.</i>"
    else:
        body = "\n".join("<code>%s</code>" % u for u in sorted(AUTHORIZED_USERS))
    await update.message.reply_text(
        "👥  <b>AUTHORIZED USERS</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        "👑  Owner: <code>%s</code>\n\n%s" % (OWNER_ID, body),
        parse_mode=ParseMode.HTML)


async def backup_cmd(update, context):
    if not update.message or not update.effective_user:
        return
    if not is_authorized(update.effective_user.id):
        return
    uid = update.effective_user.id
    try:
        entries = {}
        export_keys = getattr(STORAGE, "export_keys", None)
        if callable(export_keys):
            try:
                entries.update(await export_keys("user:%d:" % uid))
            except Exception as e:
                logger.warning("backup user keys failed: %s", e)
            try:
                entries.update(await export_keys("logs:%d" % uid))
            except Exception as e:
                logger.warning("backup log keys failed: %s", e)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for key, raw in entries.items():
                if key == "user:%d:data" % uid:
                    name = "%d_data.json" % uid
                elif key == "logs:%d" % uid:
                    name = "%d_activity.log" % uid
                else:
                    name = key.replace(":", "_") + ".bin"
                z.writestr(name, raw)
            if not entries and DATA_DIR.exists():
                for f in DATA_DIR.glob("%s_*" % uid):
                    if f.is_file():
                        z.write(f, arcname=f.name)
        buf.seek(0)
        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        await update.message.reply_document(
            document=buf,
            filename="join_cycle_backup_%s_%s.zip" % (uid, stamp),
            caption="🗄️  Backup of bot data. Use /restore in reply to this file.")
        log_activity(uid, "Created backup")
    except Exception as e:
        await update.message.reply_text(
            "❌  Backup failed: <code>%s</code>" % esc(_short_err(e, 160)),
            parse_mode=ParseMode.HTML)


async def restore_cmd(update, context):
    if not update.message or not update.effective_user:
        return
    if not is_authorized(update.effective_user.id):
        return
    uid = update.effective_user.id
    msg = update.message
    doc = getattr(msg, "document", None)
    if not doc:
        await msg.reply_text("📦  Reply to a backup zip with /restore.",
                             parse_mode=ParseMode.HTML)
        return
    try:
        tg = await doc.get_file()
        raw = bytes(await tg.download_as_bytearray())
        n = 0
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            for name in z.namelist():
                if "/" in name or "\\" in name:
                    continue
                if not name.startswith("%s_" % uid):
                    continue
                data = z.read(name)
                if name.endswith("_data.json"):
                    obj = json.loads(data.decode("utf-8"))
                    (DATA_DIR / name).write_bytes(data)
                    put_async = getattr(STORAGE, "put_json_async", None)
                    try:
                        if callable(put_async):
                            await put_async("user:%d:data" % uid, obj)
                        else:
                            STORAGE.put_json("user:%d:data" % uid, obj)
                    except Exception as e:
                        logger.warning("restore storage user data: %s", e)
                    n += 1
                elif name.endswith(".log"):
                    (DATA_DIR / name).write_bytes(data)
                    put_bytes = getattr(STORAGE, "put_bytes", None)
                    if callable(put_bytes):
                        try:
                            await put_bytes("logs:%d" % uid, data, "text/plain")
                        except Exception as e:
                            logger.warning("restore storage log: %s", e)
                    n += 1
        USER_DATA_CACHE.pop(uid, None)
        ud = get_user_data(uid)
        await msg.reply_text(
            "✅  <b>Restore complete</b> — %d file(s).\n"
            "👤 Accounts: %d  •  📋 Approved links: %d"
            % (n, len(ud.data.get("acc", {})),
               len(ud.data.get("rej", {}).get("approved", []))),
            parse_mode=ParseMode.HTML)
        log_activity(uid, "Restored backup")
    except Exception as e:
        await msg.reply_text("❌  Restore failed: <code>%s</code>"
                             % esc(_short_err(e, 160)), parse_mode=ParseMode.HTML)


async def storage_cmd(update, context):
    if not update.message or not update.effective_user:
        return
    if not is_authorized(update.effective_user.id):
        return
    args = getattr(context, "args", None) or []
    arg = (args[0] if args else "").lower()
    if arg in ("reconnect", "retry", "init"):
        await update.message.reply_text("🔄  Reconnecting Telegram storage...",
                                        parse_mode=ParseMode.HTML)
        ok = False
        try:
            ok = await STORAGE.initialize(context.bot)
        except Exception as e:
            STORAGE.last_error = _short_err(e, 160)
        await update.message.reply_text(
            "✅  Storage connected." if ok else
            "❌  Storage failed: <code>%s</code>"
            % esc(getattr(STORAGE, "last_error", "") or "unknown"),
            parse_mode=ParseMode.HTML)
        return
    st = STORAGE.status() if hasattr(STORAGE, "status") else {}
    st = st or {}
    available = st.get("available")
    enabled = st.get("enabled", True)
    flags = "🟢  ONLINE" if available else ("🟡  DISABLED" if not enabled else "🔴  OFFLINE")
    last_sync = st.get("last_sync")
    age = "—"
    if last_sync:
        age = "%ds ago" % max(0, int(time.time() - last_sync))
    txt = (
        "🗄️  <b>TELEGRAM STORAGE</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "Status: <b>%s</b>\n"
        "Channel: <code>%s</code>\n"
        "Namespace: <code>%s</code>\n"
        "Keys: %s  •  Version: %s\n"
        "Pending: %s  •  Chunk: %s bytes\n"
        "Last sync: %s"
        % (flags, esc(st.get("channel", "—")),
           esc(st.get("namespace", "—")), st.get("keys", 0),
           st.get("version", 0), st.get("pending", 0),
           st.get("chunk_size", 0), age)
    )
    if st.get("last_error"):
        txt += "\n\n⚠️  <code>%s</code>" % esc(str(st["last_error"])[:200])
    else:
        txt += "\n\nUse /storage reconnect if storage is offline."
    await update.message.reply_text(txt, parse_mode=ParseMode.HTML)


# ═══════════════════════════════════════════════════════════════════
# STARTUP / RESUME / KEEP-ALIVE / MAIN
# ═══════════════════════════════════════════════════════════════════

async def check_resume_tasks(app):
    """After a restart, ask only about saved Join Cycle runs."""
    await asyncio.sleep(3)
    records = {}
    try:
        keys = STORAGE.list_keys("user:") if hasattr(STORAGE, "list_keys") else []
    except Exception:
        keys = []
    for key in keys:
        if not key.endswith(":data"):
            continue
        try:
            uid = int(key.split(":")[1])
        except Exception:
            continue
        try:
            data = STORAGE.get_json(key)
        except Exception:
            data = None
        if isinstance(data, dict):
            records[uid] = data
    local_only = False
    if not records and DATA_DIR.exists():
        local_only = True
        files = sorted(DATA_DIR.glob("*_data.json"),
                       key=lambda x: x.stat().st_mtime, reverse=True)
        for f in files:
            if not f.stem.isdigit():
                continue
            try:
                with open(f, encoding="utf-8") as fh:
                    records[int(f.stem)] = json.load(fh)
            except Exception:
                continue
    for uid, data in records.items():
        if not is_authorized(uid):
            continue
        try:
            if local_only:
                put_async = getattr(STORAGE, "put_json_async", None)
                try:
                    if callable(put_async):
                        await put_async("user:%d:data" % uid, data)
                    else:
                        STORAGE.put_json("user:%d:data" % uid, data)
                except Exception as e:
                    logger.warning("migrate local user %s: %s", uid, e)
            rej_saved = (data or {}).get("rej", {}) or {}
            if not (rej_saved.get("running") and not rej_saved.get("paused")):
                continue
            st_saved = rej_saved.get("cycle_state") or {}
            label = "🔄 Rejoin Cycle"
            if st_saved.get("round_no"):
                label += " — round #%s" % st_saved.get("round_no")
            kb = InlineKeyboardMarkup([
                [InlineKeyboardButton("✅  Yes, Resume", callback_data="resume_all")],
                [InlineKeyboardButton("❌  No, Keep Stopped", callback_data="resume_stop")],
            ])
            await app.bot.send_message(
                chat_id=uid,
                text=("🤖  <b>Bot Restarted!</b>\n"
                      "━━━━━━━━━━━━━━━━━━━━\n"
                      "Join Cycle was running before the restart:\n\n"
                      "• %s\n\n"
                      "Resume it now?" % esc(label)),
                parse_mode=ParseMode.HTML,
                reply_markup=kb)
        except Exception as e:
            logger.error("Resume check for %s failed: %s", uid, e)


async def _storage_retry(app):
    for _ in range(60):
        await asyncio.sleep(60)
        if getattr(STORAGE, "available", False):
            return
        try:
            if await STORAGE.initialize(app.bot):
                logger.info("Telegram storage connected after retry")
                return
        except Exception as e:
            logger.warning("storage retry failed: %s", e)


def _start_keep_alive():
    """Bind $PORT for Render health checks + self-ping to avoid sleep."""
    port = os.environ.get("PORT")
    if not port:
        logger.info("PORT not set — keep-alive disabled (local mode)")
        return
    import threading
    import urllib.request
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class _Health(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path in ("/", "/health", "/healthz"):
                body = b"ok"
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(404)
                self.end_headers()

        def log_message(self, *args):
            pass

    try:
        srv = ThreadingHTTPServer(("0.0.0.0", int(port)), _Health)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        logger.info("Keep-alive HTTP server on 0.0.0.0:%s", port)
    except Exception as e:
        logger.error("Keep-alive server failed: %s", e)

    ext = (os.environ.get("SELF_PING_URL")
           or os.environ.get("RENDER_EXTERNAL_URL")
           or os.environ.get("RENDER_WEB_URL") or "")
    if not ext and os.environ.get("RENDER_EXTERNAL_HOSTNAME"):
        ext = "https://" + os.environ["RENDER_EXTERNAL_HOSTNAME"]
    url = (ext.rstrip("/") + "/health") if ext else "http://127.0.0.1:%s/health" % port
    interval = max(60, _env_int("SELF_PING_INTERVAL", 600))

    def _pinger():
        while True:
            time.sleep(interval)
            try:
                with urllib.request.urlopen(url, timeout=15) as r:
                    r.read(1)
                logger.debug("self-ping ok %s", url)
            except Exception as e:
                logger.warning("self-ping fail %s: %s", url, e)

    threading.Thread(target=_pinger, daemon=True).start()
    logger.info("Self-ping keep-alive started: %s every %ss", url, interval)


def main():
    _start_keep_alive()
    if not (os.environ.get("STORAGE_NAMESPACE") or "").strip():
        STORAGE.namespace = "bot-%s" % hashlib.sha256(
            BOT_TOKEN.encode()).hexdigest()[:10]
    if not (os.environ.get("STORAGE_CHANNEL_ID") or "").strip():
        logger.warning("STORAGE_CHANNEL_ID not set — Telegram storage disabled")

    async def _post_init(application):
        try:
            ok = await STORAGE.initialize(application.bot)
            if ok:
                cfg = STORAGE.get_json("config:api")
                if isinstance(cfg, dict) and cfg:
                    apply_api_config(cfg)
                logger.info("Telegram storage online: %s", STORAGE.status())
            else:
                logger.error("Telegram storage OFFLINE: %s",
                             getattr(STORAGE, "last_error", "unknown"))
                application.create_task(_storage_retry(application))
        except Exception as e:
            logger.error("Storage init crash: %s", e)
            application.create_task(_storage_retry(application))
        application.create_task(check_resume_tasks(application))

    async def _post_shutdown(application):
        try:
            await asyncio.wait_for(STORAGE.flush(), timeout=25)
            logger.info("Telegram storage flushed on shutdown")
        except Exception as e:
            logger.error("Storage flush on shutdown failed: %s", e)

    app = (Application.builder()
           .token(BOT_TOKEN)
           .read_timeout(120)
           .write_timeout(120)
           .media_write_timeout(120)
           .connect_timeout(30)
           .pool_timeout(10)
           .post_init(_post_init)
           .post_shutdown(_post_shutdown)
           .build())

    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("stats", stats_cmd))
    app.add_handler(CommandHandler("cancel", cancel_cmd))
    app.add_handler(CommandHandler("adduser", adduser_cmd))
    app.add_handler(CommandHandler("removeuser", removeuser_cmd))
    app.add_handler(CommandHandler("users", listusers_cmd))
    app.add_handler(CommandHandler("backup", backup_cmd))
    app.add_handler(CommandHandler("restore", restore_cmd))
    app.add_handler(CommandHandler("storage", storage_cmd))
    app.add_handler(CallbackQueryHandler(button_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, message_handler))
    app.add_handler(MessageHandler(filters.PHOTO, message_handler))
    app.add_handler(MessageHandler(filters.Document.ALL, message_handler))

    logger.info("Join Cycle bot started.")
    try:
        asyncio.set_event_loop(asyncio.new_event_loop())
    except Exception:
        pass
    app.run_polling()


if __name__ == "__main__":
    main()
