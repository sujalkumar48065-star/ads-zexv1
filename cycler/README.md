# file: README.md
# Telegram Cycler Stack

## Overview

- Runs real user accounts through Telethon, never the Bot API.
- Joins groups on a per-account stride so two workers do not target one group.
- Leaves in a separate background worker after a randomized stay.
- Absorbs FloodWait with a three-tier circuit breaker instead of dying.
- Migrates a flooded account's groups to healthy accounts through an ownership pool.
- Persists state atomically, so a restart never double-joins a cooling group.

## Prerequisites

- Python 3.10 or newer.
- One Telegram account and one StringSession per worker.
- One distinct residential proxy per account (recommended, not required).
- Aged accounts with normal join history. Fresh accounts flood faster.
- Linux or macOS for `deploy.sh`; the Python stack also runs on Termux.

## Setup

1. Copy the project to the operator machine and `cd` into it.
2. Open `config.json`, fill `api_id` and `api_hash` from https://my.telegram.org.
3. Generate sessions:
   `python session_generator.py acc1 acc2 acc3`
   Paste each printed value into `sessions.json`.
4. Build the group registry:
   `python groups_builder.py raw_links.txt`
   This writes normalized, deduplicated `groups.json`.
5. Fill `proxies.json`, one tuple per account:
   `"acc1": ["socks5", "proxy1.host", 1080, true, "user", "pass"]`
6. Run `bash deploy.sh` (on a normal Linux box `./deploy.sh` works too).
   It installs Telethon 1.36.x, runs the tests, and starts the stack.

## Bypass layer in six lines

1. **Stride** — account `i` takes group `i, i+N, i+2N...`; a fresh pass reshuffles after every account wraps.
2. **Pool failover** — a flooded owner's groups move to a migration queue under a lock.
3. **Invite rotation** — multi-invite groups rotate by account; every invite has a 24h use record.
4. **Flood tiers** — under 300s gets wait + 30-120s; under 3600s gets 1.5x; above is 24h.
5. **Single-invite gap** — two accounts cannot use the same lone invite within 30-120s.
6. **Owner mutex** — `group_owner` makes one account the only live claimant until leave completes.

## Monitoring

- `python status_dashboard.py` — live panel from `state.json` and `cycler.log`.
- `cycler.log` — rotating file handler, INFO and above.
- Event kinds: `JOIN`, `LEAVE`, `FLOOD`, `SUSPEND`, `MIGRATE`, `SKIP`,
  `ERROR`, `BOOT`, `SHUTDOWN`, `STATE_SAVE`, `BUCKET_DEFER`, `INVITE_PICK`,
  `OWNER_CLAIM`, `OWNER_RELEASE`, `PEERFLOOD`.
- `bash deploy.sh status` — screen/pid state plus the last 20 log lines.

## Testing

- `pytest -q tests/` — pure logic, fake clients, zero network calls.
- `python verify_acceptance.py` — 8 accounts, 600 groups, 10 simulated minutes,
  scripted floods and all five error classes; exits non-zero on failure.

## Operational notes

- Start with at least 1 account per 75-100 groups. Below that, a full pass is slow.
- FloodWait is not zero on real accounts; the tiers absorb it instead of stopping the pool.
- PeerFlood suspends the account for 24h, releases its groups, and lets the pool continue.
- After a PeerFlood, leave the account idle for 48h before adding it back.
- Keep `sessions.json` and `proxies.json` out of version control.
- The leave delay is intentionally long (10-20 minutes by default). Do not shorten it
  while testing against real groups; use fake groups or the acceptance harness instead.

## Troubleshooting

- `config.json missing required keys` — compare against the shipped config; do not delete keys.
- `sessions.json is empty` — run `session_generator.py`, paste the output.
- `AuthKeyDuplicatedError` — the session string was used elsewhere. Revoke the session and log in again.
- `InviteHashExpiredError` — the invite died. Replace it in `groups.json`; the cycler skips it.
- `FloodWaitError` on many accounts at once — lower `join_bucket_max` or add aged accounts.
- `database is locked` — two stack instances are running. Use `bash deploy.sh stop` first.
- Dashboard all zeros — the stack has not saved state yet; wait 30s or check `cycler.log`.
