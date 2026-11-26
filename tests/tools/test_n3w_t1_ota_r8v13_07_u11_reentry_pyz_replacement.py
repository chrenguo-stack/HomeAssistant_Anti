from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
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
    / "t1_ota_r8v13_07"
    / "N3W_T1_R8V13_07_U11_REENTRY_PYZ_REPLACEMENT_20261126.py"
)


def _load_module():
    spec = importlib.util.spec_from_file_location("u11_pyz_replacement", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _make_sandbox(
    mod,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    stage_candidate: bool = False,
) -> tuple[object, dict[str, str], list[tuple[str, ...]], dict[str, str]]:
    root = tmp_path / "fs"
    root.mkdir(parents=True)

    live_pyz = root / "opt/n3w-t1-core-updater/ha-recovery.pyz"
    live_pyz.parent.mkdir(parents=True)
    old_bytes = b"OLD-PYZ-PAYLOAD"
    new_bytes = b"NEW-PYZ-PAYLOAD-FIXED"
    live_pyz.write_bytes(old_bytes)

    expected_non_pyz: dict[str, str] = {}
    for index in range(10):
        rel = f"opt/n3w-t1-core-updater/non-pyz-{index}.conf"
        target = root / rel
        content = f"payload-{index}\n".encode()
        target.write_bytes(content)
        expected_non_pyz[rel] = hashlib.sha256(content).hexdigest()

    tx_doc = {
        "transaction_id_sha256": mod.EXPECTED_TX_ID,
        "status": "ACTIVE",
        "phase": "U11_TARGET_INSTALLED_STARTED",
        "failure_code": None,
        "recovery_required": False,
        "authorization_claimed": True,
        "authorization_consumed": True,
        "authorization_id_sha256": mod.EXPECTED_AUTHORIZATION_ID_SHA256,
        "predecessor_release_observed": True,
        "target_loaded_image_id": mod.EXPECTED_TARGET_ID,
        "target_activation": "WRITES_POSSIBLE",
        "usb_filesystem_uuid": mod.EXPECTED_USB_UUID,
        "target_acceptance": {
            "rule": "HA_IMPACT_V1",
            "attempts": 1,
            "monitoring_method": "MAINTENANCE_SELF_TEST_V1",
            "last_attempt_verdicts": {
                "monitoring_path": "EVIDENCE_UNAVAILABLE",
                "protected_data": "EVIDENCE_UNAVAILABLE",
            },
            "retry_after_unix": mod.EXPECTED_RETRY_AFTER_UNIX,
        },
    }
    tx_file = root / "var/lib/n3w-t1-core-updater/homeassistant-usb-upgrade.json"
    tx_file.parent.mkdir(parents=True)
    tx_raw = (json.dumps(tx_doc, sort_keys=True) + "\n").encode()
    tx_file.write_bytes(tx_raw)

    host_pub = root / "etc/ssh/ssh_host_ed25519_key.pub"
    host_pub.parent.mkdir(parents=True)
    host_pub.write_text("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFIXTURE\n", encoding="utf-8")

    stage_dir = tmp_path / "stage"
    if stage_candidate:
        stage_dir.mkdir(mode=0o700)
        cand = stage_dir / "new-ha-recovery.pyz"
        cand.write_bytes(new_bytes)
        cand.chmod(0o600)

    monkeypatch.setattr(mod, "EXPECTED_OLD_PYZ_SHA256", hashlib.sha256(old_bytes).hexdigest())
    monkeypatch.setattr(mod, "EXPECTED_NEW_PYZ_SHA256", hashlib.sha256(new_bytes).hexdigest())
    monkeypatch.setattr(mod, "EXPECTED_NEW_PYZ_SIZE", len(new_bytes))
    monkeypatch.setattr(mod, "EXPECTED_TX_FILE_SHA256", hashlib.sha256(tx_raw).hexdigest())

    unit_states = {
        "n3wfc4-services-activation.service": "active",
        "n3wfc4-broker-activation.service": "active",
        "n3w-t1-ha-recovery-retry.timer": "active",
        "n3w-t1-ha-recovery-retry.service": "failed",
        "n3w-t1-ha-ota-ipc.socket": "active",
        "n3w-t1-ha-ota-ipc.service": "inactive",
    }
    commands: list[tuple[str, ...]] = []

    def fake_run(argv, *, check=True, input_bytes=None, timeout=180):
        cmd = tuple(argv)
        commands.append(cmd)
        if cmd[:2] == ("ssh-keygen", "-lf"):
            out = f"256 {mod.EXPECTED_HOST_ED25519_FINGERPRINT} root@t1 (ED25519)\n".encode()
            return SimpleNamespace(returncode=0, stdout=out, stderr=b"")
        if cmd[:2] == ("systemctl", "is-active"):
            state = unit_states[cmd[2]]
            return SimpleNamespace(returncode=0 if state == "active" else 3, stdout=f"{state}\n".encode(), stderr=b"")
        if cmd[:2] == ("systemctl", "stop"):
            unit_states[cmd[2]] = "inactive"
            return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")
        if cmd[:2] == ("systemctl", "start"):
            unit_states[cmd[2]] = "active"
            return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")
        if cmd[:2] == ("docker", "inspect"):
            name = cmd[2]
            mapping = {
                "n3wfc4-homeassistant-1": f"running|{mod.EXPECTED_TARGET_REF}|{mod.EXPECTED_TARGET_ID}\n",
                "n3wfc4-manager-1": f"running|{mod.EXPECTED_MANAGER_REF}|sha256:{'1' * 64}\n",
                "n3wfc4-broker-1": f"running|{mod.EXPECTED_BROKER_REF}|sha256:{'2' * 64}\n",
            }
            return SimpleNamespace(returncode=0, stdout=mapping[name].encode(), stderr=b"")
        if cmd[0] == "findmnt":
            return SimpleNamespace(returncode=0, stdout=b"/mnt/n3w-ha-r8-predecessor ext4 rw,relatime\n", stderr=b"")
        if len(cmd) >= 3 and cmd[1] == "-I" and cmd[2] in {"-c", str(live_pyz)}:
            return SimpleNamespace(returncode=0, stdout=b"ok\n", stderr=b"")
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(mod, "run_cmd", fake_run)
    paths = mod.RemotePaths(
        root=root,
        live_pyz=live_pyz,
        tx_file=tx_file,
        host_ed25519_pub=host_pub,
        stage_dir=stage_dir,
    )
    return paths, expected_non_pyz, commands, unit_states


def test_executor_exact_bindings_and_forbidden_command_audit() -> None:
    text = SCRIPT.read_text(encoding="utf-8")
    for literal in (
        'ALLOWED_REPO_SLUG = "chrenguo-stack/HomeAssistant_Anti"',
        'BASE_SOURCE_HEAD = "b42fd47125f4641827f3ac9dd90ce6f98b476693"',
        'CANDIDATE_SOURCE_HEAD = "c47d24294306be1b121aaadaf7c03f3d144e46b4"',
        "48d4ccd69f512bd21b5a7600cba583e035433113006d7280f0251f83c31e596a",
        "807110108df6580328e9ecde2ea18321c199b07caab4fb1c087f81d8df1b7cd2",
        "507b23c92fcd853fa06340c713e247da28bcce5c572e466bae8ba3bcff029bd0",
        "EXPECTED_NEW_PYZ_SIZE = 502850",
        "SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE",
        "86b2fb28429672f6bd27269a62549d774e50814e1e428d6a79a8de531eb0cea0",
        "5b165ed482588bf6e5dba5a017e5a85542378e1dc20e91a88f0d53ea7709a530",
        "ce90b8725e3849209ad6a2efbacff83f404db467160864e4450eb983bfea17fd",
        "b72ac2fc-79a0-4fb8-888e-f35b0114f959",
    ):
        assert literal in text

    for forbidden in (
        "docker load",
        "docker pull",
        "docker image rm",
        "docker rmi",
        "docker compose up",
        "docker compose down",
        "--resume-pending",
        "--install-requested",
        "issue-install-authority",
        "issue-prepare-authority",
        "systemctl reboot",
        "shutdown",
        '"chrenguo-stack/HomeAssistant"',
    ):
        assert forbidden not in text


def test_local_candidate_build_and_repo_origin_guard(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mod = _load_module()
    cand_pyz, non_pyz = mod.build_and_verify_candidate_delta(ROOT, tmp_path / "stdlib")
    assert mod.sha256_file(cand_pyz) == mod.EXPECTED_NEW_PYZ_SHA256
    assert cand_pyz.stat().st_size == mod.EXPECTED_NEW_PYZ_SIZE
    assert len(non_pyz) == 10

    tools_dir = str(ROOT / "tools")
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    import n3w_t1_core_updater_ha_recovery_deploy as deploy

    ref_dir = tmp_path / "ref"
    ref_manifest = deploy.build(ROOT, mod.CANDIDATE_SOURCE_HEAD, ref_dir)
    assert ref_manifest == mod.EXPECTED_CANDIDATE_MANIFEST_SHA256
    assert (ref_dir / "ha-recovery.pyz").read_bytes() == cand_pyz.read_bytes()
    assert (ref_dir / "manifest.json").read_bytes() == (
        cand_pyz.with_name("manifest.json")
    ).read_bytes()
    assert "slots=True" not in SCRIPT.read_text(encoding="utf-8")

    monkeypatch.setattr(
        mod,
        "run_cmd",
        lambda *_a, **_kw: SimpleNamespace(stdout=b"https://github.com/chrenguo-stack/HomeAssistant.git\n"),
    )
    with pytest.raises(mod.GateError, match="unauthorized_repository_origin"):
        mod.require_authorized_repo(ROOT)


def test_replace_mode_requires_explicit_approval_before_ssh(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mod = _load_module()
    monkeypatch.delenv(mod.APPROVAL_ENV, raising=False)
    monkeypatch.setenv(mod.SSH_TARGET_ENV, "root@example.invalid")
    monkeypatch.setattr(
        mod,
        "_ssh_exec_self",
        lambda *_a, **_kw: pytest.fail("SSH must not run without explicit approval"),
    )
    with pytest.raises(mod.GateError, match="explicit_approval_required"):
        mod.run_local_driver("replace", ROOT)


def test_remote_readonly_rebind_passes_and_fails_closed_on_drift(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mod = _load_module()
    paths, expected_non_pyz, commands, _ = _make_sandbox(mod, tmp_path, monkeypatch)
    before_pyz = paths.live_pyz.read_bytes()
    before_tx = paths.tx_file.read_bytes()

    assert mod.run_remote_readonly_rebind(expected_non_pyz, paths=paths, require_root=False) == 0
    out = capsys.readouterr().out
    assert "RESULT=R8V13_07_U11_PYZ_REPLACEMENT_READONLY_REBIND_PASS" in out
    assert "T1_MUTATION=false" in out
    assert paths.live_pyz.read_bytes() == before_pyz
    assert paths.tx_file.read_bytes() == before_tx
    assert not any(cmd[:2] in {("systemctl", "stop"), ("systemctl", "start")} for cmd in commands)

    # Drift in transaction file must fail closed.
    paths.tx_file.write_bytes(before_tx + b" ")
    with pytest.raises(mod.GateError, match="transaction_file_sha256_drift"):
        mod.run_remote_readonly_rebind(expected_non_pyz, paths=paths, require_root=False)


def test_remote_replace_atomic_publish_and_post_publish_rollback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mod = _load_module()
    paths, expected_non_pyz, commands, unit_states = _make_sandbox(
        mod,
        tmp_path,
        monkeypatch,
        stage_candidate=True,
    )
    old_sha = mod.EXPECTED_OLD_PYZ_SHA256
    new_sha = mod.EXPECTED_NEW_PYZ_SHA256

    assert mod.run_remote_replace(expected_non_pyz, paths=paths, require_root=False) == 0
    out = capsys.readouterr().out
    assert "RESULT=R8V13_07_U11_PYZ_REPLACEMENT_PASS" in out
    assert f"LIVE_RECOVERY_PYZ_SHA256={new_sha}" in out
    assert mod.sha256_file(paths.live_pyz) == new_sha
    assert not paths.stage_dir.exists()
    assert unit_states["n3w-t1-ha-recovery-retry.timer"] == "active"
    assert unit_states["n3w-t1-ha-ota-ipc.socket"] == "active"
    assert not any(
        cmd[:2] == ("systemctl", "stop") and cmd[2] in mod.APP_UNITS for cmd in commands
    )

    # Now test automatic rollback on post-publish verification error.
    paths2, expected_non_pyz2, _, unit_states2 = _make_sandbox(
        mod,
        tmp_path / "rollback",
        monkeypatch,
        stage_candidate=True,
    )
    orig_verify = mod._verify_non_pyz_payloads
    calls = {"count": 0}

    def fail_post_publish(observed_paths, non_pyz):
        calls["count"] += 1
        if calls["count"] == 2:
            raise mod.GateError("synthetic_post_publish_drift")
        orig_verify(observed_paths, non_pyz)

    monkeypatch.setattr(mod, "_verify_non_pyz_payloads", fail_post_publish)
    with pytest.raises(mod.GateError, match="synthetic_post_publish_drift"):
        mod.run_remote_replace(expected_non_pyz2, paths=paths2, require_root=False)
    out = capsys.readouterr().out
    assert "PYZ_ROLLBACK=PASS" in out
    assert "RESULT=R8V13_07_U11_PYZ_REPLACEMENT_STOP" in out
    assert mod.sha256_file(paths2.live_pyz) == old_sha
    assert unit_states2["n3w-t1-ha-recovery-retry.timer"] == "active"
    assert unit_states2["n3w-t1-ha-ota-ipc.socket"] == "active"


def test_remote_observe_reports_committed_state_without_mutation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mod = _load_module()
    paths, _, _, _ = _make_sandbox(mod, tmp_path, monkeypatch)
    committed = json.loads(paths.tx_file.read_text(encoding="utf-8"))
    committed["status"] = "COMMITTED"
    committed["phase"] = "U13A_COMMITTED"
    committed["target_acceptance"]["attempts"] = 2
    committed["target_acceptance"]["last_attempt_verdicts"] = {
        "monitoring_path": "PASS",
        "protected_data": "PASS",
    }
    committed["target_acceptance"].pop("retry_after_unix")
    committed["target_acceptance"]["receipt"] = {"runtime_sha256": "a" * 64}
    paths.tx_file.write_text(json.dumps(committed), encoding="utf-8")

    assert mod.run_remote_observe(paths=paths, require_root=False) == 0
    out = capsys.readouterr().out
    assert "TX_STATUS=COMMITTED" in out
    assert "TX_PHASE=U13A_COMMITTED" in out
    assert "TX_ATTEMPTS=2" in out
    assert "TX_RECEIPT_PRESENT=true" in out
    assert "RESULT=R8V13_07_U11_OBSERVE_PASS" in out


def test_stdin_piped_help_and_bash_b64_transport_work_standalone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = subprocess.run(
        [sys.executable, "-I", "-", "--help"],
        input=SCRIPT.read_bytes(),
        capture_output=True,
        check=True,
        timeout=30,
    )
    assert b"--config-b64" in result.stdout

    mod = _load_module()
    captured: list[tuple[str, ...]] = []

    def fake_run(command, *, input=None, check=False, timeout=300):
        captured.append(tuple(command))
        return SimpleNamespace(returncode=0)

    sample = {
        "expected_non_pyz": {
            "etc/systemd/system/a.service": "a" * 64,
            "opt/n3w-t1-core-updater/b.yml": "b" * 64,
        }
    }
    with monkeypatch.context() as patch:
        patch.setattr(mod.subprocess, "run", fake_run)
        assert mod._ssh_exec_self("root@example.invalid", "readonly-rebind", sample) == 0
    remote_cmd = captured[0][-1]
    assert "{" not in remote_cmd and "}" not in remote_cmd
    # Pass through real bash -c exactly like sshd does; must parse --config-b64 and stop at root_required, never argparse error.
    bash_cmd = remote_cmd.replace("/usr/bin/python3", sys.executable, 1)
    ran = subprocess.run(
        ["bash", "-c", bash_cmd],
        input=SCRIPT.read_bytes(),
        capture_output=True,
        check=False,
        timeout=30,
    )
    assert b"unrecognized arguments" not in ran.stderr
    assert b"GATE_STOP=root_required" in ran.stderr or ran.returncode == 0
