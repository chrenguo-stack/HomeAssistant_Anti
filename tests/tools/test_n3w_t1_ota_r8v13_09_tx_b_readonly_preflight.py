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
    / "N3W_T1_R8V13_09_TX_B_READONLY_PREFLIGHT_20261126.py"
)


def _load_module():
    spec = importlib.util.spec_from_file_location("r8v13_09_tx_b_preflight", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_preflight_bindings_readonly_audit_and_py39() -> None:
    text = SCRIPT.read_text(encoding="utf-8")
    mod = _load_module()
    compile(mod.REMOTE_MEASURE_SCRIPT, "<remote-measure>", "exec")
    assert "slots=True" not in text

    for literal in (
        'ALLOWED_REPO_SLUG = "chrenguo-stack/HomeAssistant_Anti"',
        "6966b4fe4d7620ccc436643cc840da9ae95e6010",
        "local/n3w-homeassistant:2026.10.4-5881590f",
        "local/n3w-homeassistant:2026.10.0-0c73235a",
        "eba1da958fc9c759c30d1cb34445c364e895bcd8d5e6c0d8392ab6849ece9973",
        "835309535",
        "df95749cec1e48796d2cf3241d19739601fe7be78c48638284d10eec786e4fd2",
        "6df314ff886a9960c1ee9c52928391d4d36cc288242425bccb16ad1c00c8209d",
        "507b23c92fcd853fa06340c713e247da28bcce5c572e466bae8ba3bcff029bd0",
        "7de77da1a77b68d2cebd2e4fb66cfd437af454daed6af8e7310307b9bffbb94c",
    ):
        assert literal in text

    for forbidden in (
        "materialize-candidate",
        "--maintenance-submit-approved-release",
        "--issue-prepare-authority",
        "--issue-install-authority",
        "--resume-pending",
        "docker load",
        "docker image rm",
        "systemctl start",
        "systemctl stop",
        "systemctl reboot",
        '"chrenguo-stack/HomeAssistant"',
    ):
        assert forbidden not in text


def test_target_manifest_binding_and_forbidden_origin_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mod = _load_module()
    doc = mod.verify_target_manifest(ROOT)
    assert doc["target_image_ref"] == mod.EXPECTED_TARGET_REF
    assert doc["expected_predecessor_image_ref"] == mod.EXPECTED_PREDECESSOR_REF

    monkeypatch.setattr(
        mod,
        "run_cmd",
        lambda *_a, **_kw: SimpleNamespace(
            stdout=b"https://github.com/chrenguo-stack/HomeAssistant.git\n"
        ),
    )
    with pytest.raises(mod.GateError, match="unauthorized_repository_origin"):
        mod.require_authorized_repo(ROOT)


def test_find_frozen_archive_skips_forbidden_homeassistant_repo(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mod = _load_module()
    payload = b"FROZEN-10-4-SAMPLE"
    monkeypatch.setattr(mod, "EXPECTED_FROZEN_ARCHIVE_SIZE", len(payload))
    monkeypatch.setattr(
        mod, "EXPECTED_FROZEN_ARCHIVE_SHA256", hashlib.sha256(payload).hexdigest()
    )

    forbidden_dir = tmp_path / "HomeAssistant"
    forbidden_dir.mkdir()
    (forbidden_dir / "homeassistant-arm64.tar.gz").write_bytes(payload)
    assert mod.find_frozen_archive_in_roots([tmp_path])["found"] == "false"

    allowed_dir = tmp_path / "Downloads"
    allowed_dir.mkdir()
    target = allowed_dir / "homeassistant-arm64.tar.gz"
    target.write_bytes(payload)
    found = mod.find_frozen_archive_in_roots([tmp_path])
    assert found == {"found": "true", "kind": "frozen_tar_gz", "path": str(target)}


def test_remote_preflight_passes_readonly(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mod = _load_module()
    pyz = tmp_path / "ha-recovery.pyz"
    pyz.write_bytes(b"PYZ")
    tx = tmp_path / "tx.json"
    tx.write_bytes(b"{}\n")
    pub = tmp_path / "host.pub"
    pub.write_text("ssh-ed25519 AAAA\n", encoding="utf-8")
    usb = tmp_path / "usb"
    tx_dir = usb / "N3W-OTA" / mod.EXPECTED_TX_A_ID
    tx_dir.mkdir(parents=True)
    fallback = tx_dir / "predecessor.tar"
    fallback.write_bytes(b"P" * 64)

    monkeypatch.setattr(mod, "EXPECTED_LIVE_PYZ_SHA256", hashlib.sha256(b"PYZ").hexdigest())
    monkeypatch.setattr(mod, "EXPECTED_TX_A_FILE_SHA256", hashlib.sha256(b"{}\n").hexdigest())
    monkeypatch.setattr(mod, "EXPECTED_USB_FALLBACK_PREDECESSOR_SIZE", 64)

    measured = {
        "live_launch_sha256": mod.EXPECTED_LIVE_2026_10_0_LAUNCH_SHA256,
        "measured_predecessor_2026_10_0_bytes": 2448553472,
        "usb_mount": str(usb),
        "usb_block_size": 4096,
        "usb_available_bytes": 18336690176,
        "root_block_size": 4096,
        "root_available_bytes": 4676640768,
    }

    def fake_run(argv, *, check=True, timeout=180):
        cmd = tuple(argv)
        if cmd[:2] == ("ssh-keygen", "-lf"):
            return SimpleNamespace(
                returncode=0,
                stdout=f"256 {mod.EXPECTED_HOST_ED25519_FINGERPRINT} root@t1 (ED25519)\n".encode(),
                stderr=b"",
            )
        if cmd[:3] == ("/usr/bin/python3", "-I", "-c"):
            return SimpleNamespace(
                returncode=0,
                stdout=(json.dumps(measured) + "\n").encode(),
                stderr=b"",
            )
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(mod, "run_cmd", fake_run)
    paths = mod.RemotePaths(
        live_pyz=pyz,
        state_root=tmp_path,
        tx_file=tx,
        host_ed25519_pub=pub,
    )
    assert mod.run_remote_preflight(paths=paths, require_root=False) == 0
    out = capsys.readouterr().out
    assert "TARGET_2026_10_4_PRESENT=false" in out
    assert "REMOTE_USB_TX_A_PREDECESSOR_FALLBACK_PRESENT=true" in out
    assert "FROZEN_ROOT_CAPACITY_PASS=true" in out
    assert "FROZEN_USB_CAPACITY_PASS=true" in out
    assert "FALLBACK_ROOT_CAPACITY_PASS=true" in out
    assert "FALLBACK_USB_CAPACITY_PASS=true" in out
    assert "T1_MUTATION=false" in out
    assert "TRANSACTION_B_CREATED=false" in out
    assert "RESULT=R8V13_09_TX_B_READONLY_PREFLIGHT_PASS" in out
