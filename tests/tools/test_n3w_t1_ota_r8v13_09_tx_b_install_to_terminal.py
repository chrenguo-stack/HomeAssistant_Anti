from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = (
    ROOT
    / "tools"
    / "execution_packages"
    / "n3w"
    / "t1_ota_r8v13_09"
    / "N3W_T1_R8V13_09_TX_B_INSTALL_TO_TERMINAL_20261126.py"
)


def _load_module():
    spec = importlib.util.spec_from_file_location("r8v13_09_tx_b_install", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_install_executor_bindings_safety_and_py39() -> None:
    text = SCRIPT.read_text(encoding="utf-8")
    mod = _load_module()

    compile(mod.REMOTE_PREMUTATION_SCRIPT, "<remote-premutation>", "exec")
    compile(mod.REMOTE_POST_TERMINAL_SCRIPT, "<remote-post-terminal>", "exec")
    assert "slots=True" not in text

    for literal in (
        'ALLOWED_REPO_SLUG = "chrenguo-stack/HomeAssistant_Anti"',
        'APPROVAL_ENV = "N3W_T1_R8V13_09_TX_B_INSTALL_APPROVED"',
        "N3W_T1_CORE_UPDATER_R8V13_09_TX_B_INSTALL_20261126_01",
        "c6f8f9a04f04215a894cb47f0c07f87e125c35e841394de006e3bbee56cc10fb",
        "e9d24977dedff60bc99c8e5e6ee11abdc94f998da89cb99f1b77f9e239b1ec7d",
        "67d98da3413fffcc2bce8fc8de21aff372cf71361ea3548cc9bf5956fc0a6b55",
        "65fe59bdb6f5cf30aa889d6f6d6564419ff33a5ad912e554596cf8be6a47a3fb",
        "507b23c92fcd853fa06340c713e247da28bcce5c572e466bae8ba3bcff029bd0",
        "6df314ff886a9960c1ee9c52928391d4d36cc288242425bccb16ad1c00c8209d",
        "ControlMaster=no",
        "BatchMode=yes",
    ):
        assert literal in text

    for forbidden in (
        "docker load",
        "docker image rm",
        "docker compose up",
        "docker compose down",
        "systemctl reboot",
        '"scp"',
        '"chrenguo-stack/HomeAssistant"',
    ):
        assert forbidden not in text


def test_local_driver_requires_explicit_approval_and_authorized_repo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mod = _load_module()
    monkeypatch.delenv(mod.APPROVAL_ENV, raising=False)
    monkeypatch.setenv(mod.SSH_TARGET_ENV, "root@example.invalid")
    with pytest.raises(mod.GateError, match="explicit_approval_required"):
        mod.run_local_driver(ROOT)

    monkeypatch.setattr(
        mod,
        "run_cmd",
        lambda *_a, **_kw: SimpleNamespace(
            stdout=b"https://github.com/chrenguo-stack/HomeAssistant.git\n"
        ),
    )
    with pytest.raises(mod.GateError, match="unauthorized_repository_origin"):
        mod.require_authorized_repo(ROOT)


def test_remote_install_observes_u11_natural_timer_reentry_to_u13a_committed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mod = _load_module()
    pyz = tmp_path / "ha-recovery.pyz"
    pyz.write_bytes(b"PYZ")
    tx_file = tmp_path / "homeassistant-usb-upgrade.json"
    u4_raw = json.dumps(
        {
            "transaction_id_sha256": mod.EXPECTED_TX_B_ID,
            "status": "ACTIVE",
            "phase": "U4_READY_TO_INSTALL",
        }
    ).encode()
    tx_file.write_bytes(u4_raw)
    pin = tmp_path / "ha-release-pin.json"
    pin.write_text("{}", encoding="utf-8")
    manifest = tmp_path / "approved-homeassistant.json"
    manifest.write_text("{}", encoding="utf-8")
    pub = tmp_path / "host.pub"
    pub.write_text("ssh-ed25519 AAAA\n", encoding="utf-8")

    monkeypatch.setattr(mod, "EXPECTED_LIVE_PYZ_SHA256", hashlib.sha256(b"PYZ").hexdigest())
    monkeypatch.setattr(mod, "EXPECTED_TX_B_U4_FILE_SHA256", hashlib.sha256(u4_raw).hexdigest())

    poll_count = 0

    def fake_sleep(_sec: float) -> None:
        nonlocal poll_count
        poll_count += 1
        if poll_count >= 1:
            tx_file.write_text(
                json.dumps(
                    {
                        "transaction_id_sha256": mod.EXPECTED_TX_B_ID,
                        "status": "COMMITTED",
                        "phase": "U13A_COMMITTED",
                        "recovery_required": False,
                        "target_acceptance": {"attempts": 2},
                    }
                ),
                encoding="utf-8",
            )

    monkeypatch.setattr(mod.time, "sleep", fake_sleep)

    c_calls = 0

    def fake_run(argv, *, check=True, input_bytes=None, timeout=180):
        nonlocal c_calls
        cmd = tuple(argv)
        if cmd[:2] == ("ssh-keygen", "-lf"):
            return SimpleNamespace(
                returncode=0,
                stdout=f"256 {mod.EXPECTED_HOST_ED25519_FINGERPRINT} root@t1 (ED25519)\n".encode(),
                stderr=b"",
            )
        if cmd[:3] == ("/usr/bin/python3", "-I", "-c"):
            c_calls += 1
            if c_calls == 1:
                out = {
                    "launch_sha256": mod.EXPECTED_PREMUTATION_LAUNCH_SHA256,
                    "pin_expires_at_unix": 2_000_000_000,
                    "self_test_sha256": "1" * 64,
                }
                return SimpleNamespace(returncode=0, stdout=json.dumps(out).encode(), stderr=b"")
            post_out = {
                "tx_b_id": mod.EXPECTED_TX_B_ID,
                "tx_b_file_sha256": "2" * 64,
                "status": "COMMITTED",
                "phase": "U13A_COMMITTED",
                "failure_code": None,
                "recovery_required": False,
                "authorization_claimed": True,
                "authorization_consumed": True,
                "authorization_id_sha256": "3" * 64,
                "target_loaded_image_id": "sha256:" + "4" * 64,
                "acceptance_attempts": 2,
                "acceptance_verdicts": {"monitoring_path": "PASS", "protected_data": "PASS"},
                "acceptance_receipt_present": True,
                "acceptance_retry_after_unix": None,
                "usb_capacity_events": [
                    {"operation": "target_archive", "capacity_pass": True},
                    {"operation": "predecessor_archive", "capacity_pass": True},
                    {"operation": "protected_data_backup", "capacity_pass": True},
                ],
                "tx_a_usb_preserved": True,
                "tx_b_usb_preserved": True,
                "usb_available_bytes_after": 14900000000,
                "root_available_bytes_after": 4650000000,
                "post_commit_launch_sha256": "5" * 64,
                "ha_running_ref": mod.EXPECTED_TARGET_REF,
                "ha_running_id": "sha256:" + "4" * 64,
                "ha_portable_identity_verdict": "VERIFIED",
                "ota_installed_version": "2026.10.4",
                "old_2026_10_0_image_present": False,
                "protected_data_baseline_compare": "PASS",
                "protected_data_fresh_sample_sha256": "6" * 64,
                "monitoring_self_test": "PASS",
                "monitoring_self_test_sha256": "7" * 64,
                "listeners": {"tcp_8883": 1, "tcp_47110": 1, "udp_47111": 1, "tcp_47112": 0},
            }
            return SimpleNamespace(returncode=0, stdout=json.dumps(post_out).encode(), stderr=b"")
        if len(cmd) >= 4 and cmd[3] == "--maintenance-submit-approved-release":
            assert cmd[4] == "INSTALL"
            tx_file.write_text(
                json.dumps(
                    {
                        "transaction_id_sha256": mod.EXPECTED_TX_B_ID,
                        "status": "ACTIVE",
                        "phase": "U5_INSTALL_REQUESTED_REVALIDATING",
                    }
                ),
                encoding="utf-8",
            )
            return SimpleNamespace(returncode=0, stdout=b'{"accepted":true}\n', stderr=b"")
        if len(cmd) >= 4 and cmd[3] == "--issue-install-authority":
            req_doc = json.loads(Path(cmd[4]).read_text(encoding="utf-8"))
            assert req_doc["binding_sha256"] == mod.EXPECTED_TX_B_INSTALL_BINDING_SHA256
            assert req_doc["authorization_id"] == mod.AUTHORIZATION_ID
            return SimpleNamespace(returncode=0, stdout=b'{"status":"ISSUED"}\n', stderr=b"")
        if len(cmd) >= 4 and cmd[3] == "--resume-pending":
            # Simulate Attempt 1 entering U11 pending-acceptance wait (KF-155 natural timer reentry)
            tx_file.write_text(
                json.dumps(
                    {
                        "transaction_id_sha256": mod.EXPECTED_TX_B_ID,
                        "status": "ACTIVE",
                        "phase": "U11_TARGET_INSTALLED_STARTED",
                        "recovery_required": False,
                        "target_acceptance": {"attempts": 1, "retry_after_unix": 2_000_000_000},
                    }
                ),
                encoding="utf-8",
            )
            return SimpleNamespace(returncode=0, stdout=b'{"status":"PENDING"}\n', stderr=b"")
        if len(cmd) >= 4 and cmd[3] == "--check-application-start":
            return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(mod, "run_cmd", fake_run)
    paths = mod.RemotePaths(
        live_pyz=pyz,
        state_root=tmp_path,
        tx_file=tx_file,
        release_pin=pin,
        approved_manifest=manifest,
        host_ed25519_pub=pub,
    )
    assert mod.run_remote_install(paths=paths, require_root=False, poll_interval=0) == 0
    out = capsys.readouterr().out
    assert "TRANSACTION_B_STATUS=COMMITTED" in out
    assert "TRANSACTION_B_PHASE=U13A_COMMITTED" in out
    assert "HA_PORTABLE_IDENTITY_VERDICT=VERIFIED" in out
    assert "OLD_2026_10_0_IMAGE_PRESENT=false" in out
    assert "PROTECTED_DATA_BASELINE_COMPARE=PASS" in out
    assert "MANAGER_BROKER_HA_SELF_TEST=PASS" in out
    assert "RESULT=R8V13_09_TX_B_U13A_COMMITTED_PASS" in out
    assert poll_count == 1
