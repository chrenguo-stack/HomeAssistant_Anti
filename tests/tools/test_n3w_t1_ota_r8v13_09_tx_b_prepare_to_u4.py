from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import zipfile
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
    / "N3W_T1_R8V13_09_TX_B_PREPARE_TO_U4_20261126.py"
)


def _load_module():
    spec = importlib.util.spec_from_file_location("r8v13_09_tx_b_prepare", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_prepare_executor_bindings_boundary_audit_and_py39() -> None:
    text = SCRIPT.read_text(encoding="utf-8")
    mod = _load_module()

    compile(mod.REMOTE_PREMUTATION_SCRIPT, "<remote-premutation>", "exec")
    compile(mod.REMOTE_FINAL_U4_VERIFY_SCRIPT, "<remote-final-u4>", "exec")
    assert "slots=True" not in text

    for literal in (
        'ALLOWED_REPO_SLUG = "chrenguo-stack/HomeAssistant_Anti"',
        'APPROVAL_ENV = "N3W_T1_R8V13_09_TX_B_PREPARE_APPROVED"',
        "6966b4fe4d7620ccc436643cc840da9ae95e6010",
        "homeassistant-r8-v13-2026.10.4",
        "local/n3w-homeassistant:2026.10.4-5881590f",
        "local/n3w-homeassistant:2026.10.0-0c73235a",
        "df95749cec1e48796d2cf3241d19739601fe7be78c48638284d10eec786e4fd2",
        "eba1da958fc9c759c30d1cb34445c364e895bcd8d5e6c0d8392ab6849ece9973",
        "835309535",
        "507b23c92fcd853fa06340c713e247da28bcce5c572e466bae8ba3bcff029bd0",
        "7de77da1a77b68d2cebd2e4fb66cfd437af454daed6af8e7310307b9bffbb94c",
        "6df314ff886a9960c1ee9c52928391d4d36cc288242425bccb16ad1c00c8209d",
        "ControlMaster=no",
        "BatchMode=yes",
    ):
        assert literal in text

    for forbidden in (
        "--issue-install-authority",
        '"INSTALL"',
        "docker load",
        "docker pull",
        "docker image rm",
        "docker rmi",
        "docker compose up",
        "docker compose down",
        "systemctl start",
        "systemctl stop",
        "systemctl restart",
        "systemctl reboot",
        '"scp"',
        '"chrenguo-stack/HomeAssistant"',
    ):
        assert forbidden not in text


def test_approved_manifest_passes_real_product_candidate_admission(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mod = _load_module()
    raw, digest = mod.build_approved_manifest_bytes(ROOT)
    assert len(digest) == 64

    tools_dir = str(ROOT / "tools")
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    from n3w_t1_core_updater_ha_ipc import candidate_admission

    admission = candidate_admission(
        raw,
        {
            "image_ref": mod.EXPECTED_PREDECESSOR_REF,
            "image_id": mod.EXPECTED_PREDECESSOR_ID,
            "platform": "linux/arm64",
        },
    )
    assert admission.release_identity == mod.RELEASE_IDENTITY
    assert admission.current_image_ref == mod.EXPECTED_PREDECESSOR_REF
    assert admission.target_image_ref == mod.EXPECTED_TARGET_REF
    assert admission.target_archive_sha256 == mod.EXPECTED_FROZEN_ARCHIVE_SHA256
    assert admission.target_archive_size == mod.EXPECTED_FROZEN_ARCHIVE_SIZE

    monkeypatch.setattr(
        mod,
        "run_cmd",
        lambda *_a, **_kw: SimpleNamespace(
            stdout=b"https://github.com/chrenguo-stack/HomeAssistant.git\n"
        ),
    )
    with pytest.raises(mod.GateError, match="unauthorized_repository_origin"):
        mod.require_authorized_repo(ROOT)


def test_extract_and_verify_frozen_archive_and_approval_gate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mod = _load_module()
    payload = b"FROZEN-10-4-TAR-GZ"
    zip_path = tmp_path / "artifact.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr(mod.EXPECTED_ARCHIVE_MEMBER, payload)

    monkeypatch.setattr(
        mod, "EXPECTED_FROZEN_ZIP_SHA256", hashlib.sha256(zip_path.read_bytes()).hexdigest()
    )
    monkeypatch.setattr(
        mod, "EXPECTED_FROZEN_ARCHIVE_SHA256", hashlib.sha256(payload).hexdigest()
    )
    monkeypatch.setattr(mod, "EXPECTED_FROZEN_ARCHIVE_SIZE", len(payload))

    extracted = mod.extract_and_verify_frozen_archive(zip_path, tmp_path / "out" if False else tmp_path)
    assert extracted.read_bytes() == payload

    monkeypatch.delenv(mod.APPROVAL_ENV, raising=False)
    monkeypatch.setenv(mod.SSH_TARGET_ENV, "root@example.invalid")
    with pytest.raises(mod.GateError, match="explicit_approval_required"):
        mod.run_local_driver(ROOT, zip_path)


def test_remote_prepare_u4_executes_exact_product_steps_and_stops_at_u4(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mod = _load_module()
    pyz = tmp_path / "ha-recovery.pyz"
    pyz.write_bytes(b"PYZ")
    tx_file = tmp_path / "homeassistant-usb-upgrade.json"
    tx_a_raw = json.dumps({"transaction_id_sha256": mod.EXPECTED_TX_A_ID}).encode()
    tx_file.write_bytes(tx_a_raw)
    pub = tmp_path / "host.pub"
    pub.write_text("ssh-ed25519 AAAA\n", encoding="utf-8")

    stage = tmp_path / "stage"
    stage.mkdir(mode=0o700)
    manifest_raw = b'{"release_identity":"homeassistant-r8-v13-2026.10.4"}\n'
    manifest_sha = hashlib.sha256(manifest_raw).hexdigest()
    (stage / "approved-homeassistant.json").write_bytes(manifest_raw)
    archive_bytes = b"ARCHIVE-DATA"
    (stage / mod.EXPECTED_ARCHIVE_MEMBER).write_bytes(archive_bytes)

    monkeypatch.setattr(mod, "EXPECTED_LIVE_PYZ_SHA256", hashlib.sha256(b"PYZ").hexdigest())
    monkeypatch.setattr(mod, "EXPECTED_TX_A_FILE_SHA256", hashlib.sha256(tx_a_raw).hexdigest())
    monkeypatch.setattr(mod, "EXPECTED_FROZEN_ARCHIVE_SIZE", len(archive_bytes))
    monkeypatch.setattr(
        mod, "EXPECTED_FROZEN_ARCHIVE_SHA256", hashlib.sha256(archive_bytes).hexdigest()
    )

    tx_b_id = "b" * 64
    commands: list[tuple[str, ...]] = []

    def fake_run(argv, *, check=True, input_bytes=None, timeout=180):
        cmd = tuple(argv)
        commands.append(cmd)
        if cmd[:2] == ("ssh-keygen", "-lf"):
            return SimpleNamespace(
                returncode=0,
                stdout=f"256 {mod.EXPECTED_HOST_ED25519_FINGERPRINT} root@t1 (ED25519)\n".encode(),
                stderr=b"",
            )
        if len(cmd) >= 4 and cmd[3] == "materialize-candidate":
            out = {
                "status": "CANDIDATE_MATERIALIZED",
                "release_identity": mod.RELEASE_IDENTITY,
                "target_source": "/var/lib/n3w-t1-core-updater/ha-target-test.tar",
            }
            return SimpleNamespace(returncode=0, stdout=json.dumps(out).encode(), stderr=b"")
        if len(cmd) >= 4 and cmd[3] == "--maintenance-submit-approved-release":
            assert cmd[4] == "PREPARE"
            tx_file.write_text(
                json.dumps(
                    {
                        "transaction_id_sha256": tx_b_id,
                        "status": "ACTIVE",
                        "phase": "U1_PREPARE_REQUESTED",
                        "current_image_ref": mod.EXPECTED_PREDECESSOR_REF,
                        "target_image_ref": mod.EXPECTED_TARGET_REF,
                    }
                ),
                encoding="utf-8",
            )
            return SimpleNamespace(returncode=0, stdout=b'{"accepted":true}\n', stderr=b"")
        if len(cmd) >= 4 and cmd[3] == "--issue-prepare-authority":
            return SimpleNamespace(returncode=0, stdout=b'{"status":"ISSUED"}\n', stderr=b"")
        if len(cmd) >= 4 and cmd[3] == "--resume-pending":
            return SimpleNamespace(returncode=0, stdout=b'{"status":"U4"}\n', stderr=b"")
        if cmd[:3] == ("/usr/bin/python3", "-I", "-c"):
            final_doc = {
                "tx_b_id": tx_b_id,
                "tx_b_file_sha256": "c" * 64,
                "tx_b_install_binding_sha256": "d" * 64,
                "prepared_target_sha256": mod.EXPECTED_FROZEN_ARCHIVE_SHA256,
                "prepared_target_size": len(archive_bytes),
                "prepared_predecessor_sha256": "e" * 64,
                "prepared_predecessor_size": 2448553472,
                "usb_capacity_events": [
                    {"operation": "target_archive", "capacity_pass": True},
                    {"operation": "predecessor_archive", "capacity_pass": True},
                ],
                "final_launch_sha256": mod.EXPECTED_LIVE_2026_10_0_LAUNCH_SHA256,
                "final_self_test_sha256": "f" * 64,
                "install_authority_residue": "OLD_TERMINAL_TX_A_ONLY",
                "usb_available_bytes_after": 15000000000,
                "root_available_bytes_after": 4600000000,
            }
            return SimpleNamespace(returncode=0, stdout=json.dumps(final_doc).encode(), stderr=b"")
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(mod, "run_cmd", fake_run)
    paths = mod.RemotePaths(
        live_pyz=pyz,
        state_root=tmp_path,
        tx_file=tx_file,
        host_ed25519_pub=pub,
        stage_dir=stage,
    )
    assert mod.run_remote_prepare_u4(manifest_sha, paths=paths, require_root=False) == 0
    out = capsys.readouterr().out
    assert f"TRANSACTION_B_ID={tx_b_id}" in out
    assert "TRANSACTION_B_PHASE=U4_READY_TO_INSTALL" in out
    assert "TARGET_2026_10_4_PRESENT_AFTER_PREPARE=false" in out
    assert "INSTALL_INTENT=false" in out
    assert "HA_INSTALL_OR_CUTOVER=false" in out
    assert "MANDATORY_STOP_BOUNDARY=U4_READY_TO_INSTALL" in out
    assert "RESULT=R8V13_09_TX_B_PREPARE_TO_U4_PASS" in out
    assert not stage.exists()
