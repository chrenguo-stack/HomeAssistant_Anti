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
    / "tools/execution_packages/n3w/t1_ota_r8v13_10/N3W_T1_R8V13_10_FORWARD_TX_C2_C3_C4_CLOSURE_20261126.py"
)


def _load_module():
    spec = importlib.util.spec_from_file_location("r8v13_10_forward_closure", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_forward_closure_embedded_scripts_execute_against_real_product_modules(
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
    from n3w_t1_core_updater_ha_usb_state import (
        HaUsbStateStore,
        new_transaction,
        record_usb_capacity_event,
    )
    from n3w_t1_core_updater_v2_common import AUTHORIZATION_ID

    assert _RELEASE_RE.fullmatch(mod.RELEASE_IDENTITY) is not None
    for label in ("tx-c3-backup-short", "tx-c4-poststop-root"):
        assert AUTHORIZATION_ID.fullmatch(mod._build_install_authorization_id(label)) is not None

    store = HaUsbStateStore(tmp_path / "state")
    tx = start_target_preparation(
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
    )
    tx_blocked = {
        **record_usb_capacity_event(
            tx,
            operation="target_archive",
            required_bytes=mod.EXPECTED_TARGET_ARCHIVE_SIZE + 4096,
            available_bytes_before=mod.TARGET_SHORT_USB_FREE_BYTES,
            capacity_pass=False,
        ),
        "failure_code": "ha_usb_target_space_insufficient",
    }
    store.write(tx_blocked)

    ipc_res = subprocess.run(
        (sys.executable, "-I", "-c", mod.REMOTE_IPC_STATUS_SCRIPT, str(REPO / "tools"), str(store.root)),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    assert json.loads(ipc_res.stdout.decode("utf-8"))["error_code"] == "ha_usb_target_space_insufficient"

    val_res = subprocess.run(
        (sys.executable, "-I", "-c", mod.REMOTE_VALIDATE_TX_SCRIPT, str(REPO / "tools"), str(store.path)),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    assert json.loads(val_res.stdout.decode("utf-8"))["tx"]["failure_code"] == "ha_usb_target_space_insufficient"

    tx_u4 = record_target_ready(
        tx,
        target=ImageRecoveryRecord(
            "target", mod.EXPECTED_TARGET_REF, mod.EXPECTED_TARGET_ARCHIVE_SHA256,
            mod.EXPECTED_TARGET_ARCHIVE_SIZE, "a" * 64, "linux/arm64", True, True,
        ),
        predecessor=ImageRecoveryRecord(
            "predecessor", mod.EXPECTED_PREDECESSOR_REF, "b" * 64,
            2448522752, "c" * 64, "linux/arm64", True, True,
        ),
    )
    store.write(tx_u4)
    bind_res = subprocess.run(
        (sys.executable, "-I", "-c", mod.REMOTE_INSTALL_BINDING_SCRIPT, str(REPO / "tools"), str(store.path)),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    assert len(bind_res.stdout.decode("utf-8").strip()) == 64


def test_forward_closure_manifest_and_approval_gate(monkeypatch) -> None:
    mod = _load_module()
    raw, digest = mod.build_approved_manifest_bytes(REPO)
    assert len(digest) == 64
    assert b'"target_archive_size_bytes":835309535' in raw

    monkeypatch.delenv(mod.APPROVAL_ENV, raising=False)
    monkeypatch.setenv(mod.SSH_TARGET_ENV, "root@example.invalid")
    with pytest.raises(mod.GateError, match="explicit_approval_required"):
        mod.run_local_driver(REPO)
