# file: state_schema.md
# Extended state.json schema

`state.json` is written atomically: a temp file is flushed, fsynced, then
`os.replace()` swaps it in. A crash leaves either the old file or the new one.

```json
{
  "last_joined": {
    "acc1|-1001234567890": 1760000000.0
  },
  "account_cooldowns": {
    "acc1": 1760000300.0
  },
  "pending_leave": [
    [-1001234567890, 1760001200.0, "acc1"]
  ],
  "group_owner": {
    "-1001234567890": "acc1",
    "-1001234567891": null
  },
  "suspended": {
    "acc2": 1760086400.0
  },
  "boot_ts": 1760000000.0,
  "metrics": {
    "pending_leave": 1,
    "owned_groups": 1,
    "migration_queue_len": 0
  }
}
```

- `last_joined` — key is `"<account>|<group_id>"`, value is unix time of the
  last successful join. This is the 24h per-account rejoin guard.
- `account_cooldowns` — account name to unix time until which the worker sleeps.
  A FloodWait tier writes here; the worker checks it before every assign.
- `pending_leave` — list of `[group_id, leave_at_unix, account_name]`. The leave
  worker pops due entries under a lock; a full leave bucket requeues with +5s.
- `group_owner` — current owner per group, or `null` when free. The leave worker
  clears it after `delete_dialog`; the assign hook checks it before every join.
- `suspended` — account name to unix time for a 24h Tier 3 or PeerFlood suspend.
  `available_accounts()` excludes both this and `account_cooldowns`.
- `boot_ts` — stack start time, used by the dashboard for uptime.
- `metrics` — dashboard-only counters refreshed by the 30s state saver. They are
  not used for scheduling.

The migration queue itself is **not** persisted. On boot, `restore_transient_state()`
rebuilds it from `group_owner` plus `account_cooldowns` / `suspended`.
