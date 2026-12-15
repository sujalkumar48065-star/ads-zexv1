# file: bypass_layer.py
"""Bypass layer for the Telegram cycler: flood tiers, pool failover,
invite rotation, and the cross-account ownership mutex."""

import asyncio
import logging
import random
import time
from collections import deque

from logging_config import (
    FLOOD,
    INVITE_PICK,
    MIGRATE,
    OWNER_CLAIM,
    OWNER_RELEASE,
    PEERFLOOD,
    SKIP,
    SUSPEND,
    log_event,
)

log = logging.getLogger("cycler.bypass")


class BypassLayer:
    """Stateful hook implementation shared by every account worker."""

    def __init__(self, config, groups, accounts, state=None):
        self.config = dict(config or {})
        self.groups = groups
        self.accounts = list(accounts or [])
        self.account_index = {name: i for i, name in enumerate(self.accounts)}

        self.group_owner = {}
        self.account_cooldowns = {}
        self.suspended = {}
        self.last_joined = {}
        self.pending_leave = deque()
        if state is not None:
            self.group_owner = state.group_owner
            self.account_cooldowns = state.account_cooldowns
            self.suspended = state.suspended
            self.last_joined = state.last_joined
            self.pending_leave = state.pending_leave

        self.pool_migration_queue = deque()
        self.cursors = {i: i for i in range(len(self.accounts))}
        self.last_assignment = {}
        self.last_join_by_group = {}
        self.last_join_by_invite = {}

        self._time_fn = None
        self._rng = random.Random()
        self._pool_lock = None
        self._pool_lock_loop = None

        self.group_by_key = {}
        for group in self.groups:
            self.group_by_key[self.group_key(group)] = group

    # ------------------------------------------------------------------ time
    def now(self):
        return self._time_fn() if self._time_fn else time.time()

    def set_clock(self, fn):
        self._time_fn = fn

    @property
    def pool_lock(self):
        loop = asyncio.get_running_loop()
        if self._pool_lock is None or self._pool_lock_loop is not loop:
            self._pool_lock = asyncio.Lock()
            self._pool_lock_loop = loop
        return self._pool_lock

    # --------------------------------------------------------------- helpers
    @staticmethod
    def group_key(group):
        gid = group.get("id")
        if gid is not None:
            return gid
        invites = group.get("invites") or []
        return invites[0] if invites else ""

    def _is_unavailable(self, account_name, at=None):
        at = self.now() if at is None else at
        if account_name is None:
            return False
        if float(self.suspended.get(account_name, 0) or 0) > at:
            return True
        return float(self.account_cooldowns.get(account_name, 0) or 0) > at

    def in_rejoin_cooldown(self, account_name, group_id):
        key = "%s|%s" % (account_name, group_id)
        last = self.last_joined.get(key)
        if last is None:
            return False
        return self.now() - float(last) < int(self.config.get("rejoin_cooldown_sec", 86400))

    def available_accounts(self):
        now = self.now()
        return [
            name for name in self.accounts
            if not self._is_unavailable(name, now)
        ]

    def rewind_cursor(self, account_index):
        if self.last_assignment.get(account_index) == "stride":
            stride = max(1, len(self.accounts))
            self.cursors[account_index] = max(0, self.cursors[account_index] - stride)
            self.last_assignment[account_index] = None

    def _maybe_start_new_pass(self):
        if not self.groups or not self.accounts:
            return
        size = len(self.groups)
        if all(self.cursors.get(i, i) >= size for i in range(len(self.accounts))):
            self._rng.shuffle(self.groups)
            self.group_by_key = {self.group_key(g): g for g in self.groups}
            for i in range(len(self.accounts)):
                self.cursors[i] = i

    # -------------------------------------------------------------- flood tier
    async def handle_flood(self, account_name, wait_seconds, group_id=None):
        """Apply the three-tier circuit breaker. Returns retry_same_group."""
        wait_seconds = max(1, int(wait_seconds or 1))
        tier1 = int(self.config.get("flood_tier1_sec", 300))
        tier2 = int(self.config.get("flood_tier2_sec", 3600))
        now = self.now()

        if wait_seconds < tier1:
            cooldown = wait_seconds + self._rng.randint(30, 120)
            tier = "T1"
        elif wait_seconds < tier2:
            cooldown = int(wait_seconds * 1.5)
            tier = "T2"
        else:
            cooldown = 86400
            tier = "T3"

        self.account_cooldowns[account_name] = now + cooldown
        log_event(
            log, FLOOD,
            acc=account_name, wait=wait_seconds, tier=tier,
            cooldown=cooldown, gid=group_id,
        )

        if tier == "T3":
            self.suspended[account_name] = now + 86400
            log_event(log, SUSPEND, acc=account_name, tier=tier, until=self.suspended[account_name])

        await self._migrate_owned(account_name, reason="flood_%s" % tier.lower())
        return True

    async def handle_peerflood(self, account_name, group_id=None):
        now = self.now()
        self.account_cooldowns[account_name] = now + 86400
        self.suspended[account_name] = now + 86400
        log_event(log, PEERFLOOD, acc=account_name, gid=group_id, suspend=86400)
        log_event(log, SUSPEND, acc=account_name, tier="PEERFLOOD", until=self.suspended[account_name])
        await self._migrate_owned(account_name, reason="peerflood")

    async def _migrate_owned(self, account_name, reason):
        now = self.now()
        async with self.pool_lock:
            for gid, owner in list(self.group_owner.items()):
                if owner != account_name:
                    continue
                self.group_owner[gid] = None
                self.pool_migration_queue.append((gid, reason, now))
                log_event(log, MIGRATE, acc=account_name, gid=gid,
                          reason=reason, action="queued")

    def restore_transient_state(self):
        """Rebuild the transient migration queue after a restart."""
        now = self.now()
        for gid, owner in list(self.group_owner.items()):
            if owner is None:
                continue
            if owner not in self.account_index:
                self.group_owner[gid] = None
                self.pool_migration_queue.append((gid, "unknown_owner", now))
            elif self._is_unavailable(owner, now):
                self.group_owner[gid] = None
                self.pool_migration_queue.append((gid, "restored_cooldown", now))

    def add_group(self, group_key, invites=None):
        """Register an ad-hoc group/link for bridge callers."""
        if group_key in self.group_by_key:
            return self.group_by_key[group_key]
        group = {"id": group_key, "invites": list(invites or [group_key])}
        self.groups.append(group)
        self.group_by_key[group_key] = group
        return group

    def ensure_account(self, account_name):
        """Register an account that appeared after the bridge was built."""
        if account_name in self.account_index:
            return self.account_index[account_name]
        index = len(self.accounts)
        self.accounts.append(account_name)
        self.account_index[account_name] = index
        self.cursors[index] = index
        return index

    async def claim_group(self, group_key, account_name):
        """Claim one specific group, bypassing the stride cursor."""
        group = self.group_by_key.get(group_key)
        if group is None:
            group = self.add_group(group_key, [group_key])
        async with self.pool_lock:
            if self.in_rejoin_cooldown(account_name, group_key):
                return False
            owner = self.group_owner.get(group_key)
            if owner not in (None, account_name) and not self._is_unavailable(owner):
                return False
            self.group_owner[group_key] = account_name
            log_event(log, OWNER_CLAIM, acc=account_name, gid=group_key, source="bridge")
            return True

    # --------------------------------------------------------------- assignment
    async def assign_group(self, account_index, account_name=None):
        """Migration queue first, then this account's stride cursor."""
        if not self.groups:
            return None
        if account_name is None:
            if account_index >= len(self.accounts):
                return None
            account_name = self.accounts[account_index]

        async with self.pool_lock:
            # Pillar 2: take over a group whose previous owner is unavailable.
            for _ in range(len(self.pool_migration_queue)):
                gid, reason, _requested_at = self.pool_migration_queue.popleft()
                group = self.group_by_key.get(gid)
                if group is None:
                    continue
                if self.in_rejoin_cooldown(account_name, gid):
                    self.pool_migration_queue.append((gid, reason, _requested_at))
                    continue
                owner = self.group_owner.get(gid)
                if owner not in (None, account_name):
                    if not self._is_unavailable(owner):
                        self.pool_migration_queue.append((gid, reason, _requested_at))
                        continue
                self.group_owner[gid] = account_name
                self.last_assignment[account_index] = "migration"
                log_event(log, MIGRATE, acc=account_name, gid=gid,
                          reason=reason, action="picked")
                log_event(log, OWNER_CLAIM, acc=account_name, gid=gid, source="migration")
                return group

            # Pillar 4: stride with an owner mutex.
            self._maybe_start_new_pass()
            stride = max(1, len(self.accounts))
            for _ in range(len(self.groups)):
                cursor = self.cursors.get(account_index, account_index)
                group = self.groups[cursor % len(self.groups)]
                gid = self.group_key(group)
                self.cursors[account_index] = cursor + stride
                self._maybe_start_new_pass()

                owner = self.group_owner.get(gid)
                if owner not in (None, account_name) and not self._is_unavailable(owner):
                    continue
                if self.in_rejoin_cooldown(account_name, gid):
                    continue

                self.group_owner[gid] = account_name
                self.last_assignment[account_index] = "stride"
                log_event(log, OWNER_CLAIM, acc=account_name, gid=gid, source="stride")
                return group
            return None

    async def release_group(self, group_id, account_name=None):
        async with self.pool_lock:
            owner = self.group_owner.get(group_id)
            if account_name is None or owner == account_name:
                self.group_owner[group_id] = None
                log_event(log, OWNER_RELEASE, acc=account_name, gid=group_id)

    async def rekey_group(self, old_key, new_key, account_name):
        if old_key == new_key:
            return
        async with self.pool_lock:
            if self.group_owner.get(old_key) == account_name:
                self.group_owner.pop(old_key, None)
                self.group_owner[new_key] = account_name
            old_join_key = "%s|%s" % (account_name, old_key)
            new_join_key = "%s|%s" % (account_name, new_key)
            if old_join_key in self.last_joined:
                self.last_joined[new_join_key] = self.last_joined.pop(old_join_key)

    # ------------------------------------------------------------ invite policy
    def pick_invite(self, group, account_index, account_name):
        invites = [x for x in (group.get("invites") or []) if x]
        if not invites:
            return None
        gid = self.group_key(group)
        now = self.now()

        if len(invites) == 1:
            last = self.last_join_by_group.get(gid)
            if last and last[0] != account_name:
                gap = self._rng.uniform(30, 120)
                if now - float(last[1]) < gap:
                    log_event(log, SKIP, acc=account_name, gid=gid,
                              reason="single_invite_gap")
                    return None
            log_event(log, INVITE_PICK, acc=account_name, gid=gid, idx=0)
            return invites[0]

        count = len(invites)
        start = account_index % count
        ordered = [invites[(start + i) % count] for i in range(count)]

        for invite in ordered:
            last = self.last_join_by_invite.get(invite)
            if not last or now - float(last[1]) >= 86400:
                log_event(log, INVITE_PICK, acc=account_name, gid=gid,
                          idx=invites.index(invite))
                return invite
        for invite in ordered:
            last = self.last_join_by_invite.get(invite)
            if not last or last[0] != account_name or now - float(last[1]) >= 86400:
                log_event(log, INVITE_PICK, acc=account_name, gid=gid,
                          idx=invites.index(invite), rotated=True)
                return invite

        log_event(log, SKIP, acc=account_name, gid=gid, reason="invite_exhausted")
        return None

    def record_join(self, group, invite, account_name):
        gid = self.group_key(group)
        now = self.now()
        self.last_join_by_group[gid] = (account_name, now)
        self.last_join_by_invite[invite] = (account_name, now)
        if self.group_owner.get(gid) is None:
            self.group_owner[gid] = account_name
        return gid

    def snapshot(self):
        """Serializable state for a host application (bot bridge)."""
        return {
            "last_joined": dict(self.last_joined),
            "account_cooldowns": dict(self.account_cooldowns),
            "pending_leave": [list(item) for item in self.pending_leave],
            "group_owner": {str(k): v for k, v in self.group_owner.items()},
            "suspended": dict(self.suspended),
            "boot_ts": self.now(),
            "metrics": {},
        }
