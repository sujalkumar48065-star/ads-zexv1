# file: tests/test_rejoin_cooldown.py
from bypass_layer import BypassLayer


def test_rejoin_cooldown_blocks_then_frees(config, accounts, sample_groups):
    layer = BypassLayer(config, sample_groups, accounts)
    now = [5000.0]
    layer.set_clock(lambda: now[0])
    group = sample_groups[0]
    gid = group["id"]

    layer.last_joined["acc1|%s" % gid] = now[0]
    assert layer.in_rejoin_cooldown("acc1", gid) is True
    assert layer.in_rejoin_cooldown("acc2", gid) is False

    now[0] += 86400 + 1
    assert layer.in_rejoin_cooldown("acc1", gid) is False
