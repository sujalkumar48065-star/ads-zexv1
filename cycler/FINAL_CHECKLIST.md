# file: FINAL_CHECKLIST.md
# Pre-flight checklist

- [ ] `config.json` `api_id` / `api_hash` filled and non-zero.
- [ ] `sessions.json` has one valid StringSession per account.
- [ ] `sessions_generated.json` and `sessions.json` are not both committed.
- [ ] `proxies.json` has one proxy per account, all distinct.
- [ ] `groups.json` was produced by `groups_builder.py`; no duplicate hashes.
- [ ] `groups.json` ids are negative `-100...` ids, or intentionally null.
- [ ] `pytest -q tests/` passes with zero failures.
- [ ] `python verify_acceptance.py` prints 9/9 PASS.
- [ ] `bash deploy.sh` refuses to start while `api_id` is 0 or `api_hash` is empty.
- [ ] `bash deploy.sh` prints the dashboard command after launch.
- [ ] `python status_dashboard.py` shows every account active after 2 minutes.
- [ ] `cycler.log` has `[BOOT] accounts=N groups=M` and a first `[JOIN]` within 5 minutes.
- [ ] No account is in cooldown or suspended without a matching `[FLOOD]` / `[SUSPEND]`.
- [ ] `state.json` is updating every 30 seconds (`[STATE_SAVE]`).
- [ ] systemd unit installed and enabled, or the screen session is alive.
- [ ] The original `ads by zexv1.py` is untouched; all edits are in `ads by zexv2`.
