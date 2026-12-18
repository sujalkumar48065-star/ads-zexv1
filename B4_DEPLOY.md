# Render — b4.py bot

Render service `ads-zexv1` now runs `python b4.py` from this repository.

## Why b4.py

`/sdcard/adsbot/b2.py` does not exist. The latest bot file in
`/sdcard/Ads bot/` is `b4.py` (with `test_join_cycle.py`, 19 tests passing), so
that file is deployed here.

## What changed in b4.py

- Live API credentials removed from source defaults; Render env vars provide
  `API_ID`, `API_HASH`, `BOT_TOKEN`, `OWNER_ID`, storage and log settings.
- Start command in `render.yaml` is `python b4.py`.
- `tg_storage.py` is already in the repo root, so `from tg_storage import STORAGE`
  works on Render.
- `_start_keep_alive()` binds `$PORT` for Render health checks and self-pings
  `/health`.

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
LOG_CHAT_ID
LOG_CHAT_INVITE
SELF_PING_INTERVAL=300
PYTHON_VERSION=3.12.7
```

## Tests before deploy

```bash
python3 test_join_cycle.py      # 19 tests OK
```

## Rollback

The previous v2 deploy is tagged `v2.0-cycler`. Restore `ads by zexv2.py` and
the v2 `render.yaml`, then set Render start command back to
`python "ads by zexv2.py"`.
