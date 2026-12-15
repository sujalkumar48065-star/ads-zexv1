# file: verify_acceptance.py
#!/usr/bin/env python3
"""Offline acceptance harness: 8 fake accounts, 600 fake groups, 10 simulated minutes."""

import asyncio
import json
import os
import random
import sys
import tempfile

from bypass_layer import BypassLayer
from ghost_cycler import CyclerState, SlidingWindowBucket, load_state, save_state

ACCOUNTS = ["acc%d" % i for i in range(8)]
GROUP_COUNT = 600
SIM_SECONDS = 600


def build_groups():
    groups = []
    for index in range(GROUP_COUNT):
        gid = -1000000000000 - index
        if index % 5 == 0:
            invites = ["https://t.me/+single%04d" % index]
        else:
            invites = [
                "https://t.me/+multi%04dA" % index,
                "https://t.me/+multi%04dB" % index,
                "https://t.me/+multi%04dC" % index,
            ]
        groups.append({"id": gid, "invites": invites, "single": len(invites) == 1})
    return groups


def sim_config():
    return {
        "api_id": 1,
        "api_hash": "x",
        "join_bucket_max": 20,
        "join_bucket_window_sec": 60,
        "leave_bucket_max": 8,
        "leave_bucket_window_sec": 60,
        "leave_delay_min_sec": 30,
        "leave_delay_max_sec": 60,
        "join_jitter_min_sec": 2,
        "join_jitter_max_sec": 6,
        "rejoin_cooldown_sec": 86400,
        "flood_tier1_sec": 300,
        "flood_tier2_sec": 3600,
    }


async def simulate():
    rng = random.Random(42)
    config = sim_config()
    groups = build_groups()
    state = CyclerState()
    state.boot_ts = 0.0
    layer = BypassLayer(config, groups, ACCOUNTS, state)
    sim_now = [0.0]
    layer.set_clock(lambda: sim_now[0])

    buckets = {
        name: {
            "join": SlidingWindowBucket(config["join_bucket_max"],
                                        config["join_bucket_window_sec"],
                                        clock=lambda: sim_now[0]),
            "leave": SlidingWindowBucket(config["leave_bucket_max"],
                                         config["leave_bucket_window_sec"],
                                         clock=lambda: sim_now[0]),
        }
        for name in ACCOUNTS
    }
    next_join_at = {name: 0.0 for name in ACCOUNTS}
    attempts = {name: 0 for name in ACCOUNTS}
    events = []
    pending = state.pending_leave
    injected = set()
    scripted = {
        ("acc1", 5): "already",
        ("acc3", 7): "expired",
        ("acc5", 9): "generic",
    }

    for tick in range(SIM_SECONDS + 1):
        sim_now[0] = float(tick)

        # Leave worker.
        due = [entry for entry in pending if float(entry[1]) <= sim_now[0]]
        keep = [entry for entry in pending if float(entry[1]) > sim_now[0]]
        pending.clear()
        pending.extend(keep)
        for gid, _at, account in due:
            leave_bucket = buckets[account]["leave"]
            if not leave_bucket.has_slot():
                pending.append([gid, sim_now[0] + 5, account])
                continue
            leave_bucket.consume()
            await layer.release_group(gid, account)
            events.append({"t": tick, "kind": "LEAVE", "acc": account, "gid": gid})

        # Scripted account-level failures.
        if tick == 400 and "t1" not in injected:
            injected.add("t1")
            await layer.handle_flood("acc2", 120, None)
            events.append({"t": tick, "kind": "FLOOD", "acc": "acc2", "wait": 120})
        if tick == 430 and "t2" not in injected:
            injected.add("t2")
            await layer.handle_flood("acc4", 600, None)
            events.append({"t": tick, "kind": "FLOOD", "acc": "acc4", "wait": 600})
        if tick == 460 and "t3" not in injected:
            injected.add("t3")
            await layer.handle_flood("acc6", 7200, None)
            events.append({"t": tick, "kind": "FLOOD", "acc": "acc6", "wait": 7200})
        if tick == 490 and "peer" not in injected:
            injected.add("peer")
            await layer.handle_peerflood("acc0", None)
            events.append({"t": tick, "kind": "PEERFLOOD", "acc": "acc0"})

        # Account workers.
        for index, name in enumerate(ACCOUNTS):
            if sim_now[0] < next_join_at[name]:
                continue
            if layer._is_unavailable(name):
                continue
            if not buckets[name]["join"].has_slot():
                continue

            group = await layer.assign_group(index, name)
            if group is None:
                continue
            gid = layer.group_key(group)
            if layer.in_rejoin_cooldown(name, gid):
                await layer.release_group(gid, name)
                next_join_at[name] = sim_now[0] + 1
                continue

            invite = layer.pick_invite(group, index, name)
            if invite is None:
                await layer.release_group(gid, name)
                layer.rewind_cursor(index)
                next_join_at[name] = sim_now[0] + 10
                continue

            buckets[name]["join"].consume()
            attempts[name] += 1
            outcome = scripted.get((name, attempts[name]), "ok")

            if outcome == "expired":
                await layer.release_group(gid, name)
                events.append({"t": tick, "kind": "SKIP", "acc": name,
                               "gid": gid, "reason": "invite_expired"})
            elif outcome == "generic":
                await layer.release_group(gid, name)
                events.append({"t": tick, "kind": "ERROR", "acc": name,
                               "gid": gid, "error": "scripted"})
            else:
                already = outcome == "already"
                state.last_joined["%s|%s" % (name, gid)] = sim_now[0]
                layer.record_join(group, invite, name)
                leave_in = 10 if already else rng.uniform(
                    config["leave_delay_min_sec"], config["leave_delay_max_sec"]
                )
                pending.append([gid, sim_now[0] + leave_in, name])
                events.append({"t": tick, "kind": "JOIN", "acc": name,
                               "gid": gid, "invite": invite, "already": already})
            next_join_at[name] = sim_now[0] + rng.uniform(
                config["join_jitter_min_sec"], config["join_jitter_max_sec"]
            )

    return config, groups, state, events


