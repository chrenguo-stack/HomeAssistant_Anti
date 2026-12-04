from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = (
    REPO
    / "tools/execution_packages/n3w/t1_ota_r8v13_11/N3W_T1_R8V13_11_PART1_TX_D1_DRIFT_AND_LOAD_FAILURE_20261126.py"
)


def _load_module():
    spec = importlib.util.spec_from_file_location("r8v13_11_part1_d1", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_part1_d1_embedded_scripts_and_helpers_against_real_product_modules(
    tmp_path: Path,
) -> None:
    mod = _load_module()
    for name in (
        "REMOTE_IPC_STATUS_SCRIPT",
        "REMOTE_RUNTIME_PROBE_SCRIPT",
        "REMOTE_VALIDATE_TX_SCRIPT",
        "REMOTE_INSTALL_BINDING_SCRIPT",
    ):
        compile(getattr(mod, name), name, "exec")

    sys.path.insert(0, str(REPO / "tools"))
    from n3w_t1_core_updater_ha_ipc import _RELEASE_RE
    from n3w_t1_core_updater_ha_recovery import ImageRecoveryRecord
    from n3w_t1_core_updater_ha_usb import (
        record_existing_media_bound,
        record_target_ready,
        request_prepare,
        start_target_preparation,
    )
    from n3w_t1_core_updater_ha_usb_media import (
        USB_MEASURED_USABLE_CAPACITY_MIN_BYTES,
        UsbCapacityReport,
    )
    from n3w_t1_core_updater_ha_usb_state import HaUsbStateStore, new_transaction
    from n3w_t1_core_updater_v2_common import AUTHORIZATION_ID

    assert _RELEASE_RE.fullmatch(mod.RELEASE_IDENTITY) is not None
    assert AUTHORIZATION_ID.fullmatch(mod._build_install_authorization_id("tx-d1")) is not None

    # Verify flip_byte_in_place preserves inode/size and is perfectly reversible
    sample = tmp_path / "sample.bin"
    original_bytes = b"A" * 8192
    sample.write_bytes(original_bytes)
    ino_before = sample.lstat().st_ino
    orig_sha = mod.sha256_file(sample)
    o1, f1 = mod.flip_byte_in_place(sample, 4096)
    assert o1 == ord("A") and f1 == (ord("A") ^ 0x01)
    assert sample.lstat().st_ino == ino_before
    assert sample.lstat().st_size == len(original_bytes)
    assert mod.sha256_file(sample) != orig_sha
    mod.flip_byte_in_place(sample, 4096)
    assert mod.sha256_file(sample) == orig_sha

    store = HaUsbStateStore(tmp_path / "state")
    tx = record_target_ready(
        start_target_preparation(
            record_existing_media_bound(
                request_prepare(
                    new_transaction(
                        current_image_ref=mod.EXPECTED_PREDECESSOR_REF,
                        current_image_identity={"platform": "linux/arm64"},
                        target_manifest_identity={"release_identity": mod.RELEASE_IDENTITY},
                        target_image_ref=mod.EXPECTED_TARGET_REF,
                        target_archive_sha256=mod.EXPECTED_TARGET_ARCHIVE_SHA256,
                        target_archive_size=mod.EXPECTED_TARGET_ARCHIVE_SIZE,
                    )
                ),
                filesystem_uuid=mod.EXPECTED_USB_UUID,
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
            "target", mod.EXPECTED_TARGET_REF, mod.EXPECTED_TARGET_ARCHIVE_SHA256,
            mod.EXPECTED_TARGET_ARCHIVE_SIZE, "a" * 64, "linux/arm64", True, True,
        ),
        predecessor=ImageRecoveryRecord(
            "predecessor", mod.EXPECTED_PREDECESSOR_REF, "b" * 64,
            2448522752, "c" * 64, "linux/arm64", True, True,
        ),
    )
    store.write(tx)

    ipc_res = subprocess.run(
        (sys.executable, "-I", "-c", mod.REMOTE_IPC_STATUS_SCRIPT, str(REPO / "tools"), str(store.root)),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    assert json.loads(ipc_res.stdout.decode("utf-8"))["phase"] == "READY_TO_INSTALL"

    val_res = subprocess.run(
        (sys.executable, "-I", "-c", mod.REMOTE_VALIDATE_TX_SCRIPT, str(REPO / "tools"), str(store.path)),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    assert json.loads(val_res.stdout.decode("utf-8"))["tx"]["phase"] == "U4_READY_TO_INSTALL"

    bind_res = subprocess.run(
        (sys.executable, "-I", "-c", mod.REMOTE_INSTALL_BINDING_SCRIPT, str(REPO / "tools"), str(store.path)),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    assert len(bind_res.stdout.decode("utf-8").strip()) == 64


def test_part1_d1_manifest_and_approval_gate(monkeypatch) -> None:
    mod = _load_module()
    raw, digest = mod.build_approved_manifest_bytes(REPO)
    assert len(digest) == 64
    assert b'"target_archive_size_bytes":835309535' in raw

    monkeypatch.delenv(mod.APPROVAL_ENV, raising=False)
    monkeypatch.setenv(mod.SSH_TARGET_ENV, "root@example.invalid")
    with pytest.raises(mod.GateError, match="explicit_approval_required"):
        mod.run_local_driver(REPO)
