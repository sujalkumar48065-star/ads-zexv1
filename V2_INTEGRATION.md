# ads-zexv1 → v8.0 Cycler V2

This repo now runs **`ads by zexv2.py`**. The old `ads by zexv1.py` is kept
byte-for-byte for rollback and is no longer the Render start command.

## What changed

- Added `ads by zexv2.py`: v7.8 bot + `ZexCyclerV2Bridge`.
- Added `cycler/`: full 4-part cycler stack (foundation, core, bypass layer,
  ops/verification).
- `render.yaml` start command now points at `ads by zexv2.py`.
- Static storage credentials were removed from Python defaults; Render env
  vars remain the source of truth.
- Build tag: `v8.0-CYCLER-V2`.

## Bridge hooks

| Bot location | Hook |
|---|---|
| `_rejoin_worker` | creates one bridge per user, calls `before_join` |
| `_join_one_link` | FloodWait → `on_flood`, PeerFlood → `on_peerflood` |
| after join | `on_join` records 24h rejoin key |
| failed join | `on_fail` releases ownership |
| all leave paths | `on_leave` releases ownership |
| worker `finally` | `release_all` releases anything left |

Flood policy:

- T1 (`< 300s`): wait + 30–120s jitter, owned groups migrate.
- T2 (`< 1h`): 1.5× wait, owned groups migrate.
- T3 (`>= 1h`): 24h suspend, owned groups migrate.
- PeerFlood: 24h suspend + migration.

Ownership and cooldowns persist in `UserData.rej["cycler_v2_state"]`, so a
restart does not double-join the same group.

## Commands

```text
/cycler          live status
/cycler on       enable bridge
/cycler off      disable bridge (legacy behavior)
/cycler reset    clear persisted bridge state
```

`/start` shows `CYCLER V2`, and `/help` lists `/cycler`.

## Local checks

```bash
cd cycler
python -m pytest -q tests/          # 15 passed
python verify_acceptance.py         # 9/9 PASS
```

## Rollback

```bash
git checkout v1.0-live-backup -- "ads by zexv1.py" render.yaml
# then set Render start command back to:
# python "ads by zexv1.py"
```

The live v1 state remains in the same Telegram storage namespace
(`ads-zexv1`), so rollback keeps accounts, folders, and rejoin history.
