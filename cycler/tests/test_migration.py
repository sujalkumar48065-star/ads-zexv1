# file: tests/test_migration.py
import asyncio
import random

from bypass_layer import BypassLayer


def test_flood_releases_groups_to_migration(config, accounts, sample_groups):
    layer = BypassLayer(config, sample_groups, accounts)
    owned = [group["id"] for group in sample_groups[:3]]
    for gid in owned:
        layer.group_owner[gid] = "acc1"

    async def run():
        await layer.handle_flood("acc1", 120, owned[0])
        for gid in owned:
            assert layer.group_owner[gid] is None
        group = await layer.assign_group(1, "acc2")
        assert group is not None
        assert layer.group_key(group) in owned
        assert layer.group_owner[layer.group_key(group)] == "acc2"

    asyncio.run(run())


def test_stress_no_double_ownership(config):
    rng = random.Random(7)
    groups = [
        {"id": -1000000001000 - index, "invites": ["https://t.me/+stress%d" % index]}
        for index in range(50)
    ]
    accounts = ["acc%d" % i for i in range(8)]
    layer = BypassLayer(config, groups, accounts)
    active = {}

    async def run():
        for step in range(500):
            index = rng.randrange(len(accounts))
            name = accounts[index]
            group = await layer.assign_group(index, name)
            if group is not None:
                gid = layer.group_key(group)
                if gid in active and active[gid] != name:
                    # Takeover is only legal when the previous owner is sidelined.
                    assert layer._is_unavailable(active[gid]), (
                        "group claimed by two live owners"
                    )
                active[gid] = name
                assert layer.group_owner[gid] == name

            if step % 17 == 0:
                victim = rng.choice(accounts)
                owned = [gid for gid, owner in layer.group_owner.items() if owner == victim]
                await layer.handle_flood(victim, 120, owned[0] if owned else None)
                for gid in owned:
                    active.pop(gid, None)

            if step % 11 == 0:
                owned = list(active.keys())
                if owned:
                    gid = rng.choice(owned)
                    await layer.release_group(gid, active.get(gid))
                    active.pop(gid, None)

        for gid, owner in layer.group_owner.items():
            if owner:
                assert active.get(gid) in (None, owner)

    asyncio.run(run())
