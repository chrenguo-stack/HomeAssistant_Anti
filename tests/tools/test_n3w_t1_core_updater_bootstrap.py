from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import time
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


class IsolatedRuntime:
    def __init__(self, state, releases, previous, *, fault=None):
        self.state = state
        self.releases = releases
        self.previous = previous
        self.fault = fault
        self.restarts = []
        self.running = None

    def verify_slot(self, path):
        if path != self.previous and self.fault == "candidate_self_test":
            raise bootstrap.BootstrapError("fixture_candidate_self_test_failed")
        subprocess.run((sys.executable, "-I", str(path)), check=True, capture_output=True)

    def restart_ipc(self):
        path, phase = bootstrap.select_updater(self.state, self.releases, ipc=True)
        self.restarts.append(path)
        with V2StateStore(self.state).lock():
            with pytest.raises(UpdaterV2Error, match="updater_maintenance_active"):
                V2StateStore(self.state).require_idle()
        if path != self.previous:
            assert phase == "VERIFYING"
            assert bootstrap.select_updater(self.state, self.releases)[0] == self.previous
            assert bootstrap.select_updater(self.state, self.releases, ipc=True)[0] == self.previous
            if self.fault == "candidate_start":
                raise bootstrap.BootstrapError("fixture_candidate_start_failed")
        self.running = path

    def verify_ipc(self, path):
        assert self.running == path
        if self.fault == "predecessor_health" and path == self.previous:
            raise bootstrap.BootstrapError("fixture_predecessor_unsafe")
        if self.fault == "wrong_ipc_identity" and path != self.previous:
            raise bootstrap.BootstrapError("fixture_ipc_wrong_pid")
        return path

    def require_same_process(self, path, identity):
        assert path == self.running == identity


@pytest.fixture
def ready_switch(host):
    state, releases, previous, activation, record = host
    candidate = releases / "0.2.0" / "ha-recovery.pyz"
    candidate.parent.mkdir()
    with ZipFile(candidate, "w") as archive:
        archive.writestr("__main__.py", "print('trial candidate process')\n")
    record["transaction"].update({
        "candidate": {"version": "0.2.0", "pyz_sha256": hashlib.sha256(candidate.read_bytes()).hexdigest()},
        "boot_sha256": bootstrap._boot_sha256(),
        "deadline_monotonic": int(time.monotonic() + 60),
    })
    write_record(activation, record)
    return state, releases, previous, candidate, activation, record


def test_switch_single_claim_keeps_predecessor_and_commits_only_after_ipc(ready_switch, tmp_path):
    state, releases, previous, candidate, activation, record = ready_switch
    runtime = IsolatedRuntime(state, releases, previous)
    assert bootstrap.activate_trial(state, releases, runtime, host_root=tmp_path) == {
        "phase": "COMMITTED", "recovery_required": False,
    }
    assert runtime.restarts == [candidate]
    assert bootstrap.select_updater(state, releases)[0] == candidate
    assert json.loads(activation.read_bytes()) == {
        **record, "phase": "COMMITTED", "accepted": record["transaction"]["candidate"],
    }
    assert previous.is_file()
    with pytest.raises(bootstrap.BootstrapError, match="updater_trial_not_armed"):
        bootstrap.activate_trial(state, releases, runtime, host_root=tmp_path)
    assert runtime.restarts == [candidate]
    with V2StateStore(state).lock():
        V2StateStore(state).require_idle()


@pytest.mark.parametrize("fault", ["candidate_self_test", "candidate_start", "wrong_ipc_identity", "candidate_missing"])
def test_failed_switch_uses_verified_predecessor_and_preserves_watermark(ready_switch, tmp_path, fault):
    state, releases, previous, candidate, activation, record = ready_switch
    runtime = IsolatedRuntime(state, releases, previous, fault=fault)
    if fault == "candidate_missing":
        candidate.unlink()
    assert bootstrap.activate_trial(state, releases, runtime, host_root=tmp_path) == {
        "phase": "ROLLED_BACK", "recovery_required": False,
    }
    assert runtime.restarts == (
        [candidate, previous] if fault in {"candidate_start", "wrong_ipc_identity"} else [previous]
    )
    assert json.loads(activation.read_bytes()) == {**record, "phase": "ROLLED_BACK"}
    installed = json.loads((state / bootstrap.INSTALLED_RECORD).read_bytes())
    assert installed["updater_version"] == "0.1.0"
    assert installed["highest_accepted_version"] == "0.2.0"


def test_cut_after_candidate_install_record_restores_on_new_controller(ready_switch, tmp_path, monkeypatch):
    state, releases, previous, candidate, activation, record = ready_switch
    runtime = IsolatedRuntime(state, releases, previous)
    write = bootstrap._write_record

    class PowerCut(BaseException):
        pass

    def interrupt(*args):
        if args[2] == bootstrap.ACTIVATION_RECORD and args[3]["phase"] == "COMMITTED":
            raise PowerCut
        write(*args)

    with monkeypatch.context() as context:
        context.setattr(bootstrap, "_write_record", interrupt)
        with pytest.raises(PowerCut):
            bootstrap.activate_trial(state, releases, runtime, host_root=tmp_path)
    assert json.loads(activation.read_bytes())["phase"] == "COMMITTING"
    assert json.loads((state / bootstrap.INSTALLED_RECORD).read_bytes())["updater_version"] == "0.2.0"
    assert runtime.restarts == [candidate]
    with V2StateStore(state).lock():
        with pytest.raises(UpdaterV2Error, match="updater_maintenance_active"):
            V2StateStore(state).require_idle()
    retry = IsolatedRuntime(state, releases, previous, fault="predecessor_health")
    with pytest.raises(bootstrap.BootstrapError, match="fixture_predecessor_unsafe"):
        bootstrap.resume_recovery(state, releases, retry)
    assert json.loads(activation.read_bytes()) == {**record, "phase": "RESTORING"}
    assert json.loads((state / bootstrap.INSTALLED_RECORD).read_bytes())["updater_version"] == "0.2.0"
    retry.fault = None
    assert bootstrap.resume_recovery(state, releases, retry)["phase"] == "ROLLED_BACK"
    assert json.loads((state / bootstrap.INSTALLED_RECORD).read_bytes())["updater_version"] == "0.1.0"


def test_orphaned_switch_cannot_start_candidate_on_socket_restart(ready_switch):
    state, releases, previous, _, activation, record = ready_switch
    write_record(activation, {**record, "phase": "SWITCHING"})
    assert bootstrap.select_updater(state, releases, ipc=True) == (previous, "RESTORING")


def test_enrolled_host_with_missing_activation_fails_closed(host):
    state, _, _, _, _ = host
    write_record(state / "updater-bootstrap.json", {})
    with V2StateStore(state).lock():
        assert V2StateStore(state).read_transaction_snapshot()[1] is None
        with pytest.raises(UpdaterV2Error, match="updater_activation_record_missing"):
            V2StateStore(state).require_idle()
