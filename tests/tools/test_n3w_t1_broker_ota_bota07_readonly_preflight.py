from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

from n3w_t1_core_updater_v2_common import ComponentTarget

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = (
    REPO_ROOT
    / "tools/execution_packages/n3w/t1_broker_ota_bota07"
    / "N3W_T1_BROKER_OTA_BOTA07_READONLY_PREFLIGHT_20261127.py"
)


def _load_module():
    spec = importlib.util.spec_from_file_location(
        "n3w_t1_broker_ota_bota07_readonly_preflight", SCRIPT_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    import sys

    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_verify_compatibility_review_passes_on_real_repo() -> None:
    mod = _load_module()
    doc = mod.verify_compatibility_review(REPO_ROOT)
    assert doc["canonical_payload_sha256"] == mod.EXPECTED_COMPAT_REVIEW_SHA256


def test_require_authorized_repo_rejects_canonical_repo(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    mod = _load_module()

    def fake_run(argv: Any, **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(
            argv, 0, stdout=b"https://github.com/chrenguo-stack/HomeAssistant.git\n", stderr=b""
        )

    monkeypatch.setattr(mod, "run_cmd", fake_run)
    with pytest.raises(mod.GateError, match="unauthorized_repository_origin"):
        mod.require_authorized_repo(tmp_path)


def test_parse_allowed_compose_env_omits_secrets_and_rejects_duplicates(
    tmp_path: Path,
) -> None:
    mod = _load_module()
    env_file = tmp_path / "docker-compose.env"
    env_file.write_text(
        "GH_BROKER_IMAGE=local/n3w-mosquitto:2.1.2-3184566d\n"
        "GH_MANAGER_IMAGE=local/greenhouse-manager:fresh-1cae18039eee\n"
        "GH_HOMEASSISTANT_IMAGE=local/n3w-homeassistant:2026.10.4-5881590f\n"
        "GH_SUPER_SECRET_PASSWORD=must_never_appear\n",
        encoding="utf-8",
    )
    parsed = mod.parse_allowed_compose_env(env_file)
    assert parsed["GH_BROKER_IMAGE"] == "local/n3w-mosquitto:2.1.2-3184566d"
    assert parsed["GH_MANAGER_IMAGE"] == "local/greenhouse-manager:fresh-1cae18039eee"
    assert "GH_SUPER_SECRET_PASSWORD" not in parsed
    assert "must_never_appear" not in json.dumps(parsed)

    env_file.write_text(
        "GH_BROKER_IMAGE=a\nGH_BROKER_IMAGE=b\n",
        encoding="utf-8",
    )
    with pytest.raises(mod.GateError, match="compose_env_duplicate_key:GH_BROKER_IMAGE"):
        mod.parse_allowed_compose_env(env_file)


def test_parse_compose_broker_image_line_distinguishes_dynamic_and_legacy_static(
    tmp_path: Path,
) -> None:
    mod = _load_module()
    dynamic_yml = tmp_path / "dynamic.yml"
    dynamic_yml.write_text(
        'services:\n  broker:\n    image: "${GH_BROKER_IMAGE:?GH_BROKER_IMAGE required}"\n  manager:\n    image: x\n',
        encoding="utf-8",
    )
    assert mod.parse_compose_broker_image_line(dynamic_yml)["binding_mode"] == "dynamic"

    static_yml = tmp_path / "static.yml"
    static_yml.write_text(
        "services:\n  broker:\n    image: local/n3w-mosquitto:2.1.2-3184566d\n",
        encoding="utf-8",
    )
    parsed = mod.parse_compose_broker_image_line(static_yml)
    assert parsed["binding_mode"] == "legacy_static"
    assert parsed["raw_image_line"] == "local/n3w-mosquitto:2.1.2-3184566d"


def test_parse_dynsec_secret_free_summary_strips_passwords(tmp_path: Path) -> None:
    mod = _load_module()
    dynsec = tmp_path / "dynamic-security.json"
    dynsec.write_text(
        json.dumps(
            {
                "clients": [
                    {
                        "username": "ha-client",
                        "password": "PBKDF2$TOP_SECRET_HASH",
                        "salt": "SECRET_SALT",
                        "roles": [{"rolename": "ha-role"}],
                    },
                    {
                        "username": "manager-client",
                        "password": "PBKDF2$ANOTHER_SECRET",
                        "roles": [{"rolename": "manager-role"}],
                    },
                ],
                "roles": [
                    {"rolename": "ha-role", "acls": [{"topic": "#"}]},
                    {"rolename": "manager-role", "acls": [{"topic": "#"}]},
                ],
                "groups": [],
                "defaultACLAccess": {"publishClientSend": False},
            }
        ),
        encoding="utf-8",
    )
    summary = mod.parse_dynsec_secret_free_summary(dynsec)
    raw = json.dumps(summary)
    assert "TOP_SECRET_HASH" not in raw
    assert "SECRET_SALT" not in raw
    assert summary["client_count"] == 2
    assert summary["client_usernames"] == ["ha-client", "manager-client"]
    assert summary["role_names"] == ["ha-role", "manager-role"]
    assert len(summary["semantic_sha256"]) == 64


def test_parse_ss_listeners_checks_loopback_1883_and_counts() -> None:
    mod = _load_module()
    good = "\n".join(
        [
            "tcp LISTEN 0 100 127.0.0.1:1883 0.0.0.0:*",
            "tcp LISTEN 0 100 0.0.0.0:8883 0.0.0.0:*",
            "tcp LISTEN 0 128 0.0.0.0:47110 0.0.0.0:*",
            "udp UNCONN 0 0 0.0.0.0:47111 0.0.0.0:*",
        ]
    )
    parsed = mod.parse_ss_listeners(good)
    assert parsed["loopback_1883_only"] is True
    assert parsed["expected_counts_match"] is True

    exposed = good.replace("127.0.0.1:1883", "0.0.0.0:1883")
    assert mod.parse_ss_listeners(exposed)["loopback_1883_only"] is False

    pairing_open = good + "\ntcp LISTEN 0 128 0.0.0.0:47112 0.0.0.0:*"
    assert mod.parse_ss_listeners(pairing_open)["expected_counts_match"] is False


def test_build_broker_target_manifest_passes_component_target_validation() -> None:
    mod = _load_module()
    doc = mod.build_broker_target_manifest(
        target_image_ref="local/n3w-mosquitto:2.1.4-1234abcd",
        target_archive_sha256="a" * 64,
        artifact_id=2026112701,
        artifact_name="n3w-t1-broker-2.1.4-arm64-1234abcd",
    )
    target = ComponentTarget.from_document(doc)
    assert target.component == "broker"
    assert target.target_image_ref == "local/n3w-mosquitto:2.1.4-1234abcd"
    assert target.expected_predecessor_image_ref == "local/n3w-mosquitto:2.1.2-3184566d"
    assert (
        target.compatibility_evidence["review_evidence_sha256"]
        == mod.EXPECTED_COMPAT_REVIEW_SHA256
    )


def test_run_remote_preflight_pass_and_fingerprint_fail_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mod = _load_module()

    host_pub = tmp_path / "ssh_host_ed25519_key.pub"
    host_pub.write_text("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAA fake\n", encoding="utf-8")

    compose_env = tmp_path / "docker-compose.env"
    compose_env.write_text(
        "GH_BROKER_IMAGE=local/n3w-mosquitto:2.1.2-3184566d\n"
        "GH_MANAGER_IMAGE=local/greenhouse-manager:fresh-1cae18039eee\n"
        "GH_HOMEASSISTANT_IMAGE=local/n3w-homeassistant:2026.10.4-5881590f\n",
        encoding="utf-8",
    )
    compose_file = tmp_path / "docker-compose.fresh.yml"
    compose_file.write_text(
        'services:\n  broker:\n    image: "${GH_BROKER_IMAGE:?GH_BROKER_IMAGE required}"\n',
        encoding="utf-8",
    )
    mosquitto_conf = tmp_path / "mosquitto.conf"
    mosquitto_conf.write_text("allow_anonymous false\n", encoding="utf-8")

    broker_data = tmp_path / "n3wfc4-broker"
    broker_data.mkdir(mode=0o700)
    (broker_data / "dynamic-security.json").write_text(
        json.dumps({"clients": [{"username": "ha", "roles": []}], "roles": [], "groups": []}),
        encoding="utf-8",
    )
    (broker_data / "mosquitto.db").write_bytes(b"db-bytes")

    tls_ca = tmp_path / "ca.pem"
    tls_srv = tmp_path / "server.pem"
    tls_key = tmp_path / "server.key"
    tls_ca.write_text("CA", encoding="utf-8")
    tls_srv.write_text("SRV", encoding="utf-8")
    tls_key.write_text("KEY", encoding="utf-8")

    live_pyz = tmp_path / "ha-recovery.pyz"
    live_pyz.write_bytes(b"r8v13-live-pyz")

    state_root = tmp_path / "state"
    state_root.mkdir()
    (state_root / "homeassistant-usb-upgrade.json").write_text(
        json.dumps({"schema": "ha/1", "status": "COMMITTED", "phase": "U13A_COMMITTED"}),
        encoding="utf-8",
    )

    # Match owner to current test UID/GID so non-root test can verify clean PASS path
    monkeypatch.setattr(mod, "BROKER_OWNER_EXPECTED", (os.getuid(), os.getgid()))

    paths = mod.RemotePaths(
        host_ed25519_pub=host_pub,
        compose_env=compose_env,
        compose_file=compose_file,
        candidate_compose=tmp_path / "missing-candidate.yml",
        mosquitto_conf=mosquitto_conf,
        broker_data_dir=broker_data,
        cert_lifecycle_lock=tmp_path / "cert.lock",
        tls_ca=tls_ca,
        tls_server_cert=tls_srv,
        tls_server_key=tls_key,
        live_pyz=live_pyz,
        updater_state_root=state_root,
        broker_dropin_activation=tmp_path / "missing-broker-dropin.conf",
        broker_dropin_cert=tmp_path / "missing-cert-dropin.conf",
        ha_dropin_services=tmp_path / "missing-ha-dropin.conf",
    )

    fp_value = mod.EXPECTED_HOST_ED25519_FINGERPRINT

    def fake_run(argv: Any, **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        cmd = list(argv)
        if cmd[0] == "ssh-keygen":
            return subprocess.CompletedProcess(
                cmd, 0, stdout=f"256 {fp_value} root@armbian (ED25519)\n".encode(), stderr=b""
            )
        if cmd[:2] == ["docker", "ps"]:
            service = next(x.rsplit("=", 1)[1] for x in cmd if "service=" in x)
            cid = f"cid-{service}"
            return subprocess.CompletedProcess(cmd, 0, stdout=f"{cid}\n".encode(), stderr=b"")
        if cmd[:2] == ["docker", "inspect"]:
            cid = cmd[2]
            ref = {
                "cid-broker": "local/n3w-mosquitto:2.1.2-3184566d",
                "cid-manager": "local/greenhouse-manager:fresh-1cae18039eee",
                "cid-homeassistant": "local/n3w-homeassistant:2026.10.4-5881590f",
            }[cid]
            doc = [
                {
                    "Name": f"/{cid}",
                    "Image": "sha256:" + "1" * 64,
                    "Config": {"Image": ref},
                    "State": {"Status": "running"},
                    "RestartCount": 0,
                }
            ]
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(doc).encode(), stderr=b"")
        if cmd[:3] == ["docker", "image", "inspect"]:
            doc = [{"Id": "sha256:" + "1" * 64, "Os": "linux", "Architecture": "arm64", "Size": 15000000}]
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(doc).encode(), stderr=b"")
        if cmd[:3] == ["docker", "image", "ls"]:
            return subprocess.CompletedProcess(
                cmd,
                0,
                stdout=b"local/n3w-mosquitto:2.1.2-3184566d\t111111111111\t15MB\n",
                stderr=b"",
            )
        if cmd[:3] == ["docker", "volume", "ls"]:
            return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")
        if cmd[0] == "systemctl":
            action, unit = cmd[1], cmd[2]
            if unit == "n3wfc4-broker-certificate-lifecycle.service" and action == "is-active":
                return subprocess.CompletedProcess(cmd, 3, stdout=b"inactive\n", stderr=b"")
            return subprocess.CompletedProcess(
                cmd, 0, stdout=(b"active\n" if action == "is-active" else b"enabled\n"), stderr=b""
            )
        if cmd[0] == "iptables":
            return subprocess.CompletedProcess(
                cmd, 0, stdout=b"-N N3WFC4-BROKER-INGRESS\n-A N3WFC4-BROKER-INGRESS -j DROP\n", stderr=b""
            )
        if cmd[0] == "ss":
            out = (
                "tcp LISTEN 0 100 127.0.0.1:1883 0.0.0.0:*\n"
                "tcp LISTEN 0 100 0.0.0.0:8883 0.0.0.0:*\n"
                "tcp LISTEN 0 128 0.0.0.0:47110 0.0.0.0:*\n"
                "udp UNCONN 0 0 0.0.0.0:47111 0.0.0.0:*\n"
            )
            return subprocess.CompletedProcess(cmd, 0, stdout=out.encode(), stderr=b"")
        if cmd[0] == "openssl":
            if cmd[1] == "verify":
                return subprocess.CompletedProcess(cmd, 0, stdout=b"server.pem: OK\n", stderr=b"")
            return subprocess.CompletedProcess(cmd, 0, stdout=b"notAfter=Dec 31 00:00:00 2027 GMT\n", stderr=b"")
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(mod, "run_cmd", fake_run)

    rc = mod.run_remote_preflight(paths=paths, require_root=False)
    assert rc == 0
    out = capsys.readouterr().out
    assert "T1_MUTATION=false" in out
    assert "RESULT=BOTA07_SPARE_T1_READONLY_PREFLIGHT_PASS" in out
    assert "ha_recovery_pyz_needs_bota06_upgrade" in out
    assert "broker_activation_dropin_not_installed" in out
    assert "broker_cert_lifecycle_dropin_not_installed" in out

    # Verify fail-closed on fingerprint drift
    fp_value = "SHA256:WRONG_FINGERPRINT"
    with pytest.raises(mod.GateError, match="host_ed25519_fingerprint_drift"):
        mod.run_remote_preflight(paths=paths, require_root=False)


def test_parse_upstream_image_ref_handles_hub_and_mirrors() -> None:
    mod = _load_module()
    assert mod.parse_upstream_image_ref("eclipse-mosquitto:2.1.4-alpine") == (
        "registry-1.docker.io",
        "library/eclipse-mosquitto",
        "2.1.4-alpine",
    )
    assert mod.parse_upstream_image_ref(
        "m.daocloud.io/docker.io/library/eclipse-mosquitto:2.1.4-alpine"
    ) == (
        "m.daocloud.io",
        "docker.io/library/eclipse-mosquitto",
        "2.1.4-alpine",
    )


def test_build_docker_save_archive_passes_kf106_and_real_docker_load(
    tmp_path: Path,
) -> None:
    import io
    import shutil
    import tarfile

    from n3w_t1_portable_image_identity import (
        parse_image_archive,
        parse_verified_load_archive,
        verify_runtime_document,
    )

    mod = _load_module()

    layer_buf = io.BytesIO()
    with tarfile.open(fileobj=layer_buf, mode="w", format=tarfile.GNU_FORMAT) as tf:
        for name, data in (
            ("usr/lib/mosquitto_dynamic_security.so", b"ELF-mock-dynsec"),
            ("etc/passwd", b"root:x:0:0:root:/root:/bin/sh\nmosquitto:x:1883:1883:mosquitto:/var/empty:/sbin/nologin\n"),
        ):
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            info.mode = 0o644
            info.mtime = 0
            tf.addfile(info, io.BytesIO(data))
    raw_layer = layer_buf.getvalue()
    diff_id = "sha256:" + hashlib.sha256(raw_layer).hexdigest()

    config_doc = {
        "architecture": "arm64",
        "os": "linux",
        "created": "2026-11-17T00:00:00Z",
        "config": {
            "Env": ["PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "VERSION=2.1.4"],
            "Entrypoint": ["/docker-entrypoint.sh"],
            "Cmd": ["/usr/sbin/mosquitto", "-c", "/mosquitto/config/mosquitto.conf"],
        },
        "rootfs": {"type": "layers", "diff_ids": [diff_id]},
    }
    config_bytes = json.dumps(config_doc, sort_keys=True, separators=(",", ":")).encode("utf-8")

    checks = mod.verify_mosquitto_oci_contents(config_doc, [raw_layer], expected_version="2.1.4")
    assert checks["dynsec_plugin_present"] is True
    assert checks["mosquitto_passwd_entry"] == "mosquitto:1883:1883"

    tar_path = tmp_path / "broker-2.1.4-test.tar"
    target_ref = "local/n3w-mosquitto:2.1.4-deadbeef"
    mod.build_docker_save_archive(
        output_tar=tar_path,
        target_image_ref=target_ref,
        config_bytes=config_bytes,
        config_doc=config_doc,
        raw_layers=[raw_layer],
    )

    archive_sha = mod.sha256_file(tar_path)
    archive_size = tar_path.stat().st_size
    identity = parse_image_archive(
        tar_path,
        expected_archive_sha256=archive_sha,
        expected_archive_size_bytes=archive_size,
        expected_tag=target_ref,
        platform_os="linux",
        platform_architecture="arm64",
    )
    assert identity.representation == "docker-save"
    with tar_path.open("rb") as stream:
        parse_verified_load_archive(
            stream,
            archive_sha256=archive_sha,
            archive_size_bytes=archive_size,
            expected_tag=target_ref,
        )

    # Also prove real Docker daemon accepts `docker load -i` and passes KF-106 runtime verify
    if shutil.which("docker") is not None:
        info_res = subprocess.run(
            ("docker", "info"), capture_output=True, check=False, timeout=15
        )
        if info_res.returncode == 0:
            try:
                load_res = subprocess.run(
                    ("docker", "load", "-i", str(tar_path)),
                    capture_output=True,
                    check=True,
                    timeout=60,
                )
                assert target_ref.encode() in (load_res.stdout + load_res.stderr)
                inspect_res = subprocess.run(
                    ("docker", "image", "inspect", target_ref),
                    capture_output=True,
                    check=True,
                    timeout=30,
                )
                runtime_doc = json.loads(inspect_res.stdout)[0]
                verdict = verify_runtime_document(identity, runtime_doc)
                assert verdict.status == "VERIFIED"
            finally:
                subprocess.run(
                    ("docker", "rmi", "-f", target_ref),
                    capture_output=True,
                    check=False,
                    timeout=30,
                )

