from __future__ import annotations

import ast
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
PKG_DIR = REPO / "tools/execution_packages/n3w/t1_ota_r8v13_13"
CLEANUP_SCRIPT = PKG_DIR / "N3W_T1_R8V13_13_PRE_USB_ALLOWLIST_CLEANUP_20261127.py"
PART1_SCRIPT = PKG_DIR / "N3W_T1_R8V13_13_PART1_TX_E1_E2_SIGKILL_RECOVERY_20261127.py"
PART2_SCRIPT = PKG_DIR / "N3W_T1_R8V13_13_PART2_TX_E3_E4_REBOOT_PERSISTENCE_20261127.py"
PART2_SWAPPED_SCRIPT = PKG_DIR / "N3W_T1_R8V13_13_PART2_BOUNDARY5_AND_BOUNDARY34_REBOOT_20261127.py"
KF159_SCRIPT = PKG_DIR / "N3W_T1_R8V13_13_KF159_PYZ_REPLACEMENT_AND_TX_E4_CLOSURE_20261127.py"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_all_r8v13_13_scripts_python39_mac_compatible() -> None:
    """Verify no Python 3.10+ runtime constructs (e.g. dataclass(slots=True), match) exist."""
    for script in (CLEANUP_SCRIPT, PART1_SCRIPT, PART2_SCRIPT, PART2_SWAPPED_SCRIPT, KF159_SCRIPT):
        src = script.read_text(encoding="utf-8")
        assert "from __future__ import annotations" in src
        assert "slots=True" not in src
        tree = ast.parse(src, filename=str(script))
        for node in ast.walk(tree):
            assert not isinstance(node, getattr(ast, "Match", ()))


def test_cleanup_allowlist_safety_and_gate(tmp_path: Path, monkeypatch) -> None:
    mod = _load_module("r8v13_13_cleanup", CLEANUP_SCRIPT)
    compile(mod.REMOTE_FIND_MOUNT_SCRIPT, "REMOTE_FIND_MOUNT_SCRIPT", "exec")

    ota_root = tmp_path / "N3W-OTA"
    ota_root.mkdir()
    d1 = ota_root / mod.ALLOWLIST_DELETE_DIRS[0]
    d2 = ota_root / mod.ALLOWLIST_DELETE_DIRS[1]
    keep = ota_root / mod.KEEP_TX_B2_ID
    other = ota_root / "f6eb053e9eb21b034e98f7651e179194b0b3eed61ce561df978c4743c796467a"
    for p in (d1, d2, keep, other):
        p.mkdir()

    targets = mod.validate_allowlist_plan(ota_root)
    assert [p.name for p in targets] == list(mod.ALLOWLIST_DELETE_DIRS)
    assert keep not in targets
    assert other not in targets

    monkeypatch.delenv(mod.APPROVAL_ENV, raising=False)
    monkeypatch.setenv(mod.SSH_TARGET_ENV, "root@example.invalid")
    with pytest.raises(mod.GateError, match="explicit_approval_required"):
        mod.run_local_driver()


