# file: tests/conftest.py
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class FakeTelegramClient:
    """Records calls and can raise a scripted exception on the Nth call."""

    def __init__(self, join_script=None, delete_script=None):
        self.join_calls = []
        self.delete_calls = []
        self.join_script = list(join_script or [])
        self.delete_script = list(delete_script or [])

    async def join_chat(self, invite):
        self.join_calls.append(invite)
        index = len(self.join_calls) - 1
        if index < len(self.join_script) and self.join_script[index]:
            raise self.join_script[index]
        return True

    async def delete_dialog(self, gid):
        self.delete_calls.append(gid)
        index = len(self.delete_calls) - 1
        if index < len(self.delete_script) and self.delete_script[index]:
            raise self.delete_script[index]
        return True

    async def get_entity(self, value):
        return types.SimpleNamespace(id=-1009999999999, title="fake")

    async def disconnect(self):
        return None


def _install_fake_telethon():
    if "telethon" in sys.modules:
        return
    telethon = types.ModuleType("telethon")

    class TelegramClient:
        def __init__(self, *args, **kwargs):
            self.args = args
            self.kwargs = kwargs

        async def start(self):
            return self

        async def join_chat(self, invite):
            return True

        async def delete_dialog(self, gid):
            return True

        async def disconnect(self):
            return None

    class StringSession:
        def __init__(self, value=""):
            self.value = value

        def save(self):
            return self.value

    telethon.TelegramClient = TelegramClient
    telethon.StringSession = StringSession
    telethon.errors = types.ModuleType("telethon.errors")
    for name in [
        "FloodWaitError", "UserAlreadyParticipantError",
        "InviteHashExpiredError", "PeerFloodError",
        "SessionPasswordNeededError", "PhoneCodeInvalidError",
        "PhoneCodeExpiredError", "PasswordHashInvalidError",
        "AuthKeyDuplicatedError", "PhoneNumberInvalidError",
        "PhoneNumberBannedError",
    ]:
        setattr(telethon.errors, name, type(name, (Exception,), {}))
    sessions = types.ModuleType("telethon.sessions")
    sessions.StringSession = StringSession
    telethon.sessions = sessions

    sys.modules["telethon"] = telethon
    sys.modules["telethon.errors"] = telethon.errors
    sys.modules["telethon.sessions"] = sessions


_install_fake_telethon()


@pytest.fixture
def config():
    return {
        "api_id": 12345,
        "api_hash": "test-hash",
        "join_bucket_max": 4,
        "join_bucket_window_sec": 60,
        "leave_bucket_max": 8,
        "leave_bucket_window_sec": 60,
        "leave_delay_min_sec": 600,
        "leave_delay_max_sec": 1200,
        "join_jitter_min_sec": 2,
        "join_jitter_max_sec": 8,
        "rejoin_cooldown_sec": 86400,
        "flood_tier1_sec": 300,
        "flood_tier2_sec": 3600,
        "state_file": "state.json",
        "groups_file": "groups.json",
        "sessions_file": "sessions.json",
        "proxies_file": "proxies.json",
        "log_file": "cycler.log",
    }


@pytest.fixture
def accounts():
    return ["acc1", "acc2", "acc3"]


@pytest.fixture
def sample_groups():
    groups = []
    for index in range(30):
        gid = -1000000000000 - index
        if index % 3 == 0:
            invites = ["https://t.me/+single%02d" % index]
        else:
            invites = [
                "https://t.me/+multi%02dA" % index,
                "https://t.me/+multi%02dB" % index,
            ]
        groups.append({"id": gid, "invites": invites})
    return groups


@pytest.fixture
def temp_state_path(tmp_path):
    return str(tmp_path / "state.json")
