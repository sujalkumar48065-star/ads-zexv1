# file: tests/test_flood_tiers.py
import asyncio
import time

from bypass_layer import BypassLayer


def test_tier1_short_flood(config, accounts, sample_groups):
    layer = BypassLayer(config, sample_groups, accounts)
    layer.group_owner[sample_groups[0]["id"]] = "acc1"

    async def run():
        retry = await layer.handle_flood("acc1", 120, sample_groups[0]["id"])
        assert retry is True
        remaining = layer.account_cooldowns["acc1"] - time.time()
        assert 145 <= remaining <= 245
        assert layer.suspended.get("acc1", 0) == 0
        assert sample_groups[0]["id"] in [item[0] for item in layer.pool_migration_queue]
        assert layer.group_owner[sample_groups[0]["id"]] is None

    asyncio.run(run())


def test_tier2_multiplies_cooldown(config, accounts, sample_groups):
    layer = BypassLayer(config, sample_groups, accounts)

    async def run():
        await layer.handle_flood("acc1", 600, None)
        remaining = layer.account_cooldowns["acc1"] - time.time()
        assert 895 <= remaining <= 905

    asyncio.run(run())


def test_tier3_suspends_and_migrates(config, accounts, sample_groups):
    layer = BypassLayer(config, sample_groups, accounts)
    for group in sample_groups[:3]:
        layer.group_owner[group["id"]] = "acc1"

    async def run():
        await layer.handle_flood("acc1", 7200, sample_groups[0]["id"])
        assert layer.suspended["acc1"] - time.time() > 86000
        assert "acc1" not in layer.available_accounts()
        for group in sample_groups[:3]:
            assert layer.group_owner[group["id"]] is None
        queued = [item[0] for item in layer.pool_migration_queue]
        for group in sample_groups[:3]:
            assert group["id"] in queued

    asyncio.run(run())
