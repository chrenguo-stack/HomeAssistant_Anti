"""KF-159 regression guard: post-reboot rollback material verification on ro,noload USB mount."""

from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tools"))

import n3w_t1_core_updater_ha_mounted_media as mounted_media
from n3w_t1_core_updater_ha_backup import HaDataBackupRecord
from n3w_t1_core_updater_ha_recovery import ImageRecoveryRecord
from n3w_t1_core_updater_ha_usb import (
    record_existing_media_bound,
    record_target_ready,
    request_prepare,
    start_target_preparation,
)
from n3w_t1_core_updater_ha_usb_media import (
    USB_FILESYSTEM,
    USB_MEASURED_USABLE_CAPACITY_MIN_BYTES,
    UsbCapacityReport,
)
from n3w_t1_core_updater_ha_usb_state import (
    HaUsbStateStore,
    U11,
    new_transaction,
)
from n3w_t1_core_updater_v2_common import UpdaterV2Error

USB_UUID = "b72ac2fc-79a0-4fb8-888e-f35b0114f959"
PREDECESSOR_REF = "local/n3w-homeassistant:2026.10.4-5881590f"
TARGET_REF = "local/n3w-homeassistant:2026.10.0-0c73235a"


def _setup_ro_rollback_provider(tmp_path: Path, monkeypatch, *, mount_options: str):
    usb_root = tmp_path / "usb"
    usb_root.mkdir()
    pred_bytes = b"predecessor-archive-fixture-payload"
    pred_sha = hashlib.sha256(pred_bytes).hexdigest()
    target_sha = hashlib.sha256(b"target-archive-fixture-payload").hexdigest()

    store = HaUsbStateStore(tmp_path / "state")
    tx = record_target_ready(
        start_target_preparation(
            record_existing_media_bound(
                request_prepare(
                    new_transaction(
                        current_image_ref=PREDECESSOR_REF,
                        current_image_identity={"platform": "linux/arm64"},
                        target_manifest_identity={"release_identity": "homeassistant-r8-v13-2026.10.0-kf159"},
                        target_image_ref=TARGET_REF,
                        target_archive_sha256=target_sha,
                        target_archive_size=32,
                    )
                ),
                filesystem_uuid=USB_UUID,
                capacity_report=UsbCapacityReport(
                    measured_usable_bytes=USB_MEASURED_USABLE_CAPACITY_MIN_BYTES,
                    required_bytes=0,
                    measured_floor_bytes=USB_MEASURED_USABLE_CAPACITY_MIN_BYTES,
                    measured_floor_pass=True,
                    transaction_formula_pass=True,
                    capacity_pass=True,
                ),
            )
        ),
        target=ImageRecoveryRecord(
            "target", TARGET_REF, target_sha, 32, "a" * 64, "linux/arm64", True, True,
        ),
        predecessor=ImageRecoveryRecord(
            "predecessor", PREDECESSOR_REF, pred_sha, len(pred_bytes), "b" * 64, "linux/arm64", True, True,
        ),
    )

    tx_id = tx["transaction_id_sha256"]
    tx_dir = usb_root / "N3W-OTA" / tx_id
    tx_dir.mkdir(parents=True)
    (tx_dir / "predecessor.tar").write_bytes(pred_bytes)
    backup_dir = tx_dir / "ha-backup"
    backup_dir.mkdir(mode=0o700)

    backup_record = HaDataBackupRecord(
        archive_sha256="c" * 64,
        archive_size_bytes=128,
        manifest_sha256="d" * 64,
        verified=True,
        fsynced=True,
        consistent_preupgrade_point=True,
        complete_production_config=True,
        storage_integrity_verified=True,
        ownership_metadata_present=True,
        confidentiality_protected=True,
        authenticity_protected=True,
        unsupported_external_state=False,
    )
    verify_calls: list[tuple[int, str, HaDataBackupRecord]] = []

    def fake_verify(dir_fd: int, observed_tx_id: str, record: HaDataBackupRecord) -> HaDataBackupRecord:
        assert observed_tx_id == tx_id
        verify_calls.append((dir_fd, observed_tx_id, record))
        return record

    backup_helper = SimpleNamespace(verify=fake_verify)

    u11_tx = {
        **tx,
        "phase": U11,
        "recovery_required": True,
        "predecessor_start": {"launch_sha256": "f" * 64},
        "install_recovery_materials": {
            "target": tx["prepared_image_materials"]["target"],
            "predecessor": tx["prepared_image_materials"]["predecessor"],
            "backup": backup_record.public(),
        },
    }
    monkeypatch.setattr(store, "read", lambda: u11_tx)

    dev = mounted_media._device_number(usb_root.stat().st_dev)
    mounts = [
        {
            "target": str(usb_root),
            "fstype": USB_FILESYSTEM,
            "options": mount_options,
            "maj:min": dev,
            "fsroot": "/",
            "uuid": USB_UUID,
        }
    ]
    devices = [
        {
            "name": "/dev/sda",
            "type": "disk",
            "tran": "usb",
            "maj:min": "8:0",
            "children": [{"type": "part", "uuid": USB_UUID, "maj:min": dev}],
        }
    ]
    monkeypatch.setattr(mounted_media, "_protected_devices", lambda _: {"254:99"})
    monkeypatch.setattr(
        mounted_media,
        "_command_json",
        lambda command, *_: {"filesystems": mounts} if command == "findmnt" else {"blockdevices": devices},
    )

    provider = mounted_media.HaMountedBackupProvider(
        store=store,
        mountpoint=usb_root,
        internal_storage=tmp_path,
        backup=backup_helper,
        verify_quiesced=lambda: True,
    )
    return provider, backup_record, verify_calls


def test_kf159_verify_rollback_materials_allows_read_only_recovery_mount(tmp_path: Path, monkeypatch) -> None:
    """Post-reboot PrivateMounts=yes mounts USB with ro,noload; rollback verification must succeed."""
    provider, backup_record, verify_calls = _setup_ro_rollback_provider(
        tmp_path, monkeypatch, mount_options="ro,noload,nodev,nosuid,noexec"
    )

    # Rollback material verification (both predecessor.tar and ha-backup) must work on ro mount.
    provider.verify_rollback_materials(data_restore=True)
    assert len(verify_calls) == 1

    # Forward-install verify_backup() default (allow_read_only=False) must still reject ro mounts.
    with pytest.raises(UpdaterV2Error, match="ha_usb_original_mount_not_writable"):
        provider.verify_backup(backup_record)
