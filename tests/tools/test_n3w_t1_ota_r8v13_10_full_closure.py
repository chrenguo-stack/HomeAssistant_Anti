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
    / "tools/execution_packages/n3w/t1_ota_r8v13_10/N3W_T1_R8V13_10_FULL_CLOSURE_FROM_TX_C1_20261126.py"
)


def _load_module():
    spec = importlib.util.spec_from_file_location("r8v13_10_full", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_full_closure_embedded_scripts_compile_and_ipc_status_executes_against_real_module(
    tmp_path: Path,
) -> None:
    mod = _load_module()
    for name in (
        "REMOTE_IPC_STATUS_SCRIPT",
        "REMOTE_RUNTIME_PROBE_SCRIPT",
        "REMOTE_VALIDATE_TX_SCRIPT",
    ):
        compile(getattr(mod, name), name, "exec")

    # Actually run REMOTE_IPC_STATUS_SCRIPT against real tools/ HaUsbIpcExecutor!
    sys.path.insert(0, str(REPO / "tools"))
    from n3w_t1_core_updater_ha_usb import (
        record_existing_media_bound,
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

    store = HaUsbStateStore(tmp_path / "state")
    tx = start_target_preparation(
        record_existing_media_bound(
            request_prepare(
                new_transaction(
                    current_image_ref="local/n3w-homeassistant:2026.10.4-5881590f",
                    current_image_identity={"platform": "linux/arm64"},
                    target_manifest_identity={"release_identity": "test"},
                    target_image_ref="local/n3w-homeassistant:2026.10.0-0c73235a",
                    target_archive_sha256="e" * 64,
                    target_archive_size=100,
                )
            ),
            filesystem_uuid="b72ac2fc-79a0-4fb8-888e-f35b0114f959",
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
    tx = record_usb_capacity_event(
        tx,
        operation="target_archive",
        required_bytes=120,
        available_bytes_before=100,
        capacity_pass=False,
    )
    tx = {**tx, "failure_code": "ha_usb_target_space_insufficient"}
    store.write(tx)

    res = subprocess.run(
        (
            sys.executable,
            "-I",
            "-c",
            mod.REMOTE_IPC_STATUS_SCRIPT,
            str(REPO / "tools"),
            str(store.root),
        ),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    status = json.loads(res.stdout.decode("utf-8"))
    assert status["error_code"] == "ha_usb_target_space_insufficient"


def test_full_closure_manifest_and_approval_gate(monkeypatch) -> None:
    mod = _load_module()
    sys.path.insert(0, str(REPO / "tools"))
    from n3w_t1_core_updater_v2_common import AUTHORIZATION_ID

    for label in ("tx-c1-prestop", "tx-c1-backup-short", "tx-c3-poststop-root"):
        auth_id = mod._build_install_authorization_id(label)
        assert AUTHORIZATION_ID.fullmatch(auth_id) is not None

    raw, digest = mod.build_approved_manifest_bytes(REPO)
    assert len(digest) == 64
    assert b'"target_archive_size_bytes":2448553472' in raw

    monkeypatch.delenv(mod.APPROVAL_ENV, raising=False)
    monkeypatch.setenv(mod.SSH_TARGET_ENV, "root@example.invalid")
    with pytest.raises(mod.GateError, match="explicit_approval_required"):
        mod.run_local_driver(REPO)
