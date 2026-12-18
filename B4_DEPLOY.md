# Render — b4.py Join Cycle Bot

Render service `ads-zexv1` runs `python b4.py` from this repository.

## What is in b4.py

`b4.py` is a clean rewrite containing only:

- **Join Cycle**: parallel per-account rotating join/leave rounds, circular
  chunks, chunk size, separate round gap, join/leave delays, FloodWait retries,
  pause/stop, persistent round state, per-account re-login handling.
- **Accounts & Links**: account add/re-login (OTP + 2FA), account toggle/remove,
  approved links, approval queue, dead-link blacklist, import/export.
- **Access**: owner + authorized users (`/adduser`, `/removeuser`, `/users`).
- **Settings**: proxy configuration, Join Cycle/reset settings, log channel
  settings.
- **Logs & Notifications**: verified log channel is required before starting;
  a channel is saved/displayed as configured only after a real test message
  succeeds. Round logs (Round Summary / Detailed / Errors Only) and re-login
  alerts respect the Notifications ON/OFF toggle. No start/owner notification
  spam.
- Removed all unrelated legacy modules, handlers, states, menus and callbacks.

Live API credentials are not stored in the repo defaults; Render env vars
provide `API_ID`, `API_HASH`, `BOT_TOKEN`, `OWNER_ID`, storage and log
settings. `_start_keep_alive()` binds `$PORT` for Render health checks and
self-pings `/health`.

## Render environment (already set in dashboard)

```text
API_ID
API_HASH
BOT_TOKEN
OWNER_ID
STORAGE_CHANNEL_ID
STORAGE_NAMESPACE=ads-zexv1
STORAGE_CHUNK_SIZE=8388608
STORAGE_DEBOUNCE=1.5
SELF_PING_INTERVAL=600
PYTHON_VERSION=3.12.7
```

## Tests before deploy

```bash
python3 -m py_compile b4.py test_join_cycle.py
python3 test_join_cycle.py      # 23 tests OK
```

## Rollback

The previous v2 deploy is tagged `v2.0-cycler`. Restore `ads by zexv2.py` and
the v2 `render.yaml`, then set Render start command back to
`python "ads by zexv2.py"`.