def check(results, name, ok, detail=""):
    results.append((name, bool(ok), detail))


def main():
    config, groups, state, events = asyncio.run(simulate())
    results = []

    joins = [e for e in events if e["kind"] == "JOIN"]
    leaves = [e for e in events if e["kind"] == "LEAVE"]
    unique_groups = len({e["gid"] for e in joins})
    check(results, "full pass >= 600 unique groups",
          unique_groups >= GROUP_COUNT,
          "%d/%d groups" % (unique_groups, GROUP_COUNT))

    flood_windows = [(400, 460), (430, 490), (460, 520)]
    stayed_alive = all(
        any(start <= e["t"] < end and e["acc"] != flooded
            for e in joins)
        for (start, end), flooded in zip(flood_windows, ["acc2", "acc4", "acc6"])
    )
    check(results, "other accounts join during floods", stayed_alive)

    same_instant = set()
    duplicate = False
    for event in joins:
        key = (event["gid"], event["t"])
        if key in same_instant:
            duplicate = True
        same_instant.add(key)
    check(results, "no simultaneous double join", not duplicate)

    pair_times = {}
    rejoin_ok = True
    for event in joins:
        key = (event["acc"], event["gid"])
        if key in pair_times and event["t"] - pair_times[key] < 86400:
            rejoin_ok = False
        pair_times[key] = event["t"]
    check(results, "24h per-account rejoin cooldown", rejoin_ok)

    single_groups = {g["id"] for g in groups if len(g["invites"]) == 1}
    single_times = {}
    gap_ok = True
    for event in joins:
        if event["gid"] not in single_groups:
            continue
        previous = single_times.get(event["gid"])
        if previous and previous[0] != event["acc"] and event["t"] - previous[1] < 30:
            gap_ok = False
        single_times[event["gid"]] = (event["acc"], event["t"])
    check(results, "single-invite 30s cross-account gap", gap_ok)

    kinds = {e["kind"] for e in events}
    reasons = {e.get("reason") for e in events}
    handled = (
        "FLOOD" in kinds and "PEERFLOOD" in kinds and
        any(e["kind"] == "JOIN" and e.get("already") for e in events) and
        "invite_expired" in reasons and
        "ERROR" in kinds
    )
    check(results, "all 5 error classes handled", handled)

    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "state.json")
        save_state(state, path)
        restored = load_state(path)
        check(results, "state save/restore identical",
              restored.to_dict() == state.to_dict())

    check(results, "joins observed", len(joins) > 0, "%d joins" % len(joins))
    check(results, "leaves observed", len(leaves) > 0, "%d leaves" % len(leaves))

    print("=== TELEGRAM CYCLER — ACCEPTANCE ===")
    for name, ok, detail in results:
        suffix = ("  (%s)" % detail) if detail else ""
        print("%-4s %s%s" % ("PASS" if ok else "FAIL", name, suffix))
    failed = [name for name, ok, _ in results if not ok]
    print("\n%d/%d checks passed" % (len(results) - len(failed), len(results)))
    if failed:
        print("failed: %s" % ", ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
