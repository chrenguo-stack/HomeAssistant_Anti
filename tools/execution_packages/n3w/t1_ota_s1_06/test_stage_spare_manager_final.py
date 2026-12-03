import json
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest

import stage_spare_manager_final as final
import spare_manager_preflight as preflight
from test_spare_manager_preflight import snapshot
import n3w_t1_core_updater_release_contract as release_contract
import n3w_t1_core_updater_v2_state as state_module
from n3w_t1_core_updater_ha_recovery_startup import LocalHaPredecessorRuntime
from n3w_t1_core_updater_product_intent import ProductIntents
from n3w_t1_core_updater_release_contract import ComponentRelease
from n3w_t1_core_updater_v2 import MultiComponentCoreUpdater
from n3w_t1_core_updater_v2_common import A1_CLASSIFICATION_SHA256, UpgradeBaseline, canonical

HERE = Path(__file__).parent


@pytest.fixture
def lab(tmp_path, monkeypatch):
    previous = os.umask(0o077)
    try:
        # Only the fixture clock is held inside the signed test window.
        clock = SimpleNamespace(time=lambda: 1796268000)
        monkeypatch.setattr(final, "time", clock)
        monkeypatch.setattr(release_contract, "time", clock)
        import n3w_t1_core_updater_product_intent as product_module
        monkeypatch.setattr(product_module, "time", clock)
        package = tmp_path / "package"
        bridge = tmp_path / "bridge"
        for tag, directory in (("592bdeb15b49", package), ("025556e355aa", bridge)):
            subprocess.run(["unzip", "-q", str(HERE / f"s1-06-manager-offline-{tag}.zip"),
                            "-d", str(directory)], check=True)
        state = tmp_path / "state"
        state.mkdir()
        store = state_module.V2StateStore(state)
        authority = state / "signed-releases"
        (authority / "manager").mkdir(parents=True)
        (authority / "trust.json").write_bytes((bridge / "trust.json").read_bytes())
        accepted = json.loads((bridge / "release.json").read_bytes())["target"]
        (authority / "accepted-release.json").write_bytes(canonical(accepted))
        (authority / "manager" / "archive.tar").write_bytes(b"prior archive")
        archive = tmp_path / "candidate.tar"
        archive.write_bytes(b"final fixture archive")
        record = {"status": "COMMITTED", "phase": "COMMITTED", "component": "manager",
                  "transaction_id_sha256": final.BRIDGE_TRANSACTION, "target_runtime_image_id": final.BRIDGE_RUNTIME,
                  "signed_release": {"release_id": final.BRIDGE_RELEASE}, "authorization_consumed": True}
        observed = snapshot()
        observed["image_bindings"]["manager"] = preflight.BRIDGE
        observed["runtime"]["manager"].update(image_ref=preflight.BRIDGE, image_id=final.BRIDGE_RUNTIME)
        baseline = UpgradeBaseline(
            stack_images=observed["image_bindings"], image_binding_modes=observed["image_binding_modes"],
            platforms=dict.fromkeys(preflight.EXPECTED, "linux/arm64"),
            runtime_contract_sha256={name: item[2] for name, item in preflight.EXPECTED.items()},
            a1_hard_authority={"fixed_config": "fixture"}, a1_classification_sha256=A1_CLASSIFICATION_SHA256,
        )
        monkeypatch.setattr(preflight, "load_updater", lambda: None)
        monkeypatch.setattr(final.subprocess, "check_output",
                            lambda *args, **kwargs: "256 " + preflight.HOST_FINGERPRINT)
        monkeypatch.setattr(state_module, "V2StateStore", lambda: store)
        monkeypatch.setattr(store, "read", lambda: record)
        monkeypatch.setattr(LocalHaPredecessorRuntime, "inspect_v2", lambda self: observed)
        monkeypatch.setattr(LocalHaPredecessorRuntime, "require_manager_recovery_guard", lambda self: None)
        monkeypatch.setattr(LocalHaPredecessorRuntime, "image_storage_available_bytes", lambda self: 4096)
        monkeypatch.setattr(MultiComponentCoreUpdater, "baseline", lambda self: baseline.public())
        monkeypatch.setattr(MultiComponentCoreUpdater, "plan",
                            lambda self, target, baseline, archive: {"target_image_prestate": "ABSENT"})
        monkeypatch.setattr(MultiComponentCoreUpdater, "apply",
                            lambda *args, **kwargs: pytest.fail("staging must not install"))

        def verify_archive(self, stream):
            if stream.read() != b"final fixture archive":
                raise RuntimeError("fixture_archive_invalid")
            return 2048

        monkeypatch.setattr(ComponentRelease, "verify_archive", verify_archive)
        yield package, archive, store, authority, record, observed
    finally:
        os.umask(previous)


def test_publish_visible_one_click_and_preserve_bridge(lab):
    package, archive, store, authority, _, _ = lab
    staged = final.stage(package, archive)
    assert staged["status"] == "READY_FOR_HA_UPGRADE"
    panel = ProductIntents(store).panel()["offers"]["manager"]
    assert panel["next_action"] == "UPGRADE" and panel["offer_id"] == staged["offer_id"]
    assert not ProductIntents(store).pending()
    assert (authority / "manager/archive.tar").read_bytes() == b"final fixture archive"
    previous, = list(store.root.glob(".s1-06-manager-final-*/signed-releases/manager/archive.tar"))
    assert previous.read_bytes() == b"prior archive"
    assert final.stage(package, archive) == staged
    assert len(list(store.root.glob(".s1-06-manager-final-*"))) == 1


def test_runtime_drift_refused_before_publish(lab):
    package, archive, _, authority, _, observed = lab
    observed["runtime"]["manager"]["image_id"] = "sha256:" + "a" * 64
    with pytest.raises(final.StageStop, match="spare_runtime_changed"):
        final.stage(package, archive)
    assert not (authority / "manager-product-approval.json").exists()


def test_corrupt_archive_keeps_original_cache(lab):
    package, archive, store, authority, _, _ = lab
    archive.write_bytes(b"corrupt")
    with pytest.raises(RuntimeError, match="fixture_archive_invalid"):
        final.stage(package, archive)
    assert (authority / "manager/archive.tar").read_bytes() == b"prior archive"
    assert not list(store.root.glob(".s1-06-manager-final-*"))


def test_failed_offer_validation_undoes_atomic_publication(lab, monkeypatch):
    package, archive, store, authority, _, _ = lab
    monkeypatch.setattr(ProductIntents, "_next", lambda *args, **kwargs: None)
    with pytest.raises(final.StageStop, match="prepared_product_offer_not_ready"):
        final.stage(package, archive)
    assert (authority / "manager/archive.tar").read_bytes() == b"prior archive"
    assert not (authority / "manager-product-approval.json").exists()
    assert not list(store.root.glob(".s1-06-manager-final-*"))
