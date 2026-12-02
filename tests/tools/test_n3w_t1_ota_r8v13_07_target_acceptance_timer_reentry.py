from __future__ import annotations

import json
import sys
from contextlib import nullcontext
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import n3w_t1_core_updater_ha_recovery_startup as startup
from n3w_t1_core_updater_ha_acceptance import HA_ACCEPTANCE_RULE
from n3w_t1_core_updater_ha_usb_media import USB_MEASURED_USABLE_CAPACITY_MIN_BYTES
from n3w_t1_core_updater_ha_usb_state import (
    HA_USB_TX_SCHEMA,
    TARGET_WRITES_POSSIBLE,
    U11,
    U13B,
    HaUsbStateStore,
    validate_transaction_document,
)
from n3w_t1_core_updater_v2_common import UpdaterV2Error, canonical, sha256_bytes


def document(*, retry_after: int | None) -> dict[str, object]:
    state: dict[str, object] = {
        "attempts": 1,
    }
    if retry_after is not None:
        state["retry_after_unix"] = retry_after
    return {
        "status": "ACTIVE",
        "phase": U11,
        "recovery_required": False,
        "transaction_id_sha256": "8" * 64,
        "target_activation": TARGET_WRITES_POSSIBLE,
        "target_acceptance": state,
    }


def valid_u11_document(
    *,
    retry_after: int | None,
    attempts: int = 1,
    recovery_required: bool = False,
) -> dict[str, object]:
    created = 1_795_678_000
    authority = {
        "component": "homeassistant",
        "current_image_ref": "local/n3w-homeassistant:2026.10.4-5881590f",
        "current_image_identity": {
            "runtime_id": "sha256:" + "1" * 64,
            "portable_identity_sha256": "2" * 64,
        },
        "target_manifest_identity": {
            "release_identity": "ha-2026.10.0-r8-prep",
            "manifest_sha256": "3" * 64,
        },
        "target_image_ref": "local/n3w-homeassistant:2026.10.0-0c73235a",
        "target_archive_sha256": "4" * 64,
        "target_archive_size": 1024,
        "created_at_unix": created,
    }
    tx_id = sha256_bytes(canonical(authority))
    target_load_identity = {
        "schema": "gh.n3w-t1-portable-image-identity/1",
        "representation": "docker-save",
        "archive_sha256": authority["target_archive_sha256"],
        "archive_size_bytes": authority["target_archive_size"],
        "os": "linux",
        "architecture": "arm64",
        "variant": None,
        "config_digest": "sha256:" + "c" * 64,
        "manifest_digest": None,
        "index_digest": None,
        "config_semantics_sha256": "c" * 64,
        "rootfs_diff_ids": ["sha256:" + "d" * 64],
        "rootfs_diff_ids_sha256": sha256_bytes(canonical(["sha256:" + "d" * 64])),
    }
    target_material = {
        "kind": "target",
        "image_ref": authority["target_image_ref"],
        "archive_sha256": authority["target_archive_sha256"],
        "archive_size_bytes": authority["target_archive_size"],
        "portable_identity_sha256": sha256_bytes(canonical(target_load_identity)),
        "platform": "linux/arm64",
        "verified": True,
        "fsynced": True,
    }
    predecessor_material = {
        "kind": "predecessor",
        "image_ref": authority["current_image_ref"],
        "archive_sha256": "d" * 64,
        "archive_size_bytes": 2048,
        "portable_identity_sha256": "2" * 64,
        "platform": "linux/arm64",
        "verified": True,
        "fsynced": True,
    }
    backup_material = {
        "archive_sha256": "e" * 64,
        "archive_size_bytes": 512,
        "manifest_sha256": "f" * 64,
        "verified": True,
        "fsynced": True,
        "consistent_preupgrade_point": True,
        "complete_production_config": True,
        "storage_integrity_verified": True,
        "ownership_metadata_present": True,
        "confidentiality_protected": True,
        "authenticity_protected": True,
        "unsupported_external_state": False,
    }
    acceptance: dict[str, object] = {
        "rule": HA_ACCEPTANCE_RULE,
        "baseline": {"monitoring_path": "5" * 64, "protected_data": "6" * 64},
        "attempts": attempts,
    }
    if attempts > 0:
        acceptance["last_attempt_verdicts"] = {
            "monitoring_path": "EVIDENCE_UNAVAILABLE",
            "protected_data": "EVIDENCE_UNAVAILABLE",
        }
    if retry_after is not None:
        acceptance["retry_after_unix"] = retry_after
    doc: dict[str, object] = {
        "schema": HA_USB_TX_SCHEMA,
        "transaction_id_sha256": tx_id,
        "phase": U11,
        "status": "ACTIVE",
        **authority,
        "usb_binding_mode": "existing_filesystem",
        "usb_device_identity_public_fingerprint": "b" * 64,
        "usb_filesystem_uuid": "b72ac2fc-79a0-4fb8-888e-f35b0114f959",
        "usb_measured_usable_bytes": USB_MEASURED_USABLE_CAPACITY_MIN_BYTES,
        "usb_mount_authority": "uuid:b72ac2fc-79a0-4fb8-888e-f35b0114f959",
        "usb_capacity_verified": True,
        "target_artifact_verified": True,
        "predecessor_recovery_verified": True,
        "ha_data_backup_verified": True,
        "production_prestate_verified": True,
        "authorization_id_sha256": "7" * 64,
        "authorization_claimed": True,
        "authorization_consumed": True,
        "failure_code": None,
        "recovery_required": recovery_required,
        "updated_at_unix": created + 100,
        "prepared_image_materials": {
            "target": target_material,
            "predecessor": predecessor_material,
        },
        "install_recovery_materials": {
            "target": target_material,
            "predecessor": predecessor_material,
            "backup": backup_material,
        },
        "predecessor_start": {
            "launch_sha256": "8" * 64,
            "images": {
                "broker": {"reference": "local/n3w-mosquitto:2.1.2-3184566d", "runtime_id": "sha256:" + "a" * 64},
                "manager": {"reference": "local/greenhouse-manager:fresh-1cae18039eee", "runtime_id": "sha256:" + "b" * 64},
                "homeassistant": {
                    "reference": "local/n3w-homeassistant:2026.10.4-5881590f",
                    "runtime_id": "sha256:" + "1" * 64,
                },
            },
        },
        "predecessor_release_admission": {
            "internal_available_bytes": 8 * 1024**2,
            "install_required_bytes": 3 * 1024**2,
            "recovery_required_bytes": 3 * 1024**2,
        },
        "predecessor_release_intent": {"container_id": None},
        "predecessor_release_observed": True,
        "target_load_identity": target_load_identity,
        "target_loaded_image_id": "sha256:" + "9" * 64,
        "target_activation": TARGET_WRITES_POSSIBLE,
        "target_acceptance": acceptance,
    }
    return validate_transaction_document(doc)


