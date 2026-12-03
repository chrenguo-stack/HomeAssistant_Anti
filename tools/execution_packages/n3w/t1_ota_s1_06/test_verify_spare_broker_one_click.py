import json
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

import verify_spare_manager_one_click as receipt
from n3w_t1_core_updater_broker_state import B8, B10A, B10B
from n3w_t1_core_updater_product_intent import ProductIntents, _product_authorization_id
from n3w_t1_core_updater_v2_common import canonical, sha256_bytes


@pytest.fixture
def trial(tmp_path, monkeypatch):
    package = Path(__file__).parent / "n3w-t1-broker-ota-2.1.2-3184566d-signed.zip"
    with ZipFile(package) as bundle:
        raw_manifest = bundle.read("release.json")
    manifest = json.loads(raw_manifest)
    root = tmp_path / "signed-releases"
    (root / "broker").mkdir(parents=True)
    manifest_path = root / "broker/release.json"
    manifest_path.write_bytes(raw_manifest)
    manifest_path.chmod(0o600)
    accepted_path = root / "accepted-release.json"
    states = {"active": None, "offers": {}}
    offer_digest = "a" * 64
    transaction = sha256_bytes(canonical({"broker_product_offer_sha256": offer_digest}))
    entry = {"digest": offer_digest, "action": "UPGRADE", "state": "COMMITTED", "transaction": transaction}
    record = {
        "component": "broker", "status": "COMMITTED", "phase": B10A, "acceptance_attempts": 1,
        "authorization_consumed": True, "recovery_required": False, "transaction_id_sha256": transaction,
        "authorization_id_sha256": sha256_bytes(_product_authorization_id(offer_digest).encode()),
        "predecessor_image": receipt.BROKER_PREDECESSOR, "target_image": receipt.BROKER_TARGET,
        "target_runtime_image_id": receipt.BROKER_TARGET_ID,
        "signed_release": {
            "index_sequence": 3, "index_sha256": "b" * 64,
            "release_id": receipt.BROKER_RELEASE, "manifest_sha256": receipt.BROKER_MANIFEST,
        },
        "last_acceptance_report": {"verdict": "PASS"},
    }
    store = SimpleNamespace(root=tmp_path, read_broker_guard=lambda: record)
    product = ProductIntents(store)
    monkeypatch.setattr(product, "_journal", lambda: states)
    monkeypatch.setattr(product, "panel", lambda: {"offers": {"broker": {"offer_id": receipt.BROKER_OFFER}}})
    runtime = {}
    bindings = {}
    observed = {"runtime": runtime, "image_bindings": bindings, "homeassistant_http_status": 401,
                "mqtt_authenticated": {"homeassistant": True, "manager": True}}
    host = SimpleNamespace(inspect_v2=lambda: observed)

    def install_fixture(which):
        stack = manifest[which]
        accepted_path.write_bytes(canonical(stack))
        accepted_path.chmod(0o600)
        observed["image_binding_modes"] = stack["runtime_contract"]["image_binding_modes"]
        for name, image in stack["components"].items():
            reference = image["image"]
            bindings[name] = reference
            identity = receipt.BROKER_TARGET_ID if (name, which) == ("broker", "target") else (
                manifest["predecessor_runtime_image_ids"][name]
            )
            runtime[name] = {"image_ref": reference, "image_id": identity, "platform": image["platform"]}

    def report():
        return receipt.inspect_broker_upgrade(store, product, host)

    return SimpleNamespace(states=states, entry=entry, record=record, observed=observed,
                           install_fixture=install_fixture, report=report)


def test_broker_old_rollback_does_not_match_current_button(trial):
    trial.record.update(status="ROLLED_BACK", transaction_id_sha256="c" * 64)
    assert trial.report()["status"] == "NO_UPGRADE_REQUEST"
    trial.states["offers"]["broker:" + receipt.BROKER_OFFER] = trial.entry
    trial.entry["state"] = "QUEUED"
    pending = trial.report()
    assert pending["status"] == "QUEUED"
    assert "broker_phase" not in pending
    trial.entry["state"] = "COMMITTED"
    with pytest.raises(RuntimeError, match="exact_broker_receipt_unavailable"):
        trial.report()


@pytest.mark.parametrize("scheduled,remains", ((400, 100), (260, 0)))
def test_broker_progress_exposes_bounded_retry_and_only_safe_codes(trial, monkeypatch, scheduled, remains):
    monkeypatch.setattr(receipt.time, "time", lambda: 300)
    trial.states["offers"]["broker:" + receipt.BROKER_OFFER] = trial.entry
    trial.entry["state"] = "RUNNING"
    trial.record.update(
        phase=B8, status="RECOVERING", acceptance_attempts=2, max_acceptance_attempts=3,
        acceptance_next_attempt_at_unix=scheduled,
        last_acceptance_report={
            "verdict": "EVIDENCE_UNAVAILABLE",
            "failed_checks": ["broker_target_runtime_unavailable", "unexpected detailed input"],
        },
    )
    snapshot = trial.report()
    assert snapshot["acceptance_attempts"] == 2 and snapshot["max_acceptance_attempts"] == 3
    assert snapshot["next_attempt_in_seconds"] == remains
    assert snapshot["target_failed_checks"] == ["broker_target_runtime_unavailable"]
    assert snapshot["status"] == "RUNNING"


@pytest.mark.parametrize("state", ("COMMITTED", "ROLLED_BACK"))
def test_broker_checks_exact_terminal_state_and_services(trial, state):
    trial.states["offers"]["broker:" + receipt.BROKER_OFFER] = trial.entry
    trial.entry["state"] = state
    if state == "COMMITTED":
        trial.install_fixture("target")
    else:
        trial.record.update(status=state, phase=B10B, rollback_step="COMPLETED",
                            last_acceptance_report={"verdict": "PROVEN_FAIL"})
        trial.install_fixture("predecessor")
    report = trial.report()
    assert report["status"] == state
    assert report["running_broker"] == (receipt.BROKER_TARGET if state == "COMMITTED" else receipt.BROKER_PREDECESSOR)
    trial.observed["mqtt_authenticated"]["homeassistant"] = False
    with pytest.raises(RuntimeError, match="post_upgrade_health_unavailable"):
        trial.report()
    trial.observed["mqtt_authenticated"]["homeassistant"] = True
    trial.observed["runtime"]["manager"]["image_id"] = "sha256:" + "c" * 64
    with pytest.raises(RuntimeError, match="peer_runtime_image_changed"):
        trial.report()
