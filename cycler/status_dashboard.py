# file: status_dashboard.py
#!/usr/bin/env python3
"""Live terminal dashboard for the Telegram cycler. stdlib only."""

import json
import os
import re
import sys
import time
from datetime import datetime

CONFIG_FILE = "config.json"
CLEAR = "\033[2J\033[H"
EVENT_RE = re.compile(r"\[([A-Z_]+)\]\s*(.*)")
TS_RE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),\d{3}")


def load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except Exception:
        return default


def load_config():
    config = load_json(CONFIG_FILE, {})
    if not isinstance(config, dict):
        config = {}
    return {
        "state_file": config.get("state_file", "state.json"),
        "groups_file": config.get("groups_file", "groups.json"),
        "sessions_file": config.get("sessions_file", "sessions.json"),
        "log_file": config.get("log_file", "cycler.log"),
    }


def parse_ts(line):
    match = TS_RE.match(line)
    if not match:
        return None
    try:
        return datetime.strptime(match.group(1), "%Y-%m-%d %H:%M:%S").timestamp()
    except ValueError:
        return None


def parse_fields(text):
    fields = {}
    for token in text.split():
        if "=" in token:
            key, value = token.split("=", 1)
            fields[key] = value.strip('"')
    return fields


def read_events(log_path, max_bytes=400_000):
    try:
        size = os.path.getsize(log_path)
        with open(log_path, "r", encoding="utf-8", errors="replace") as handle:
            if size > max_bytes:
                handle.seek(size - max_bytes)
                handle.readline()
            lines = handle.readlines()
    except OSError:
        return []

    events = []
    for line in lines:
        ts = parse_ts(line)
        match = EVENT_RE.search(line)
        if not match:
            continue
        event = {
            "ts": ts,
            "kind": match.group(1),
            "fields": parse_fields(match.group(2)),
            "line": line.strip(),
        }
        events.append(event)
    return events


def fmt_uptime(seconds):
    seconds = max(0, int(seconds))
    return "%02d:%02d:%02d" % (seconds // 3600, (seconds % 3600) // 60, seconds % 60)


def count_events(events, kind, since=0, account=None):
    total = 0
    for event in events:
        if event["kind"] != kind:
            continue
        if event["ts"] is not None and event["ts"] < since:
            continue
        if account and event["fields"].get("acc") != account:
            continue
        total += 1
    return total


def snapshot():
    config = load_config()
    state = load_json(config["state_file"], {})
    if not isinstance(state, dict):
        state = {}
    sessions = load_json(config["sessions_file"], {})
    if not isinstance(sessions, dict):
        sessions = {}
    groups = load_json(config["groups_file"], [])
    if not isinstance(groups, list):
        groups = []
    events = read_events(config["log_file"])
    now = time.time()

    cooldowns = state.get("account_cooldowns") or {}
    suspended = state.get("suspended") or {}
    owners = state.get("group_owner") or {}
    pending = state.get("pending_leave") or []

    accounts = list(sessions.keys())
    active = cooldown = suspended_count = 0
    per_account = []
    for account in accounts:
        until_cd = float(cooldowns.get(account, 0) or 0)
        until_sp = float(suspended.get(account, 0) or 0)
        if until_sp > now:
            status = "suspended(%s)" % fmt_uptime(until_sp - now)
            suspended_count += 1
        elif until_cd > now:
            status = "cooldown(%s)" % fmt_uptime(until_cd - now)
            cooldown += 1
        else:
            status = "active"
            active += 1
        per_account.append((
            account,
            status,
            count_events(events, "JOIN", account=account),
            count_events(events, "LEAVE", account=account),
            count_events(events, "FLOOD", account=account),
        ))

    owned = sum(1 for owner in owners.values() if owner)
    migration = int((state.get("metrics") or {}).get("migration_queue_len", 0) or 0)
    next_due = None
    for entry in pending:
        try:
            leave_at = float(entry[1])
        except (TypeError, ValueError, IndexError):
            continue
        if next_due is None or leave_at < next_due:
            next_due = leave_at

    boot_ts = state.get("boot_ts")
    if not boot_ts:
        boot_ts = events[0]["ts"] if events and events[0]["ts"] else now
    uptime = fmt_uptime(now - float(boot_ts))

    last_5 = [e for e in events if e["ts"] and e["ts"] >= now - 300]
    last_hour = [e for e in events if e["ts"] and e["ts"] >= now - 3600]
    joins_5 = sum(1 for e in last_5 if e["kind"] == "JOIN")
    leaves_5 = sum(1 for e in last_5 if e["kind"] == "LEAVE")
    floods_hour = sum(1 for e in last_hour if e["kind"] == "FLOOD")

    lines = []
    lines.append("=== TELEGRAM CYCLER — STATUS ===")
    lines.append("uptime: %s" % uptime)
    lines.append("accounts: %d total | %d active | %d cooldown | %d suspended"
                 % (len(accounts), active, cooldown, suspended_count))
    lines.append("groups: %d total | %d owned | %d in migration queue | %d idle"
                 % (len(groups), owned, migration, max(0, len(groups) - owned)))
    due_text = "none"
    if next_due is not None:
        due_text = "in %s" % fmt_uptime(next_due - now) if next_due > now else "due now"
    lines.append("pending_leave: %d (next due %s)" % (len(pending), due_text))
    lines.append("joins_last_5min: %d | leaves_last_5min: %d | floods_last_hour: %d"
                 % (joins_5, leaves_5, floods_hour))
    lines.append("per-account:")
    if not per_account:
        lines.append("  waiting for stack")
    for account, status, joined, left, floods in per_account:
        lines.append("  %-10s %-14s joined=%d left=%d floods=%d"
                     % (account, status, joined, left, floods))
    lines.append("last 5 events:")
    if not events:
        lines.append("  waiting for stack")
    for event in events[-5:]:
        lines.append("  " + event["line"][:160])
    return "\n".join(lines)


def main():
    interactive = sys.stdout.isatty()
    if not interactive:
        print(snapshot())
        return 0
    try:
        while True:
            sys.stdout.write(CLEAR)
            sys.stdout.write(snapshot() + "\n")
            sys.stdout.flush()
            time.sleep(2)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
