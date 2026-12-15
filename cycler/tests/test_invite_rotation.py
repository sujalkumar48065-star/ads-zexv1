# file: tests/test_invite_rotation.py
from bypass_layer import BypassLayer


def test_single_invite_gap(config, accounts):
    group = {"id": -1000000002000, "invites": ["https://t.me/+one"]}
    layer = BypassLayer(config, [group], accounts)
    now = [1000.0]
    layer.set_clock(lambda: now[0])

    layer.record_join(group, group["invites"][0], "acc1")
    assert layer.pick_invite(group, 1, "acc2") is None
    now[0] += 130
    assert layer.pick_invite(group, 1, "acc2") == group["invites"][0]


def test_multi_invite_rotation(config, accounts):
    group = {
        "id": -1000000002001,
        "invites": [
            "https://t.me/+rot0",
            "https://t.me/+rot1",
            "https://t.me/+rot2",
        ],
    }
    layer = BypassLayer(config, [group], accounts)
    now = [3000.0]
    layer.set_clock(lambda: now[0])

    layer.record_join(group, group["invites"][0], "acc0")
    assert layer.pick_invite(group, 0, "acc0") == group["invites"][1]

    layer.record_join(group, group["invites"][1], "acc0")
    assert layer.pick_invite(group, 0, "acc0") == group["invites"][2]

    layer.record_join(group, group["invites"][2], "acc0")
    assert layer.pick_invite(group, 0, "acc0") is None

    now[0] += 86401
    assert layer.pick_invite(group, 0, "acc0") == group["invites"][0]
