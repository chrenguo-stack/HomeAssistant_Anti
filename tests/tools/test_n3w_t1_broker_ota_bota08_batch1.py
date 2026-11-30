from __future__ import annotations

import hashlib
import importlib.util
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = (
    REPO_ROOT
    / "tools/execution_packages/n3w/t1_broker_ota_bota08"
    / "N3W_T1_BROKER_OTA_BOTA08_BATCH1_DEPLOY_AND_COMMIT_20261127.py"
)


def _load_module():
    spec = importlib.util.spec_from_file_location(
        "n3w_t1_broker_ota_bota08_batch1", SCRIPT_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_build_local_staged_bundle_matches_exact_git_and_deterministic_pyz(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    mod = _load_module()
    fake_tar = tmp_path / "broker-2.1.4-arm64.tar"
    fake_tar.write_bytes(b"synthetic-tar-bytes")
    fake_sha = hashlib.sha256(b"synthetic-tar-bytes").hexdigest()
    monkeypatch.setattr(mod, "EXPECTED_TARGET_TAR_SIZE", len(b"synthetic-tar-bytes"))
    monkeypatch.setattr(mod, "EXPECTED_TARGET_TAR_SHA256", fake_sha)

    bundle = mod.build_local_staged_bundle(REPO_ROOT, fake_tar)
    assert set(bundle) == {
        "ha-recovery.pyz",
        "ota-broker-activation.conf",
        "ota-broker-cert-lifecycle.conf",
        "broker-2.1.4.json",
        "broker-2.1.4-arm64.tar",
    }
    assert len(bundle["ha-recovery.pyz"]) == mod.EXPECTED_CANDIDATE_PYZ_SIZE
    assert mod.sha256_bytes(bundle["ha-recovery.pyz"]) == mod.EXPECTED_CANDIDATE_PYZ_SHA256
    assert mod.sha256_bytes(bundle["ota-broker-activation.conf"]) == mod.EXPECTED_DROPIN_ACTIVATION_SHA256
    assert mod.sha256_bytes(bundle["ota-broker-cert-lifecycle.conf"]) == mod.EXPECTED_DROPIN_CERT_SHA256
    assert mod.sha256_bytes(bundle["broker-2.1.4.json"]) == mod.EXPECTED_TARGET_MANIFEST_SHA256


def test_require_authorized_repo_rejects_canonical_repo(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    mod = _load_module()
    monkeypatch.setattr(
        mod,
        "run_cmd",
        lambda argv, **kw: subprocess.CompletedProcess(
            argv, 0, stdout=b"https://github.com/chrenguo-stack/HomeAssistant.git\n", stderr=b""
        ),
    )
    with pytest.raises(mod.GateError, match="unauthorized_repository_origin"):
        mod.require_authorized_repo(tmp_path)


def test_deploy_control_plane_rolls_back_atomically_on_guard_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    mod = _load_module()
    staging = tmp_path / "staging"
    staging.mkdir()
    new_pyz = b"candidate-pyz"
    old_pyz = b"r8v13-old-pyz"
    act_dropin = b"[Service]\nExecCondition=act\n"
    cert_dropin = b"[Service]\nExecCondition=cert\n"

    (staging / "ha-recovery.pyz").write_bytes(new_pyz)
    (staging / "ota-broker-activation.conf").write_bytes(act_dropin)
    (staging / "ota-broker-cert-lifecycle.conf").write_bytes(cert_dropin)

    live_pyz = tmp_path / "opt/ha-recovery.pyz"
    live_pyz.parent.mkdir(parents=True)
    live_pyz.write_bytes(old_pyz)

    dropin_act = tmp_path / "systemd/broker.d/ota-broker-recovery.conf"
    dropin_cert = tmp_path / "systemd/cert.d/ota-broker-recovery.conf"

    monkeypatch.setattr(mod, "EXPECTED_CANDIDATE_PYZ_SHA256", mod.sha256_bytes(new_pyz))
    monkeypatch.setattr(mod, "EXPECTED_R8V13_14_LIVE_PYZ_SHA256", mod.sha256_bytes(old_pyz))
    monkeypatch.setattr(mod, "EXPECTED_DROPIN_ACTIVATION_SHA256", mod.sha256_bytes(act_dropin))
    monkeypatch.setattr(mod, "EXPECTED_DROPIN_CERT_SHA256", mod.sha256_bytes(cert_dropin))

    paths = mod.RemotePaths(
        staging_dir=staging,
        live_pyz=live_pyz,
        dropin_activation=dropin_act,
        dropin_cert=dropin_cert,
        state_root=tmp_path / "state",
        host_ed25519_pub=tmp_path / "pub",
    )

    fail_guard = {"flag": "--check-broker-cert-lifecycle"}

    def fake_run(argv: Any, **kw: Any) -> subprocess.CompletedProcess[bytes]:
        cmd = list(argv)
        if cmd[0] == "systemctl":
            return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")
        if cmd[0] == "/usr/bin/python3":
            rc = 1 if fail_guard["flag"] in cmd else 0
            return subprocess.CompletedProcess(cmd, rc, stdout=b"", stderr=b"")
        raise AssertionError(f"unexpected cmd: {cmd}")

    monkeypatch.setattr(mod, "run_cmd", fake_run)

    # 1. Fail on guard -> automatic rollback restores original pyz and removes drop-ins
    with pytest.raises(mod.GateError, match="deploy_rolled_back"):
        mod.deploy_control_plane_on_t1(paths)
    assert live_pyz.read_bytes() == old_pyz
    assert not dropin_act.exists()
    assert not dropin_cert.exists()

    # 2. All guards pass -> pyz and drop-ins atomically installed
    fail_guard["flag"] = ""
    evidence = mod.deploy_control_plane_on_t1(paths)
    assert evidence["guards_verified"] is True
    assert live_pyz.read_bytes() == new_pyz
    assert dropin_act.read_bytes() == act_dropin
    assert dropin_cert.read_bytes() == cert_dropin


def test_confirmation_and_auth_id_fail_closed(tmp_path: Path) -> None:
    mod = _load_module()
    with pytest.raises(mod.GateError, match="confirmation_invalid"):
        mod.run_remote_batch1(
            authorization_id=mod.DEFAULT_AUTH_ID,
            confirmation="WRONG",
            require_root=False,
        )
    with pytest.raises(mod.GateError, match="authorization_id_invalid"):
        mod.run_remote_batch1(
            authorization_id="BAD_ID",
            confirmation=mod.REQUIRED_CONFIRMATION,
            require_root=False,
        )