class Store:
    def __init__(self, root: Path, value: dict[str, object]) -> None:
        self.root = root
        self.value = value

    def read(self) -> dict[str, object]:
        return self.value


class Runtime:
    def __init__(self) -> None:
        self.media_calls: list[tuple[Store, dict[str, object], bool]] = []

    def mounted_recovery_provider(
        self, store: Store, value: dict[str, object], *, require_original: bool = False
    ) -> object:
        self.media_calls.append((store, value, require_original))
        return object()


def test_u11_retry_wait_does_not_reenter_worker_before_deadline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path, document(retry_after=2_000_000_020))
    runtime = Runtime()
    monkeypatch.setattr(startup.time, "time", lambda: 2_000_000_000)

    assert startup._dispatch_pending_candidate(store, runtime) == "TARGET_ACCEPTANCE_WAITING"
    assert runtime.media_calls == []


@pytest.mark.parametrize(
    ("terminal_status", "expected"),
    [
        ("ACTIVE", "TARGET_ACCEPTANCE_PENDING"),
        ("COMMITTED", "COMMITTED"),
        ("ROLLED_BACK", "ROLLED_BACK"),
    ],
)
def test_u11_retry_timer_reenters_acceptance_without_install_replay(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    terminal_status: str,
    expected: str,
) -> None:
    store = Store(tmp_path, document(retry_after=2_000_000_000))
    runtime = Runtime()
    calls: list[object] = []
    monkeypatch.setattr(startup.time, "time", lambda: 2_000_000_001)

    class Recovery:
        def __init__(self, observed_store, observed_runtime, health) -> None:
            assert observed_store is store
            assert observed_runtime is runtime
            assert health is runtime

        def resume_target_acceptance(self, transaction_id, media_for) -> dict[str, str]:
            assert transaction_id == store.value["transaction_id_sha256"]
            calls.append(media_for(store.value))
            return {"status": terminal_status}

    monkeypatch.setattr(startup, "HaPredecessorRecovery", Recovery)
    monkeypatch.setattr(
        runtime,
        "install_requested",
        lambda _store: pytest.fail("INSTALL must not be replayed from U11"),
        raising=False,
    )

    assert startup._dispatch_pending_candidate(store, runtime) == expected
    assert len(runtime.media_calls) == 1
    assert runtime.media_calls[0][2] is True
    assert len(calls) == 1


@pytest.mark.parametrize("case", ["successor", "new_delay", "due"])
def test_u11_media_lookup_requires_locked_identity_and_deadline(tmp_path, monkeypatch, case):
    store = HaUsbStateStore(tmp_path / "state")
    now = 2_000_000_000
    selected = valid_u11_document(retry_after=now + 20 if case == "new_delay" else now - 1)
    store.write(selected)
    transaction_id = selected["transaction_id_sha256"] if case != "successor" else "f" * 64
    runtime = Runtime()
    recovery = startup.HaPredecessorRecovery(store, runtime, runtime)
    monkeypatch.setattr(startup.time, "time", lambda: now)
    media_reads = []

    def media_for(current):
        assert current == selected
        with pytest.raises(UpdaterV2Error, match="upgrade_transaction_busy"):
            with store.lock():
                pytest.fail("acceptance media lookup must hold the transaction lock")
        media_reads.append(current["transaction_id_sha256"])
        raise RuntimeError("simulated media unavailability")

    if case == "successor":
        with pytest.raises(UpdaterV2Error, match="ha_usb_target_acceptance_resume_not_admitted"):
            recovery.resume_target_acceptance(transaction_id, media_for)
    elif case == "new_delay":
        assert recovery.resume_target_acceptance(transaction_id, media_for) == selected
    else:
        with pytest.raises(RuntimeError, match="simulated media unavailability"):
            recovery.resume_target_acceptance(transaction_id, media_for)
    assert len(media_reads) == (1 if case == "due" else 0)
    assert store.read() == selected


