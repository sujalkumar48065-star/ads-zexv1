# file: tests/test_stride_assignment.py
import asyncio

from bypass_layer import BypassLayer


def test_stride_rounds_are_disjoint(config, accounts, sample_groups):
    layer = BypassLayer(config, sample_groups, accounts)

    async def run():
        per_account = {name: set() for name in accounts}
        for _round in range(10):
            assigned = []
            for index, name in enumerate(accounts):
                group = await layer.assign_group(index, name)
                assert group is not None
                gid = layer.group_key(group)
                assert gid not in assigned, "two accounts got the same group in one round"
                assigned.append(gid)
                per_account[name].add(gid)
            assert len(set(assigned)) == len(accounts)
        assert all(len(values) == 10 for values in per_account.values())
        union = set().union(*per_account.values())
        assert len(union) == len(sample_groups)

    asyncio.run(run())


def test_owner_mutex_refuses_live_owner(config, accounts, sample_groups):
    layer = BypassLayer(config, sample_groups, accounts)
    gid = sample_groups[0]["id"]

    async def run():
        layer.group_owner[gid] = "acc2"
        layer.cursors[0] = 0
        group = await layer.assign_group(0, "acc1")
        assert group is not None
        assert layer.group_key(group) != gid

    asyncio.run(run())
