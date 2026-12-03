from copy import deepcopy
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

import install_spare_manager_bridge as bridge
import spare_manager_preflight as preflight
from test_spare_manager_preflight import snapshot
import n3w_t1_core_updater_release_contract as release_contract
import n3w_t1_core_updater_v2_state as state_module
from n3w_t1_core_updater_ha_recovery_startup import LocalHaPredecessorRuntime
from n3w_t1_core_updater_product_intent import ProductIntents
from n3w_t1_core_updater_release_contract import ComponentRelease
from n3w_t1_core_updater_v2 import MultiComponentCoreUpdater
from n3w_t1_core_updater_v2_common import A1_CLASSIFICATION_SHA256, UpgradeBaseline, canonical, sha256_bytes

BUNDLE = Path(__file__).with_name("s1-06-manager-offline-025556e355aa.zip")


@pytest.fixture
def host_fixture(tmp_path, monkeypatch):
    previous = os.umask(0o077)
    try:
        clock = SimpleNamespace(time=lambda: 1796266000)
        monkeypatch.setattr(bridge, "time", clock)
        monkeypatch.setattr(release_contract, "time", clock)
        existing = snapshot()
        baseline = UpgradeBaseline(
            stack_images=existing["image_bindings"], image_binding_modes=existing["image_binding_modes"],
            platforms=dict.fromkeys(preflight.EXPECTED, "linux/arm64"),
            runtime_contract_sha256={name: item[2] for name, item in preflight.EXPECTED.items()},
            a1_hard_authority={"fixed_config": "mock"}, a1_classification_sha256=A1_CLASSIFICATION_SHA256,
        )
        state_path = tmp_path / "state"
        state_path.mkdir(mode=0o700)
        store = state_module.V2StateStore(state_path)
        archive = tmp_path / "mock.tar"
        archive.write_bytes(b"synthetic exact image")
        observed = {"snapshot": existing, "record": None, "apply_calls": 0}
        real_authenticate = bridge.authenticate_bundle

        def bind_synthetic_baseline(path):
            docs = real_authenticate(path)
            binding = json.loads(docs["binding.json"])
            binding["baseline_sha256"] = sha256_bytes(canonical(baseline.public()))
            docs["binding.json"] = canonical(binding)
            return docs

        monkeypatch.setattr(bridge, "authenticate_bundle", bind_synthetic_baseline)
        monkeypatch.setattr(preflight, "load_updater", lambda: None)
        original = bridge.subprocess.check_output

        def authenticate_t1(command, *args, **kwargs):
            if command[0] == "/usr/bin/ssh-keygen":
                return "256 " + preflight.HOST_FINGERPRINT
            return original(command, *args, **kwargs)

        monkeypatch.setattr(bridge.subprocess, "check_output", authenticate_t1)
        monkeypatch.setattr(state_module, "V2StateStore", lambda: store)
        monkeypatch.setattr(store, "read", lambda: observed["record"])
        monkeypatch.setattr(ProductIntents, "pending", lambda self: False)
        monkeypatch.setattr(LocalHaPredecessorRuntime, "inspect_v2", lambda self: deepcopy(observed["snapshot"]))
        monkeypatch.setattr(LocalHaPredecessorRuntime, "require_manager_recovery_guard", lambda self: None)
        monkeypatch.setattr(LocalHaPredecessorRuntime, "image_storage_available_bytes", lambda self: 4096)
        monkeypatch.setattr(MultiComponentCoreUpdater, "baseline", lambda self: baseline.public())
        monkeypatch.setattr(MultiComponentCoreUpdater, "plan",
                            lambda self, target, baseline, archive: {"target_image_prestate": "ABSENT"})

        def check_archive(self, stream):
            if stream.read() != b"synthetic exact image":
                raise RuntimeError("mock_tar_digest_mismatch")
            return 2048

        monkeypatch.setattr(ComponentRelease, "verify_archive", check_archive)
        yield store, archive, observed
    finally:
        os.umask(previous)


@pytest.mark.parametrize("terminal", ("COMMITTED", "ROLLED_BACK"))
def test_existing_engine_receipt_and_safe_repeat(host_fixture, monkeypatch, terminal):
    store, archive, observed = host_fixture

    def engine_apply(self, target, baseline, source, **kwargs):
        observed["apply_calls"] += 1
        current = store.root / "signed-releases" / "manager"
        assert source == current / "archive.tar"
        grant = json.loads((current / "install-authorization.json").read_bytes())
        assert grant["intent_sha256"] == sha256_bytes(kwargs["authorization_id"].encode())
        assert kwargs["expected_release_id"] == bridge.RELEASE_ID
        target_id = "sha256:" + "5" * 64
        observed["record"] = {
            "component": "manager", "signed_release": grant["release"],
            "transaction_id_sha256": grant["transaction_id"], "status": terminal, "phase": terminal,
            "authorization_consumed": True, "authorization_id_sha256": grant["intent_sha256"],
            "target_runtime_image_id": target_id,
        }
        if terminal == "ROLLED_BACK":
            raise RuntimeError("fake_target_failure")
        observed["snapshot"]["runtime"]["manager"].update(image_id=target_id, image_ref=preflight.BRIDGE)
        observed["snapshot"]["image_bindings"]["manager"] = preflight.BRIDGE
        return {"transaction_status": terminal}

    monkeypatch.setattr(MultiComponentCoreUpdater, "apply", engine_apply)
    receipt = bridge.perform_install(BUNDLE, archive)
    assert receipt["status"] == terminal
    assert (receipt["accepted_release_id"] == bridge.RELEASE_ID) == (terminal == "COMMITTED")
    assert receipt["running_image_ids"]["broker"] == preflight.EXPECTED["broker"][1]
    assert receipt["running_image_ids"]["homeassistant"] == preflight.EXPECTED["homeassistant"][1]
    assert bridge.perform_install(BUNDLE, archive) == receipt
    assert observed["apply_calls"] == 1


def test_bad_archive_is_never_published(host_fixture):
    store, archive, _ = host_fixture
    archive.write_bytes(b"corrupt")
    with pytest.raises(RuntimeError, match="mock_tar_digest_mismatch"):
        bridge.perform_install(BUNDLE, archive)
    assert not (store.root / "signed-releases").exists()


def test_unrelated_authority_is_preserved(host_fixture):
    store, archive, _ = host_fixture
    directory = store.root / "signed-releases"
    directory.mkdir(mode=0o700)
    unrelated = directory / "other-authority.json"
    unrelated.write_text("{}")
    with pytest.raises((RuntimeError, OSError)):
        bridge.perform_install(BUNDLE, archive)
    assert list(directory.iterdir()) == [unrelated]


def test_durable_prepared_cache_after_pre_apply_interruption(host_fixture, monkeypatch):
    store, archive, _ = host_fixture

    def before_apply(*args, **kwargs):
        raise RuntimeError("test_interruption_before_apply")

    monkeypatch.setattr(MultiComponentCoreUpdater, "apply", before_apply)
    with pytest.raises(RuntimeError, match="test_interruption_before_apply"):
        bridge.perform_install(BUNDLE, archive)
    cache = store.root / "signed-releases" / "manager"
    grant = (cache / "install-authorization.json").read_bytes()
    with pytest.raises(RuntimeError, match="test_interruption_before_apply"):
        bridge.perform_install(BUNDLE, archive)
    assert (cache / "install-authorization.json").read_bytes() == grant
