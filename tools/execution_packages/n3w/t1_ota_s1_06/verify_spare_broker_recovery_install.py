#!/usr/bin/env python3
"""Verify the installer at the boundary between the exact predecessor and patched PYZ."""

from argparse import ArgumentParser
from contextlib import ExitStack, nullcontext
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import recover_spare_broker_application as repair

parser = ArgumentParser(description=__doc__)
parser.add_argument("--predecessor", required=True, type=Path)
parser.add_argument("--patched", required=True, type=Path)
parser.add_argument("--accepted-manifest", required=True, type=Path)
args = parser.parse_args()
archive, new = args.predecessor.resolve(strict=True), args.patched.resolve(strict=True)
original = archive.read_bytes()
candidate = new.read_bytes()
assert repair.sha(original) == repair.PREDECESSOR_SHA
assert repair.sha(candidate) == repair.PATCH_SHA
sys.path.insert(0, str(archive))
import n3w_t1_core_updater_host as host_module
from n3w_t1_core_stack_release import canonical

assert str(host_module.__file__).startswith(str(archive) + "/")
assert not hasattr(host_module.LocalHost, "broker_peer_start_condition_failed")
with TemporaryDirectory() as temp, ExitStack() as stack:
    root = Path(temp)
    installed = root / "ha-recovery.pyz"
    installed.write_bytes(original)
    installed.chmod(0o755)
    state_root = root / "state"
    accepted = state_root / "signed-releases" / "accepted-release.json"
    accepted.parent.mkdir(parents=True, mode=0o700)
    manifest = args.accepted_manifest
    accepted.write_bytes(canonical(json.loads(manifest.read_bytes())["target"]))
    accepted.chmod(0o600)
    peer_runtimes = {"manager": {"image_ref": "fixture-manager"}, "homeassistant": {"image_ref": "fixture-ha"}}
    boot = "a" * 64
    ledger = {
        "transaction_id_sha256": repair.TRANSACTION, "status": "RECOVERING", "phase": "B9_ROLLING_BACK",
        "rollback_step": "VERIFYING_PREDECESSOR", "authorization_consumed": True, "recovery_required": True,
        "signed_release": {"release_id": repair.SIGNED_RELEASE}, "predecessor_image": repair.BROKER,
        "predecessor_image_id": repair.BROKER_ID, "predecessor_health": {
            "verdict": "PROVEN_FAIL", "reason": "broker_predecessor_stopped_after_start",
        },
        "broker_data_restore": {"step": "CLEANED"}, "predecessor_start_boot": boot,
        "pre_peer_runtime": peer_runtimes,
    }
    store = SimpleNamespace(lock=nullcontext, require_idle=lambda **_: {"broker": ledger}, root=state_root)
    sample = {"application_state": "stopped", "image_bindings": {
        "broker": repair.BROKER, "manager": "fixture-manager", "homeassistant": "fixture-ha",
    }}
    host = host_module.LocalHost()
    methods = {
        "broker_recovery_boot_identity": boot, "require_manager_recovery_guard": None,
        "require_broker_recovery_dispatch": None, "observe_state_v2": sample, "broker_continuity": None,
    }
    for method, result in methods.items():
        stack.enter_context(patch.object(host_module.LocalHost, method, autospec=True, return_value=result))
    stack.enter_context(patch.object(repair, "UPDATER", installed))
    expected_command = ("systemctl", "show", "--property=Result", "--value", "n3wfc4-services-activation.service")
    condition = stack.enter_context(patch.object(subprocess, "check_output", return_value=b"success\n"))
    try:
        repair.install(store, host, candidate, original)
    except RuntimeError as error:
        assert str(error) == "unexpected_application_start_state"
    else:
        raise AssertionError("unexpected service result passed")
    condition.assert_called_once_with(expected_command, timeout=10)
    assert installed.read_bytes() == original
    assert not list(state_root.glob("s1-06-broker-gate-predecessor-*"))
    condition.reset_mock(return_value=True)
    condition.return_value = b"exec-condition\n"
    backup = repair.install(store, host, candidate, original)
    condition.assert_called_once_with(expected_command, timeout=10)
    assert (backup / installed.name).read_bytes() == original
    assert installed.read_bytes() == candidate and installed.stat().st_mode & 0o777 == 0o755
print("Verified with LocalHost imported from the exact predecessor PYZ; refused wrong Result and staged patched PYZ on exec-condition")