def test_u11_main_pending_only_reenters_acceptance_instead_of_rollback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    store = HaUsbStateStore(tmp_path / "state")
    initial = valid_u11_document(retry_after=2_000_000_020, attempts=1)
    store.write(initial)
    runtime = Runtime()
    monkeypatch.setattr(startup, "HaUsbStateStore", lambda: HaUsbStateStore(store.root))
    monkeypatch.setattr(startup, "LocalHaPredecessorRuntime", lambda: runtime)
    monkeypatch.setattr(
        runtime,
        "require_rollback_boot_guard",
        lambda: pytest.fail("U11 pending acceptance must not enter rollback under pending_only=True"),
        raising=False,
    )
    monkeypatch.setattr(
        runtime,
        "install_requested",
        lambda _store: pytest.fail("INSTALL must not be replayed from U11"),
        raising=False,
    )

    # Before retry deadline: main(pending_only=True) waits without mutating transaction.
    monkeypatch.setattr(startup.time, "time", lambda: 2_000_000_000)
    assert startup.main(pending_only=True) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {"status": "TARGET_ACCEPTANCE_WAITING"}
    assert captured.err == ""
    assert store.read() == initial
    assert runtime.media_calls == []

    # After retry deadline: main(pending_only=True) dispatches resume_target_acceptance.
    calls: list[object] = []

    class Recovery:
        def __init__(self, observed_store, observed_runtime, health) -> None:
            assert observed_runtime is runtime
            assert health is runtime

        def resume_target_acceptance(self, transaction_id, media_for) -> dict[str, str]:
            assert transaction_id == initial["transaction_id_sha256"]
            calls.append(media_for(store.read()))
            return {"status": "COMMITTED"}

    monkeypatch.setattr(startup, "HaPredecessorRecovery", Recovery)
    monkeypatch.setattr(startup.time, "time", lambda: 2_000_000_025)
    assert startup.main(pending_only=True) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {"status": "COMMITTED"}
    assert captured.err == ""
    assert len(runtime.media_calls) == 1
    assert runtime.media_calls[0][2] is True
    assert len(calls) == 1


def test_u11_main_boot_takeover_strips_retry_after_before_rollback_write(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    store = HaUsbStateStore(tmp_path / "state")
    initial = valid_u11_document(retry_after=2_000_000_020, attempts=1)
    store.write(initial)
    events: list[str] = []

    class BootProvider:
        def restore_preupgrade_data(self) -> None:
            current = store.read()
            assert current is not None
            assert current["recovery_required"] is True
            assert "retry_after_unix" not in current["target_acceptance"]
            events.append("restore_preupgrade_data")
            journal = {
                "step": "PUBLISHED",
                "filesystem_id": 1,
                "original_inode": 100,
                "staged_inode": 200,
            }
            store.write({**current, "ha_data_restore": journal})

    class BootRuntime:
        def require_rollback_boot_guard(self) -> None:
            events.append("boot_guard")

        def quiesce_for_data_restore(self, _current: dict[str, object]) -> None:
            events.append("quiesce")

        def mounted_recovery_provider(
            self, _store: HaUsbStateStore, _doc: dict[str, object], *, require_original: bool = False
        ) -> BootProvider:
            events.append(f"media:{require_original}")
            return BootProvider()

        def mount_original_for_recovery(self, *_args: object, **_kwargs: object):
            return nullcontext()

        def ensure_rollback_predecessor(self, *_args: object) -> None:
            events.append("ensure_predecessor")

        def resume_published_predecessor(self, _current: dict[str, object]) -> None:
            events.append("resume_predecessor")

        def verify_published_predecessor_health(self, _current: dict[str, object]) -> None:
            events.append("verify_health")

    runtime = BootRuntime()
    monkeypatch.setattr(startup, "HaUsbStateStore", lambda: HaUsbStateStore(store.root))
    monkeypatch.setattr(startup, "LocalHaPredecessorRuntime", lambda: runtime)

    assert startup.main(pending_only=False) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {"status": "ROLLED_BACK"}
    assert captured.err == ""
    rolled = store.read()
    assert rolled is not None
    assert rolled["status"] == "ROLLED_BACK"
    assert rolled["phase"] == U13B
    assert rolled["recovery_required"] is False
    assert "retry_after_unix" not in rolled["target_acceptance"]
    assert events == [
        "boot_guard",
        "quiesce",
        "media:False",
        "restore_preupgrade_data",
        "ensure_predecessor",
        "resume_predecessor",
        "verify_health",
    ]

