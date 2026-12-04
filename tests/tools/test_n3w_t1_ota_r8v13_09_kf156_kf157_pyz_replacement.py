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
    / "N3W_T1_R8V13_09_KF156_KF157_PYZ_REPLACEMENT_20261126.py"
)


def _load_module():
    spec = importlib.util.spec_from_file_location("r8v13_09_kf156_pyz", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_kf156_pyz_replacement_script_is_python39_compatible() -> None:
    source = SCRIPT_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            for kw in node.keywords:
                assert kw.arg != "slots"


def test_kf156_candidate_delta_matches_exact_committed_hashes(tmp_path: Path) -> None:
    mod = _load_module()
    cand_pyz, expected_non_pyz = mod.build_and_verify_candidate_delta(REPO, tmp_path)
    assert cand_pyz.is_file()
    assert mod.sha256_file(cand_pyz) == mod.EXPECTED_NEW_PYZ_SHA256
    assert cand_pyz.stat().st_size == mod.EXPECTED_NEW_PYZ_SIZE
    assert len(expected_non_pyz) == 10


def test_kf156_replace_requires_explicit_approval(monkeypatch, tmp_path: Path) -> None:
    mod = _load_module()
    monkeypatch.delenv(mod.APPROVAL_ENV, raising=False)
    monkeypatch.setenv(mod.SSH_TARGET_ENV, "root@192.0.2.1")
    with pytest.raises(mod.GateError, match="explicit_approval_required"):
        mod.run_local_driver("replace", REPO)


def test_kf156_remote_replace_rolls_back_pyz_when_post_check_fails(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    mod = _load_module()
    root = tmp_path / "root"
    live_pyz = root / "opt/n3w-t1-core-updater/ha-recovery.pyz"
    tx_file = root / "var/lib/n3w-t1-core-updater/homeassistant-usb-upgrade.json"
    host_pub = root / "etc/ssh/ssh_host_ed25519_key.pub"
    stage_dir = tmp_path / "stage"
    for parent in (live_pyz.parent, tx_file.parent, host_pub.parent, stage_dir):
        parent.mkdir(parents=True, exist_ok=True)
    stage_dir.chmod(0o700)

    old_bytes = b"old-pyz-bytes"
    new_bytes = b"new-pyz-bytes-kf156"
    tx_payload = (
        json.dumps(
            {
                "transaction_id_sha256": mod.EXPECTED_TX_B_ID,
                "status": "ROLLED_BACK",
                "phase": "U13B_ROLLED_BACK",
                "failure_code": None,
                "recovery_required": False,
                "authorization_claimed": True,
                "authorization_consumed": True,
                "usb_filesystem_uuid": mod.EXPECTED_USB_UUID,
            },
            sort_keys=True,
        )
        + "\n"
    ).encode("utf-8")

    live_pyz.write_bytes(old_bytes)
    tx_file.write_bytes(tx_payload)
    host_pub.write_text("ssh-ed25519 AAAATEST\n", encoding="utf-8")
    cand_file = stage_dir / "new-ha-recovery.pyz"
    cand_file.write_bytes(new_bytes)

    expected_non_pyz: dict[str, str] = {}
    for idx in range(10):
        rel = f"opt/non-pyz-{idx}"
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        content = f"payload-{idx}".encode("utf-8")
        p.write_bytes(content)
        expected_non_pyz[rel] = mod.sha256_bytes(content)

    monkeypatch.setattr(mod, "EXPECTED_OLD_PYZ_SHA256", mod.sha256_bytes(old_bytes))
    monkeypatch.setattr(mod, "EXPECTED_NEW_PYZ_SHA256", mod.sha256_bytes(new_bytes))
    monkeypatch.setattr(mod, "EXPECTED_NEW_PYZ_SIZE", len(new_bytes))
    monkeypatch.setattr(mod, "EXPECTED_TX_B_FILE_SHA256", mod.sha256_bytes(tx_payload))
    monkeypatch.setattr(mod, "_verify_host_fingerprint", lambda _p: mod.EXPECTED_HOST_ED25519_FINGERPRINT)
    monkeypatch.setattr(mod, "_verify_tx_with_pyz", lambda _pyz, _tx: None)
    monkeypatch.setattr(mod, "_verify_containers_and_usb", lambda: {"usb_mount_target": "/mnt/u", "usb_fstype": "ext4"})

    unit_state = {
        "n3wfc4-services-activation.service": "active",
        "n3wfc4-broker-activation.service": "active",
        "n3w-t1-ha-recovery-retry.timer": "active",
        "n3w-t1-ha-recovery-retry.service": "inactive",
        "n3w-t1-ha-ota-ipc.socket": "active",
        "n3w-t1-ha-ota-ipc.service": "active",
    }

    def fake_run_cmd(argv, *, check=True, input_bytes=None, timeout=180):
        if argv[:2] == ("systemctl", "is-active"):
            return SimpleNamespace(returncode=0, stdout=(unit_state[argv[2]] + "\n").encode(), stderr=b"")
        if argv[:2] == ("systemctl", "stop"):
            unit_state[argv[2]] = "inactive"
            return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")
        if argv[:2] == ("systemctl", "start"):
            unit_state[argv[2]] = "active"
            return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")
        if "--check-application-start" in argv:
            return SimpleNamespace(returncode=1, stdout=b"", stderr=b"")
        return SimpleNamespace(returncode=0, stdout=b"ok", stderr=b"")

    monkeypatch.setattr(mod, "run_cmd", fake_run_cmd)
    paths = mod.RemotePaths(
        root=root,
        live_pyz=live_pyz,
        tx_file=tx_file,
        host_ed25519_pub=host_pub,
        stage_dir=stage_dir,
    )
    with pytest.raises(mod.GateError, match="new_pyz_boot_guard_failed:1"):
        mod.run_remote_replace(expected_non_pyz, paths=paths, require_root=False)

    assert live_pyz.read_bytes() == old_bytes
    assert unit_state["n3w-t1-ha-recovery-retry.timer"] == "active"
    assert unit_state["n3w-t1-ha-ota-ipc.socket"] == "active"
    out = capsys.readouterr().out
    assert "PYZ_ROLLBACK=PASS" in out
    assert "RESULT=R8V13_09_KF156_KF157_PYZ_REPLACEMENT_STOP" in out
