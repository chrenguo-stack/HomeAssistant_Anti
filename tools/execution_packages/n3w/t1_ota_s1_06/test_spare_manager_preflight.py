from contextlib import nullcontext
from hashlib import sha256
from types import SimpleNamespace

import pytest

import spare_manager_preflight as preflight
from n3w_t1_core_updater_ha_recovery_startup import LocalHaPredecessorRuntime
from n3w_t1_core_updater_product_intent import ProductIntents
from n3w_t1_core_updater_v2 import MultiComponentCoreUpdater
from n3w_t1_core_updater_v2_state import V2StateStore
import n3w_t1_portable_image_identity as image_identity


def snapshot():
    return {
        "image_bindings": {name: values[0] for name, values in preflight.EXPECTED.items()},
        "image_binding_modes": dict.fromkeys(preflight.EXPECTED, "dynamic"),
        "runtime": {
            name: dict(image_ref=reference, image_id=image_id,
                       runtime_contract_sha256=contract, platform="linux/arm64")
            for name, (reference, image_id, contract) in preflight.EXPECTED.items()
        },
    }


@pytest.mark.parametrize("changed", ("manager", "homeassistant", "broker"))
def test_rejects_each_wrong_runtime_id(changed):
    observed = snapshot()
    preflight.verify_snapshot(observed)
    observed["runtime"][changed]["image_id"] = "sha256:" + "0" * 64
    with pytest.raises(preflight.PreflightError, match=f"predecessor_runtime_drift_{changed}"):
        preflight.verify_snapshot(observed)


def test_archive_is_authenticated_before_its_content_is_parsed(tmp_path, monkeypatch):
    archive = tmp_path / "candidate.tar"
    raw = b"image under test"
    archive.write_bytes(raw)
    monkeypatch.setattr(preflight, "ARCHIVE_BYTES", len(raw))
    monkeypatch.setattr(preflight, "ARCHIVE_SHA", sha256(raw).hexdigest())

    def parse(stream, **kwargs):
        assert stream.read() == raw
        assert kwargs["archive_sha256"] == preflight.ARCHIVE_SHA
        assert kwargs["expected_tag"] == preflight.BRIDGE
        kwargs["unpacked_sizes"].append(2048)
        return SimpleNamespace(config_digest=preflight.CONFIG_DIGEST)

    monkeypatch.setattr(image_identity, "parse_verified_load_archive", parse)
    assert preflight.verify_archive(archive) == 2048
    archive.write_bytes(b"!" * len(raw))
    with pytest.raises(preflight.PreflightError, match="candidate_archive_digest_mismatch"):
        preflight.verify_archive(archive)


def test_checks_healthy_idle_host_and_returns_no_baseline_contents(tmp_path, monkeypatch):
    store = V2StateStore(tmp_path)
    locked = []
    monkeypatch.setattr(preflight.subprocess, "check_output",
                        lambda *args, **kwargs: "256 " + preflight.HOST_FINGERPRINT)
    monkeypatch.setattr(preflight, "verify_archive", lambda archive: 2048)
    monkeypatch.setattr(preflight, "ARCHIVE_BYTES", 2048)
    monkeypatch.setattr(preflight.shutil, "disk_usage", lambda path: SimpleNamespace(free=4096))
    import n3w_t1_core_updater_v2_state as state_module
    monkeypatch.setattr(state_module, "V2StateStore", lambda: store)
    monkeypatch.setattr(store, "lock", lambda: nullcontext())

    def require_idle():
        locked.append(True)
        return {}

    monkeypatch.setattr(store, "require_idle", require_idle)
    monkeypatch.setattr(ProductIntents, "pending", lambda self: False)
    monkeypatch.setattr(LocalHaPredecessorRuntime, "inspect_v2", lambda self: snapshot())
    monkeypatch.setattr(LocalHaPredecessorRuntime, "assert_mutation_safe",
                        lambda self, name: None)
    monkeypatch.setattr(LocalHaPredecessorRuntime, "assert_component_upgradeable",
                        lambda self, name: None)
    monkeypatch.setattr(LocalHaPredecessorRuntime, "image_id", lambda self, target: None)
    monkeypatch.setattr(LocalHaPredecessorRuntime, "image_storage_available_bytes", lambda self: 4096)
    monkeypatch.setattr(MultiComponentCoreUpdater, "baseline",
                        lambda self: {"a1_hard_authority": {"private_marker": "internal"}})
    result = preflight.inspect_spare(tmp_path / "candidate.tar")
    assert locked and result["status"] == "PREFLIGHT_PASS"
    assert result["mutation"] is False and len(result["baseline_sha256"]) == 64
    assert "private_marker" not in repr(result)
    assert list(tmp_path.iterdir()) == []

    monkeypatch.setattr(ProductIntents, "pending", lambda self: True)
    with pytest.raises(preflight.PreflightError, match="product_intent_pending"):
        preflight.inspect_spare(tmp_path / "candidate.tar")
