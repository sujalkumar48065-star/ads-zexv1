# file: tests/test_state_persistence.py
import os

from ghost_cycler import CyclerState, load_state, save_state


def make_state():
    state = CyclerState()
    state.last_joined = {"acc1|-1001": 1234.5, "acc2|-1002": 2345.5}
    state.account_cooldowns = {"acc1": 9999.0}
    state.pending_leave.append([-1001, 1500.0, "acc1"])
    state.pending_leave.append([-1002, 1600.0, "acc2"])
    state.group_owner = {-1001: "acc1", -1002: None}
    state.suspended = {"acc3": 8888.0}
    state.boot_ts = 1111.0
    return state


def test_save_is_atomic_and_load_round_trips(temp_state_path):
    state = make_state()
    save_state(state, temp_state_path)
    assert os.path.exists(temp_state_path)
    assert not os.path.exists(temp_state_path + ".tmp")

    loaded = load_state(temp_state_path)
    assert loaded.last_joined == state.last_joined
    assert loaded.account_cooldowns == state.account_cooldowns
    assert list(loaded.pending_leave) == list(state.pending_leave)
    assert loaded.group_owner == {-1001: "acc1", -1002: None}
    assert loaded.suspended == state.suspended
    assert loaded.boot_ts == state.boot_ts


def test_crash_reload_is_identical(temp_state_path):
    state = make_state()
    save_state(state, temp_state_path)
    del state
    first = load_state(temp_state_path)
    del first
    second = load_state(temp_state_path)
    assert second.to_dict()["last_joined"] == make_state().last_joined
    assert second.to_dict()["pending_leave"] == [
        [-1001, 1500.0, "acc1"],
        [-1002, 1600.0, "acc2"],
    ]
