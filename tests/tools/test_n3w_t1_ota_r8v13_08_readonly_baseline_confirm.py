from __future__ import annotations

import hashlib
import importlib.util
import json
import os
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
    / "t1_ota_r8v13_08"
    / "N3W_T1_R8V13_08_EXACT_2026_10_0_READONLY_BASELINE_CONFIRM_20261126.py"
)


def _load_module():
    spec = importlib.util.spec_from_file_location("r8v13_08_readonly_confirm", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _make_sandbox(mod, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    root = tmp_path / "fs"
    root.mkdir(parents=True)

    live_pyz = root / "opt/n3w-t1-core-updater/ha-recovery.pyz"
    live_pyz.parent.mkdir(parents=True)
    pyz_bytes = b"REPAIRED-PYZ-PAYLOAD"
    live_pyz.write_bytes(pyz_bytes)

    expected_non_pyz: dict[str, str] = {}
    for index in range(10):
        rel = f"opt/n3w-t1-core-updater/non-pyz-{index}.conf"
        target = root / rel
        content = f"payload-{index}\n".encode()
        target.write_bytes(content)
        expected_non_pyz[rel] = hashlib.sha256(content).hexdigest()

    usb_mount = tmp_path / "usb"
    tx_dir = usb_mount / "N3W-OTA" / mod.EXPECTED_TX_ID
    tx_dir.mkdir(parents=True)
    (tx_dir / "target.tar").write_bytes(b"T" * 128)
    (tx_dir / "predecessor.tar").write_bytes(b"P" * 256)

    tx_doc = {
        "transaction_id_sha256": mod.EXPECTED_TX_ID,
        "status": "COMMITTED",
        "phase": "U13A_COMMITTED",
        "failure_code": None,
        "recovery_required": False,
        "authorization_claimed": True,
        "authorization_consumed": True,
        "authorization_id_sha256": mod.EXPECTED_AUTHORIZATION_ID_SHA256,
        "current_image_ref": mod.EXPECTED_OLD_HA_REF,
        "target_image_ref": mod.EXPECTED_HA_REF,
        "target_loaded_image_id": mod.EXPECTED_HA_ID,
        "target_archive_size": 128,
        "prepared_image_materials": {
            "predecessor": {"archive_size_bytes": 256},
        },
        "predecessor_release_observed": True,
        "target_activation": "WRITES_POSSIBLE",
        "usb_filesystem_uuid": mod.EXPECTED_USB_UUID,
        "usb_capacity_events": [
            {"operation": "target_archive"},
            {"operation": "predecessor_archive"},
            {"operation": "protected_data_backup"},
        ],
        "target_acceptance": {
            "rule": "HA_IMPACT_V1",
            "attempts": 2,
            "monitoring_method": "MAINTENANCE_SELF_TEST_V1",
            "last_attempt_verdicts": {
                "monitoring_path": "PASS",
                "protected_data": "PASS",
            },
            "receipt": {"sha256": "a" * 64},
        },
    }
    state_root = root / "var/lib/n3w-t1-core-updater"
    state_root.mkdir(parents=True)
    tx_file = state_root / "homeassistant-usb-upgrade.json"
    tx_raw = (json.dumps(tx_doc, sort_keys=True) + "\n").encode()
    tx_file.write_bytes(tx_raw)

    host_pub = root / "etc/ssh/ssh_host_ed25519_key.pub"
    host_pub.parent.mkdir(parents=True)
    host_pub.write_text("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFIXTURE\n", encoding="utf-8")

    compose_file = root / "etc/n3wfc4/docker-compose.yml"
    compose_file.parent.mkdir(parents=True)
    compose_file.write_text("services: {}\n", encoding="utf-8")
    compose_env_file = root / "etc/n3wfc4/docker-compose.env"
    compose_env_file.write_text("GH_HOMEASSISTANT_IMAGE=local/n3w-homeassistant:2026.10.0-0c73235a\n", encoding="utf-8")

    monkeypatch.setattr(mod, "EXPECTED_LIVE_PYZ_SHA256", hashlib.sha256(pyz_bytes).hexdigest())
    monkeypatch.setattr(mod, "EXPECTED_LIVE_PYZ_SIZE", len(pyz_bytes))
    monkeypatch.setattr(mod, "EXPECTED_TX_FILE_SHA256", hashlib.sha256(tx_raw).hexdigest())

    product_payload = {
        "system_state": "running",
        "failed_units": [],
        "relevant_failed_units": [],
        "core_units": {
            "n3wfc4-services-activation.service": {"active": "active", "enabled": "enabled"},
            "n3wfc4-broker-activation.service": {"active": "active", "enabled": "enabled"},
            "n3wfc4-broker-ingress-guard.service": {"active": "active", "enabled": "enabled"},
            "n3wfc4-registration-ingress-guard.service": {"active": "active", "enabled": "enabled"},
            "n3wfc4-broker-certificate-lifecycle.timer": {"active": "active", "enabled": "enabled"},
            "n3wfc4-broker-certificate-lifecycle.service": {"active": "inactive", "enabled": "static"},
            "n3wfc4-provision-resume.service": {"active": "active", "enabled": "enabled"},
        },
        "listeners": {"tcp_8883": 1, "tcp_47110": 1, "udp_47111": 1, "tcp_47112": 0},
        "compose_env_sha256": "1" * 64,
        "compose_render_sha256": "2" * 64,
        "image_binding_modes": {
            "broker": "dynamic",
            "homeassistant": "dynamic",
            "manager": "dynamic",
        },
        "ota_installed_version": "2026.10.0",
        "live_launch_sha256": "3" * 64,
        "target_acceptance_runtime_sha256": "4" * 64,
        "ha_portable_identity": {
            "verdict": "VERIFIED",
            "config_digest": "sha256:" + "5" * 64,
            "config_semantics_sha256": "6" * 64,
            "rootfs_diff_ids_sha256": "7" * 64,
        },
        "old_2026_10_4_image_present": False,
        "protected_data_baseline_compare": "PASS",
        "protected_data_fresh_history_present": True,
        "protected_data_fresh_pairing_present": True,
        "protected_data_fresh_sample_sha256": "8" * 64,
        "monitoring_self_test_verdict": "PASS",
        "monitoring_self_test_sha256": "9" * 64,
        "runtime_contracts": {
            "homeassistant": "a" * 64,
            "manager": "b" * 64,
            "broker": "c" * 64,
        },
        "authorities": {
            "prepare": {"present": False},
            "install": {"present": True, "scope": "TERMINAL_TX_A_ONLY", "expired": True, "sha256": "d" * 64, "expires_at_unix": 1700000000},
            "release_pin": {"present": True, "expired": False, "sha256": "e" * 64, "expires_at_unix": 1795698764},
            "approved_manifest": {"present": True, "sha256": "f" * 64},
        },
    }

    unit_active = {
        "n3w-t1-ha-recovery-retry.timer": "active",
        "n3w-t1-ha-ota-ipc.socket": "active",
        "n3w-t1-ha-recovery-retry.service": "inactive",
    }
    unit_enabled = {
        "n3w-t1-ha-recovery-retry.timer": "enabled",
        "n3w-t1-ha-ota-ipc.socket": "enabled",
        "n3w-t1-ha-recovery-startup.service": "enabled",
    }
    commands: list[tuple[str, ...]] = []

    def fake_run(argv, *, check=True, input_bytes=None, timeout=180):
        cmd = tuple(argv)
        commands.append(cmd)
        if cmd[:2] == ("ssh-keygen", "-lf"):
            out = f"256 {mod.EXPECTED_HOST_ED25519_FINGERPRINT} root@t1 (ED25519)\n".encode()
            return SimpleNamespace(returncode=0, stdout=out, stderr=b"")
        if cmd[:2] == ("systemctl", "is-active"):
            state = unit_active[cmd[2]]
            return SimpleNamespace(returncode=0 if state == "active" else 3, stdout=f"{state}\n".encode(), stderr=b"")
        if cmd[:2] == ("systemctl", "is-enabled"):
            state = unit_enabled[cmd[2]]
            return SimpleNamespace(returncode=0 if state == "enabled" else 1, stdout=f"{state}\n".encode(), stderr=b"")
        if cmd[:4] == ("/usr/bin/python3", "-I", str(live_pyz), "--check-application-start"):
            return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")
        if cmd[:3] == ("/usr/bin/python3", "-I", "-c"):
            return SimpleNamespace(returncode=0, stdout=(json.dumps(product_payload) + "\n").encode(), stderr=b"")
        if cmd[0] == "lsblk":
            lsblk_doc = {
                "blockdevices": [
                    {
                        "path": "/dev/sda",
                        "type": "disk",
                        "tran": "usb",
                        "size": 31 * 1024**3,
                        "children": [
                            {
                                "path": "/dev/sda1",
                                "type": "part",
                                "fstype": "ext4",
                                "uuid": mod.EXPECTED_USB_UUID,
                                "size": 30 * 1024**3,
                                "tran": "usb",
                                "mountpoints": [str(usb_mount)],
                            }
                        ],
                    }
                ]
            }
            return SimpleNamespace(returncode=0, stdout=json.dumps(lsblk_doc).encode(), stderr=b"")
        if cmd[0] == "findmnt":
            return SimpleNamespace(returncode=0, stdout=f"{usb_mount} ext4 rw,relatime\n".encode(), stderr=b"")
        raise AssertionError(f"unexpected command: {cmd}")

    def fake_statvfs(path):
        if Path(path) == usb_mount:
            return SimpleNamespace(f_frsize=4096, f_blocks=(28 * 1024**3) // 4096, f_bavail=(17 * 1024**3) // 4096)
        return SimpleNamespace(f_frsize=4096, f_blocks=(14 * 1024**3) // 4096, f_bavail=(4 * 1024**3) // 4096)

    monkeypatch.setattr(mod, "run_cmd", fake_run)
    monkeypatch.setattr(os, "statvfs", fake_statvfs)

    paths = mod.RemotePaths(
        root=root,
        live_pyz=live_pyz,
        state_root=state_root,
        tx_file=tx_file,
        host_ed25519_pub=host_pub,
        compose_file=compose_file,
        compose_env_file=compose_env_file,
    )
    return paths, expected_non_pyz, commands, usb_mount, unit_active


def test_script_bindings_readonly_audit_and_py39_compatibility() -> None:
    text = SCRIPT.read_text(encoding="utf-8")
    mod = _load_module()

    compile(mod.REMOTE_PRODUCT_INSPECT_SCRIPT, "<remote-product-inspect>", "exec")
    assert "slots=True" not in text

    for literal in (
        'ALLOWED_REPO_SLUG = "chrenguo-stack/HomeAssistant_Anti"',
        'CANDIDATE_SOURCE_HEAD = "c47d24294306be1b121aaadaf7c03f3d144e46b4"',
        "48d4ccd69f512bd21b5a7600cba583e035433113006d7280f0251f83c31e596a",
        "507b23c92fcd853fa06340c713e247da28bcce5c572e466bae8ba3bcff029bd0",
        "EXPECTED_LIVE_PYZ_SIZE = 502850",
        "SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE",
        "86b2fb28429672f6bd27269a62549d774e50814e1e428d6a79a8de531eb0cea0",
        "7de77da1a77b68d2cebd2e4fb66cfd437af454daed6af8e7310307b9bffbb94c",
        "ce90b8725e3849209ad6a2efbacff83f404db467160864e4450eb983bfea17fd",
        "local/n3w-homeassistant:2026.10.0-0c73235a",
        "sha256:c261fa53f30508951833492ba2a19af6cfbb6aa8f2806b531d8f5c6599265306",
        "b72ac2fc-79a0-4fb8-888e-f35b0114f959",
        "REQUIRED_ACTIVE_ENABLED_UNITS",
    ):
        assert literal in text

    for forbidden in (
        "n3wfc4-registration-guard.service",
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
        "--resume-pending",
        "--install-requested",
        "issue-install-authority",
        "issue-prepare-authority",
        "atomic_publish",
        "os.replace",
        "shutil.copy",
        "shutil.rmtree",
        "scp",
        '"chrenguo-stack/HomeAssistant"',
    ):
        assert forbidden not in text


def test_local_expected_hashes_match_deploy_and_guard_origin(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mod = _load_module()
    expected_non_pyz = mod.build_expected_installed_hashes(ROOT, tmp_path / "stdlib")
    assert len(expected_non_pyz) == 10

    tools_dir = str(ROOT / "tools")
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    import n3w_t1_core_updater_ha_recovery_deploy as deploy

    ref_dir = tmp_path / "ref"
    ref_manifest = deploy.build(ROOT, mod.CANDIDATE_SOURCE_HEAD, ref_dir)
    assert ref_manifest == mod.EXPECTED_CANDIDATE_MANIFEST_SHA256
    assert mod.sha256_file(ref_dir / "ha-recovery.pyz") == mod.EXPECTED_LIVE_PYZ_SHA256
    for name, rel_dest in mod.PACKAGE_DESTINATIONS.items():
        if name == mod.PACKAGE_ARCHIVE:
            continue
        assert expected_non_pyz[rel_dest] == mod.sha256_file(ref_dir / name)

    monkeypatch.setattr(
        mod,
        "run_cmd",
        lambda *_a, **_kw: SimpleNamespace(
            stdout=b"https://github.com/chrenguo-stack/HomeAssistant.git\n"
        ),
    )
    with pytest.raises(mod.GateError, match="unauthorized_repository_origin"):
        mod.require_authorized_repo(ROOT)


def test_remote_verify_passes_and_is_strictly_readonly(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mod = _load_module()
    paths, expected_non_pyz, _commands, _usb_mount, _unit_active = _make_sandbox(
        mod, tmp_path, monkeypatch
    )
    before_pyz = paths.live_pyz.read_bytes()
    before_tx = paths.tx_file.read_bytes()

    assert mod.run_remote_verify(expected_non_pyz, paths=paths, require_root=False) == 0
    out = capsys.readouterr().out
    for expected_line in (
        "TEN_NON_PYZ_INSTALLED_EXACT=true",
        "TRANSACTION_A_STATUS=COMMITTED",
        "TRANSACTION_A_PHASE=U13A_COMMITTED",
        "BOOT_GUARD_CHECK_APPLICATION_START=PASS",
        "OTA_INSTALLED_VERSION=2026.10.0",
        "HA_PORTABLE_IDENTITY_VERDICT=VERIFIED",
        "OLD_2026_10_4_IMAGE_PRESENT=false",
        "PROTECTED_DATA_BASELINE_COMPARE=PASS",
        "MANAGER_BROKER_HA_SELF_TEST=PASS",
        "BOUND_USB_TX_A_PRESERVED=true",
        "T1_MUTATION=false",
        "TRANSACTION_A_TERMINAL_NO_REPLAY=true",
        "HEALTHY_EXACT_2026_10_0_BASELINE=true",
        "R8V13_09_AUTO_ADVANCE=false",
        "RESULT=R8V13_08_EXACT_2026_10_0_READONLY_BASELINE_PASS",
    ):
        assert expected_line in out
    assert paths.live_pyz.read_bytes() == before_pyz
    assert paths.tx_file.read_bytes() == before_tx


def test_remote_verify_fails_closed_on_drift(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mod = _load_module()
    paths, expected_non_pyz, _commands, usb_mount, unit_active = _make_sandbox(
        mod, tmp_path, monkeypatch
    )

    # 1. Non-pyz payload drift
    bad_non_pyz = dict(expected_non_pyz)
    first_key = next(iter(bad_non_pyz))
    bad_non_pyz[first_key] = "0" * 64
    with pytest.raises(mod.GateError, match="installed_non_pyz_drift"):
        mod.run_remote_verify(bad_non_pyz, paths=paths, require_root=False)

    # 2. USB archive size drift
    target_tar = usb_mount / "N3W-OTA" / mod.EXPECTED_TX_ID / "target.tar"
    target_tar.write_bytes(b"T" * 10)
    with pytest.raises(mod.GateError, match="bound_usb_tx_archive_size_drift:target"):
        mod.run_remote_verify(expected_non_pyz, paths=paths, require_root=False)
    target_tar.write_bytes(b"T" * 128)

    # 3. Retry service failed
    unit_active["n3w-t1-ha-recovery-retry.service"] = "failed"
    with pytest.raises(mod.GateError, match="updater_retry_service_state_drift:failed"):
        mod.run_remote_verify(expected_non_pyz, paths=paths, require_root=False)
    unit_active["n3w-t1-ha-recovery-retry.service"] = "inactive"

    # 4. Transaction file hash drift
    paths.tx_file.write_bytes(paths.tx_file.read_bytes() + b" ")
    with pytest.raises(mod.GateError, match="transaction_file_sha256_drift"):
        mod.run_remote_verify(expected_non_pyz, paths=paths, require_root=False)


def test_local_driver_requires_ssh_target_and_uses_b64_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mod = _load_module()
    monkeypatch.delenv(mod.SSH_TARGET_ENV, raising=False)
    with pytest.raises(mod.GateError, match="ssh_target_required"):
        mod.run_local_driver(ROOT)

    captured: list[tuple[str, dict]] = []
    monkeypatch.setenv(mod.SSH_TARGET_ENV, "root@example.invalid")
    monkeypatch.setattr(
        mod,
        "_ssh_exec_self",
        lambda target, config: (captured.append((target, config)), 0)[1],
    )
    assert mod.run_local_driver(ROOT) == 0
    assert len(captured) == 1
    assert captured[0][0] == "root@example.invalid"
    assert len(captured[0][1]["expected_non_pyz"]) == 10