def _write_sample_u4_tx(tmp_path: Path, mod, release_identity: str):
    sys.path.insert(0, str(REPO / "tools"))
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

    store = HaUsbStateStore(tmp_path / "state")
    tx = record_target_ready(
        start_target_preparation(
            record_existing_media_bound(
                request_prepare(
                    new_transaction(
                        current_image_ref=mod.EXPECTED_PREDECESSOR_REF,
                        current_image_identity={"platform": "linux/arm64"},
                        target_manifest_identity={"release_identity": release_identity},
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
    return store


def test_part1_embedded_scripts_symbols_regexes_and_gates(tmp_path: Path, monkeypatch) -> None:
    mod = _load_module("r8v13_13_part1", PART1_SCRIPT)
    for name in (
        "REMOTE_IPC_STATUS_SCRIPT",
        "REMOTE_RUNTIME_PROBE_SCRIPT",
        "REMOTE_IMAGE_STATUS_SCRIPT",
        "REMOTE_VALIDATE_TX_SCRIPT",
        "REMOTE_INSTALL_BINDING_SCRIPT",
    ):
        compile(getattr(mod, name), name, "exec")

    sys.path.insert(0, str(REPO / "tools"))
    from n3w_t1_core_updater_ha_ipc import _RELEASE_RE
    from n3w_t1_core_updater_v2_common import AUTHORIZATION_ID

    assert _RELEASE_RE.fullmatch(mod.RELEASE_IDENTITY_E1) is not None
    assert _RELEASE_RE.fullmatch(mod.RELEASE_IDENTITY_E2) is not None
    assert AUTHORIZATION_ID.fullmatch(mod._build_install_authorization_id("tx-e1")) is not None
    assert AUTHORIZATION_ID.fullmatch(mod._build_install_authorization_id("tx-e2")) is not None

    store = _write_sample_u4_tx(tmp_path, mod, mod.RELEASE_IDENTITY_E1)
    ipc_res = subprocess.run(
        (sys.executable, "-I", "-c", mod.REMOTE_IPC_STATUS_SCRIPT, str(REPO / "tools"), str(store.root)),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True,
    )
    assert json.loads(ipc_res.stdout.decode("utf-8"))["phase"] == "READY_TO_INSTALL"

    val_res = subprocess.run(
        (sys.executable, "-I", "-c", mod.REMOTE_VALIDATE_TX_SCRIPT, str(REPO / "tools"), str(store.path)),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True,
    )
    assert json.loads(val_res.stdout.decode("utf-8"))["tx"]["phase"] == "U4_READY_TO_INSTALL"

    bind_res = subprocess.run(
        (sys.executable, "-I", "-c", mod.REMOTE_INSTALL_BINDING_SCRIPT, str(REPO / "tools"), str(store.path)),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True,
    )
    assert len(bind_res.stdout.decode("utf-8").strip()) == 64

    raw1, d1 = mod.build_approved_manifest_bytes(REPO, mod.RELEASE_IDENTITY_E1)
    raw2, d2 = mod.build_approved_manifest_bytes(REPO, mod.RELEASE_IDENTITY_E2)
    assert len(d1) == 64 and len(d2) == 64 and d1 != d2
    assert b'"target_archive_size_bytes":835309535' in raw1

    monkeypatch.delenv(mod.APPROVAL_ENV, raising=False)
    monkeypatch.setenv(mod.SSH_TARGET_ENV, "root@example.invalid")
    with pytest.raises(mod.GateError, match="explicit_approval_required"):
        mod.run_local_driver(REPO)


def test_part2_embedded_scripts_symbols_handoff_and_gates(tmp_path: Path, monkeypatch) -> None:
    mod = _load_module("r8v13_13_part2", PART2_SCRIPT)
    for name in (
        "REMOTE_IPC_STATUS_SCRIPT",
        "REMOTE_RUNTIME_PROBE_SCRIPT",
        "REMOTE_VALIDATE_TX_SCRIPT",
        "REMOTE_INSTALL_BINDING_SCRIPT",
    ):
        compile(getattr(mod, name), name, "exec")

    sys.path.insert(0, str(REPO / "tools"))
    from n3w_t1_core_updater_ha_ipc import _RELEASE_RE
    from n3w_t1_core_updater_v2_common import AUTHORIZATION_ID

    assert _RELEASE_RE.fullmatch(mod.RELEASE_IDENTITY_E3) is not None
    assert _RELEASE_RE.fullmatch(mod.RELEASE_IDENTITY_E4) is not None
    assert AUTHORIZATION_ID.fullmatch(mod._build_install_authorization_id("tx-e3")) is not None
    assert AUTHORIZATION_ID.fullmatch(mod._build_install_authorization_id("tx-e4")) is not None

    store = _write_sample_u4_tx(tmp_path, mod, mod.RELEASE_IDENTITY_E3)
    ipc_res = subprocess.run(
        (sys.executable, "-I", "-c", mod.REMOTE_IPC_STATUS_SCRIPT, str(REPO / "tools"), str(store.root)),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True,
    )
    assert json.loads(ipc_res.stdout.decode("utf-8"))["phase"] == "READY_TO_INSTALL"

    val_res = subprocess.run(
        (sys.executable, "-I", "-c", mod.REMOTE_VALIDATE_TX_SCRIPT, str(REPO / "tools"), str(store.path)),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True,
    )
    assert json.loads(val_res.stdout.decode("utf-8"))["tx"]["phase"] == "U4_READY_TO_INSTALL"

    bind_res = subprocess.run(
        (sys.executable, "-I", "-c", mod.REMOTE_INSTALL_BINDING_SCRIPT, str(REPO / "tools"), str(store.path)),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True,
    )
    assert len(bind_res.stdout.decode("utf-8").strip()) == 64

    parsed = mod.extract_prefixed_json(
        'PHASE=TEST\nE3_REBOOT_HANDOFF_JSON={"tx_e3_id":"abc","pre_reboot_boot_id":"b1"}\n',
        "E3_REBOOT_HANDOFF_JSON=",
    )
    assert parsed == {"tx_e3_id": "abc", "pre_reboot_boot_id": "b1"}
    with pytest.raises(mod.GateError, match="missing_handoff_marker"):
        mod.extract_prefixed_json("no marker here", "E3_REBOOT_HANDOFF_JSON=")

    raw3, d3 = mod.build_approved_manifest_bytes(REPO, mod.RELEASE_IDENTITY_E3)
    raw4, d4 = mod.build_approved_manifest_bytes(REPO, mod.RELEASE_IDENTITY_E4)
    assert len(d3) == 64 and len(d4) == 64 and d3 != d4
    assert b'"target_archive_size_bytes":835309535' in raw3

    monkeypatch.delenv(mod.APPROVAL_ENV, raising=False)
    monkeypatch.setenv(mod.SSH_TARGET_ENV, "root@example.invalid")
    with pytest.raises(mod.GateError, match="explicit_approval_required"):
        mod.run_local_driver(REPO)


def test_sigkill_timer_pause_always_rearms_retry_timer(monkeypatch) -> None:
    part1 = _load_module("r8v13_13_part1_timer", PART1_SCRIPT)
    part2 = _load_module("r8v13_13_part2_timer", PART2_SCRIPT)

    assert len(part1.COMPLETED_TX_E1_ID) == 64
    assert len(part1.COMPLETED_TX_E1_FILE_SHA256) == 64
    assert len(part2.RESUMABLE_TX_E3_ID) == 64
    assert "ServerAliveCountMax=20" in part2.SSH_OPTIONS
    assert "TCPKeepAlive=yes" in part2.SSH_OPTIONS

    for mod in (part1, part2):
        calls: list[tuple[str, ...]] = []

        def fake_run(argv: tuple[str, ...], *, check: bool = True, timeout: int = 120):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 0, b"", b"")

        monkeypatch.setattr(mod, "run_cmd", fake_run)
        with mod._pause_retry_timer_for_sigkill():
            pass
        assert calls == [
            ("systemctl", "stop", mod.RETRY_TIMER),
            ("systemctl", "start", mod.RETRY_TIMER),
        ]

        calls.clear()
        with pytest.raises(RuntimeError, match="boom"):
            with mod._pause_retry_timer_for_sigkill():
                raise RuntimeError("boom")
        assert calls == [
            ("systemctl", "stop", mod.RETRY_TIMER),
            ("systemctl", "start", mod.RETRY_TIMER),
        ]


def test_part2_swapped_embedded_scripts_manifest_timer_and_gates(tmp_path: Path, monkeypatch) -> None:
    mod = _load_module("r8v13_13_part2_swapped", PART2_SWAPPED_SCRIPT)
    for name in (
        "REMOTE_IPC_STATUS_SCRIPT",
        "REMOTE_RUNTIME_PROBE_SCRIPT",
        "REMOTE_VALIDATE_TX_SCRIPT",
        "REMOTE_INSTALL_BINDING_SCRIPT",
    ):
        compile(getattr(mod, name), name, "exec")

    sys.path.insert(0, str(REPO / "tools"))
    from n3w_t1_core_updater_ha_ipc import _RELEASE_RE
    from n3w_t1_core_updater_v2_common import AUTHORIZATION_ID

    assert _RELEASE_RE.fullmatch(mod.RELEASE_IDENTITY_E4) is not None
    assert AUTHORIZATION_ID.fullmatch(mod._build_install_authorization_id("tx-e4")) is not None

    raw4, d4 = mod.build_approved_manifest_bytes(REPO, mod.RELEASE_IDENTITY_E4)
    assert len(d4) == 64
    assert b'"target_archive_size_bytes":2448553472' in raw4
    assert b'"version":"2026.10.0"' in raw4

    assert "ServerAliveCountMax=20" in mod.SSH_OPTIONS
    assert "TCPKeepAlive=yes" in mod.SSH_OPTIONS

    calls: list[tuple[str, ...]] = []

    def fake_run(argv: tuple[str, ...], *, check: bool = True, timeout: int = 120):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, b"", b"")

    monkeypatch.setattr(mod, "run_cmd", fake_run)
    with pytest.raises(RuntimeError, match="boom"):
        with mod._pause_retry_timer_for_sigkill():
            raise RuntimeError("boom")
    assert calls == [
        ("systemctl", "stop", mod.RETRY_TIMER),
        ("systemctl", "start", mod.RETRY_TIMER),
    ]

    monkeypatch.delenv(mod.APPROVAL_ENV, raising=False)
    monkeypatch.setenv(mod.SSH_TARGET_ENV, "root@example.invalid")
    with pytest.raises(mod.GateError, match="explicit_approval_required"):
        mod.run_local_driver(REPO)


def test_kf159_pyz_replacement_delta_and_gates(tmp_path: Path, monkeypatch) -> None:
    mod = _load_module("r8v13_13_kf159", KF159_SCRIPT)
    for name in (
        "REMOTE_IPC_STATUS_SCRIPT",
        "REMOTE_VALIDATE_TX_SCRIPT",
        "REMOTE_RUNTIME_PROBE_SCRIPT",
    ):
        compile(getattr(mod, name), name, "exec")

    cand_pyz, expected_non_pyz = mod.build_and_verify_candidate_delta(REPO, tmp_path)
    assert cand_pyz.is_file()
    assert mod.sha256_file(cand_pyz) == mod.EXPECTED_NEW_PYZ_SHA256
    assert cand_pyz.stat().st_size == mod.EXPECTED_NEW_PYZ_SIZE
    assert len(expected_non_pyz) == 10

    monkeypatch.delenv(mod.APPROVAL_ENV, raising=False)
    monkeypatch.setenv(mod.SSH_TARGET_ENV, "root@example.invalid")
    with pytest.raises(mod.GateError, match="explicit_approval_required"):
        mod.run_local_driver(REPO)



