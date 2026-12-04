from __future__ import annotations

import ast
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT_PATH = (
    REPO
    / "tools/execution_packages/n3w/t1_ota_r8v13_09"
    / "N3W_T1_R8V13_09_TX_B_ATTEMPT02_INSTALL_TO_TERMINAL_20261126.py"
)


def _load_module():
    spec = importlib.util.spec_from_file_location("r8v13_09_tx_b_a2_install", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_tx_b_attempt02_install_script_is_python39_compatible() -> None:
    source = SCRIPT_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            for kw in node.keywords:
                assert kw.arg != "slots"


def test_tx_b_attempt02_install_requires_explicit_approval(monkeypatch) -> None:
    mod = _load_module()
    monkeypatch.delenv(mod.APPROVAL_ENV, raising=False)
    monkeypatch.setenv(mod.SSH_TARGET_ENV, "root@192.0.2.1")
    with pytest.raises(mod.GateError, match="explicit_approval_required"):
        mod.run_local_driver(REPO)


def test_tx_b_attempt02_install_delegates_to_product_systemd_owner_and_reports_kf157(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    mod = _load_module()
    live_pyz = tmp_path / "ha-recovery.pyz"
    tx_file = tmp_path / "homeassistant-usb-upgrade.json"
    pin_file = tmp_path / "ha-release-pin.json"
    manifest_file = tmp_path / "approved-homeassistant.json"
    host_pub = tmp_path / "ssh_host_ed25519_key.pub"

    live_pyz.write_bytes(b"pyz")
    tx_u4 = json.dumps(
        {
            "transaction_id_sha256": mod.EXPECTED_TX_B2_ID,
            "status": "ACTIVE",
            "phase": "U4_READY_TO_INSTALL",
        }
    ).encode("utf-8")
    tx_file.write_bytes(tx_u4)
    pin_file.write_text("{}", encoding="utf-8")
    manifest_file.write_text("{}", encoding="utf-8")
    host_pub.write_text("ssh-ed25519 AAAA\n", encoding="utf-8")

    monkeypatch.setattr(mod, "EXPECTED_LIVE_PYZ_SHA256", mod.sha256_file(live_pyz))
    monkeypatch.setattr(mod, "EXPECTED_TX_B2_U4_FILE_SHA256", mod.sha256_file(tx_file))
    monkeypatch.setattr(
        mod, "_verify_host_fingerprint", lambda _p: mod.EXPECTED_HOST_ED25519_FINGERPRINT
    )

    calls: list[tuple[str, ...]] = []

    def fake_run_cmd(argv, *, check=True, input_bytes=None, timeout=180):
        argv_t = tuple(argv)
        calls.append(argv_t)
        if "-c" in argv_t and mod.REMOTE_PREMUTATION_SCRIPT in argv_t:
            return SimpleNamespace(
                returncode=0,
                stdout=json.dumps(
                    {
                        "launch_sha256": mod.EXPECTED_PREMUTATION_LAUNCH_SHA256,
                        "pin_expires_at_unix": 9999999999,
                        "self_test_sha256": "1" * 64,
                    }
                ).encode(),
                stderr=b"",
            )
        if "--maintenance-submit-approved-release" in argv_t:
            tx_file.write_text(
                json.dumps(
                    {
                        "transaction_id_sha256": mod.EXPECTED_TX_B2_ID,
                        "status": "ACTIVE",
                        "phase": "U5_INSTALL_REQUESTED_REVALIDATING",
                    }
                ),
                encoding="utf-8",
            )
            return SimpleNamespace(returncode=0, stdout=b"{}", stderr=b"")
        if "--issue-install-authority" in argv_t:
            return SimpleNamespace(returncode=0, stdout=b"{}", stderr=b"")
        if argv_t == ("systemctl", "start", "--no-block", mod.PRODUCT_RECOVERY_SERVICE):
            tx_file.write_text(
                json.dumps(
                    {
                        "transaction_id_sha256": mod.EXPECTED_TX_B2_ID,
                        "status": "COMMITTED",
                        "phase": "U13A_COMMITTED",
                        "recovery_required": False,
                        "target_loaded_image_id": "sha256:" + "a" * 64,
                        "target_activation": "WRITES_POSSIBLE",
                        "target_acceptance": {"attempts": 1},
                    }
                ),
                encoding="utf-8",
            )
            return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")
        if "--check-application-start" in argv_t:
            return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")
        if "-c" in argv_t and mod.REMOTE_POST_TERMINAL_SCRIPT in argv_t:
            return SimpleNamespace(
                returncode=0,
                stdout=json.dumps(
                    {
                        "tx_b2_id": mod.EXPECTED_TX_B2_ID,
                        "tx_b2_file_sha256": "b" * 64,
                        "status": "COMMITTED",
                        "phase": "U13A_COMMITTED",
                        "failure_code": None,
                        "recovery_required": False,
                        "authorization_claimed": True,
                        "authorization_consumed": True,
                        "authorization_id_sha256": "c" * 64,
                        "acceptance_attempts": 1,
                        "acceptance_verdicts": {"monitoring_path": "PASS", "protected_data": "PASS"},
                        "acceptance_receipt_present": True,
                        "acceptance_retry_after_unix": None,
                        "usb_capacity_event_operations": [
                            "target_archive",
                            "predecessor_archive",
                            "protected_data_backup",
                        ],
                        "usb_capacity_events": [],
                        "tx_a_usb_preserved": True,
                        "tx_b1_usb_preserved": True,
                        "tx_b2_usb_preserved": True,
                        "usb_available_bytes_after": 11000000000,
                        "root_available_bytes_after": 4600000000,
                        "post_commit_launch_sha256": "d" * 64,
                        "ha_running_ref": mod.EXPECTED_TARGET_REF,
                        "ha_running_id": "sha256:" + "a" * 64,
                        "ha_portable_identity_verdict": "VERIFIED",
                        "ota_installed_version": mod.EXPECTED_TARGET_VERSION,
                        "old_2026_10_0_image_present": False,
                        "protected_data_baseline_compare": "PASS",
                        "protected_data_fresh_sample_sha256": "e" * 64,
                        "monitoring_self_test": "PASS",
                        "monitoring_self_test_sha256": "f" * 64,
                        "listeners": [],
                    }
                ).encode(),
                stderr=b"",
            )
        raise AssertionError(f"unexpected argv: {argv_t}")

    monkeypatch.setattr(mod, "run_cmd", fake_run_cmd)
    paths = mod.RemotePaths(
        live_pyz=live_pyz,
        state_root=tmp_path,
        tx_file=tx_file,
        release_pin=pin_file,
        approved_manifest=manifest_file,
        host_ed25519_pub=host_pub,
    )
    rc = mod.run_remote_install(paths=paths, require_root=False, poll_interval=0.01)
    assert rc == 0
    assert ("systemctl", "start", "--no-block", mod.PRODUCT_RECOVERY_SERVICE) in calls
    assert not any("--resume-pending" in argv for argv in calls)
    out = capsys.readouterr().out
    assert 'USB_CAPACITY_EVENT_OPERATIONS=["target_archive", "predecessor_archive", "protected_data_backup"]' in out
    assert "RESULT=R8V13_09_TX_B_ATTEMPT02_U13A_COMMITTED_PASS" in out
