from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import n3w_t1_core_updater_bootstrap as bootstrap
from n3w_t1_core_updater_ha_ipc import HaUsbIpcExecutor
from n3w_t1_core_updater_ha_usb_state import HaUsbStateStore
from n3w_t1_core_updater_product_intent import JOURNAL_FILE, JOURNAL_SCHEMA, REQUEST_SCHEMA, ProductIntents
from n3w_t1_core_updater_v2_common import UpdaterV2Error
from n3w_t1_core_updater_v2_state import V2StateStore


def write_record(path: Path, record: dict) -> None:
    path.write_text(json.dumps(record), encoding="utf-8")
    path.chmod(0o600)


@pytest.fixture
def host(tmp_path):
    state = tmp_path / "state"
    state.mkdir(mode=0o700)
    releases = tmp_path / "releases"
    previous = releases / "0.1.0" / "ha-recovery.pyz"
    previous.parent.mkdir(parents=True)
    with ZipFile(previous, "w") as archive:
        archive.writestr("__main__.py", "print('accepted predecessor process')\n")
    activation = state / bootstrap.ACTIVATION_RECORD
    record = {
        "schema": bootstrap.ACTIVATION_SCHEMA,
        "phase": "TRIAL",
        "accepted": {
            "version": "0.1.0", "pyz_sha256": hashlib.sha256(previous.read_bytes()).hexdigest(),
        },
        "transaction": {
            "candidate": {"version": "0.2.0", "pyz_sha256": "b" * 64},
            "authorization_sha256": "c" * 64,
            "manifest_sha256": "d" * 64,
            "boot_sha256": "e" * 64,
            "deadline_monotonic": 120,
        },
    }
    write_record(state / bootstrap.INSTALLED_RECORD, {
        "schema": bootstrap.INSTALLED_SCHEMA, "updater_version": "0.1.0",
        "updater_pyz_sha256": record["accepted"]["pyz_sha256"], "highest_accepted_version": "0.2.0",
    })
    return state, releases, previous, activation, record


def test_new_process_runs_verified_predecessor_when_trial_never_started(host):
    state, releases, _, activation, record = host
    # The staged candidate is absent, and the persisted boot identity belongs to the previous boot.
    assert not (releases / "0.2.0").exists()
    write_record(activation, record)
    invocation = (
        "import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
        "from n3w_t1_core_updater_bootstrap import main; "
        "raise SystemExit(main([], state_root=Path(sys.argv[2]), releases=Path(sys.argv[3])))"
    )
    result = subprocess.run(
        (sys.executable, "-I", "-c", invocation, str(ROOT / "tools"), str(state), str(releases)),
        capture_output=True, text=True, check=True,
    )
    assert result.stdout.strip() == "accepted predecessor process"
    observed = json.loads(activation.read_bytes())
    assert observed == {**record, "phase": "RESTORING"}
    assert activation.stat().st_mode & 0o777 == 0o600
    with V2StateStore(state).lock():
        with pytest.raises(UpdaterV2Error, match="updater_maintenance_active"):
            V2StateStore(state).require_idle()


@pytest.mark.parametrize("reason", ["deadline", "explicit"])
def test_recovery_selection_keeps_obligation_until_verified(host, reason):
    state, releases, previous, activation, record = host
    write_record(activation, record)
    assert bootstrap.select_updater(state, releases, boot_sha256="e" * 64, now=119) == (previous, "TRIAL")
    args = {"boot_sha256": "e" * 64, "now": 120} if reason == "deadline" else {"restore": True}
    assert bootstrap.select_updater(state, releases, **args) == (previous, "RESTORING")
    persisted = activation.read_bytes()
    assert bootstrap.select_updater(state, releases, restore=True) == (previous, "RESTORING")
    assert activation.read_bytes() == persisted


def test_predecessor_digest_drift_retains_recovery_obligation(host):
    state, releases, previous, activation, record = host
    write_record(activation, record)
    previous.write_bytes(b"unexpected predecessor")
    with pytest.raises(bootstrap.BootstrapError, match="updater_slot_digest_mismatch"):
        bootstrap.select_updater(state, releases, restore=True)
    assert json.loads(activation.read_bytes()) == record
    with pytest.raises(UpdaterV2Error, match="updater_maintenance_active"):
        V2StateStore(state).require_idle()


def test_invalid_updater_state_blocks_new_writes_but_leaves_readonly_snapshot(host):
    state, releases, _, activation, record = host
    record["phase"] = "UNKNOWN"
    write_record(activation, record)
    errors = "updater_activation_record_invalid"
    with pytest.raises(bootstrap.BootstrapError, match=errors):
        bootstrap.select_updater(state, releases, restore=True)
    store = V2StateStore(state)
    with store.lock():
        assert store.read_transaction_snapshot()[1] is None
        with pytest.raises(UpdaterV2Error, match=errors):
            store.require_idle()


@pytest.mark.parametrize("state_value", ["QUEUED", "RUNNING"])
def test_pending_product_intent_blocks_claiming_updater_maintenance(host, state_value):
    state, _, _, activation, record = host
    write_record(activation, {**record, "phase": "COMMITTED", "transaction": None})
    offer = "manager:" + "f" * 64
    write_record(state / JOURNAL_FILE, {
        "schema": JOURNAL_SCHEMA,
        "active": offer,
        "offers": {offer: {"digest": "f" * 64, "action": "UPGRADE", "state": state_value, "transaction": None}},
    })
    store = V2StateStore(state)
    with store.lock():
        assert store.read_transaction_snapshot()[1] is None
        with pytest.raises(UpdaterV2Error, match="product_intent_pending"):
            store.require_idle_for_updater()


def test_active_maintenance_rejects_ha_and_product_submissions_before_resolving_offers(host):
    state, _, _, activation, record = host
    write_record(activation, {**record, "phase": "RESTORING"})
    product = ProductIntents(V2StateStore(state))
    with pytest.raises(UpdaterV2Error, match="updater_maintenance_active"):
        product.handle({
            "schema": REQUEST_SCHEMA, "operation": "submit",
            "component": "manager", "offer_id": "a" * 64, "action": "UPGRADE",
        })
    ha = HaUsbIpcExecutor(store=HaUsbStateStore(state), admission_resolver=None)
    with pytest.raises(UpdaterV2Error, match="updater_maintenance_active"):
        ha.submit("PREPARE", "a" * 64)
    assert not (state / JOURNAL_FILE).exists()
