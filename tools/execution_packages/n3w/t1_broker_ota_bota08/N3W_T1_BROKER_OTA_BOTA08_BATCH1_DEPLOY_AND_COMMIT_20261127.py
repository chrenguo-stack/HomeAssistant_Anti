#!/usr/bin/env python3
"""Controlled BOTA-08 Batch 1 live executor for spare T1 Broker OTA V1.3.

Requires explicit user authorization for spare T1 writes.
Strictly bound to chrenguo-stack/HomeAssistant_Anti and spare T1 Ed25519 fingerprint.

Sequence:
  1. Local Mac driver verifies repository origin, builds deterministic ha-recovery.pyz
     from converged source head 62788902... (SHA256 b56361c8..., 623,104 bytes),
     verifies the 2 Broker systemd drop-ins, frozen broker-2.1.4.json, and local
     broker-2.1.4-arm64.tar (27,893,760 bytes, SHA256 e20fd5e3...).
  2. Streams staged files into /var/lib/n3w-t1-core-updater/bota08-staging/ (0700)
     over SSH and verifies every SHA256 on spare T1.
  3. On spare T1:
     a) Atomically replaces /opt/n3w-t1-core-updater/ha-recovery.pyz (a9339b21... ->
        b56361c8...), installs the 2 Broker systemd drop-ins, runs daemon-reload,
        and verifies boot-guard/cert-lifecycle/application-start checks (auto-rolling
        back deploy files on any error).
     b) Runs live BrokerOtaEngine.prepare() (B1->B3, zero service stop, dynamic /
        capacity admission, legacy_static captured) and BrokerOtaEngine.install()
        (B4->B5 backup -> B6 atomic legacy_static->dynamic convergence -> B7 start ->
        B8 V1.3 §6 positive/negative TLS/MQTT5/DynSec/loopback/ingress/0-volume
        acceptance -> B10A_COMMITTED).
     c) Proves terminal non-replay (advance_or_recover -> NO_PENDING_RECOVERY),
        post-commit HA/Manager live convergence on Mosquitto 2.1.4-5d96ab48, zero
        orphan Docker volumes, unchanged DynSec semantic digest, and unchanged
        homeassistant-usb-upgrade.json.

Local Mac driver uses Python 3.9+ stdlib only.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SSH_TARGET_ENV = "N3W_T1_SSH_TARGET"
SSH_CONTROL_PATH_ENV = "N3W_T1_SSH_CONTROL_PATH"
ALLOWED_REPO_SLUG = "chrenguo-stack/HomeAssistant_Anti"

CANDIDATE_SOURCE_HEAD = "626f6c80a650ba58f96d69a510a03090df7ae8d8"
EXPECTED_CANDIDATE_PYZ_SHA256 = (
    "6d49417ee2917cfc17c85ef3032e1ae4dfbd17e2d95751bead970bb4fca94686"
)
EXPECTED_CANDIDATE_PYZ_SIZE = 623157
EXPECTED_CANDIDATE_MANIFEST_SHA256 = (
    "211ed2299b2b909404b214ddd1577d93a391ecd01ac6105fd46ab7ff7797f655"
)
EXPECTED_PRE_KF160_PYZ_SHA256 = (
    "b56361c8d441ffd0a4e3aa8274b15c9e64defba415613f65f5b723dca1e11d03"
)
EXPECTED_R8V13_14_LIVE_PYZ_SHA256 = (
    "a9339b217b72d537d5895cc90c06fe0a8fe6f40476abf790ae5e174cbe1c8e15"
)
EXPECTED_HA_TX_FILE_SHA256 = (
    "f99faf6ddf1858649ed52cb5b9a940a691001487fe4b56681cd5b02daa2ba2ba"
)
EXPECTED_HOST_ED25519_FINGERPRINT = (
    "SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE"
)

DROPIN_ACTIVATION_REL = (
    "infra/n3w-t1/systemd/n3wfc4-broker-activation.service.d/ota-broker-recovery.conf"
)
DROPIN_CERT_REL = (
    "infra/n3w-t1/systemd/n3wfc4-broker-certificate-lifecycle.service.d/ota-broker-recovery.conf"
)
EXPECTED_DROPIN_ACTIVATION_SHA256 = (
    "505345c5749906919542df4746c19a4c74f3ba6ddd9ace91e53ce32ca299bfdc"
)
EXPECTED_DROPIN_CERT_SHA256 = (
    "a2b1c31276986d1bfb6f46e6e016663cf95fdf7ad30558c5444f53d187954e20"
)

TARGET_MANIFEST_REL = "infra/n3w-t1/upgrades/broker-2.1.4.json"
EXPECTED_TARGET_MANIFEST_SHA256 = (
    "74cefdd3008e9fea0829ef191ad4d483d12a0704e1018ce57ccfb8ab36d5e481"
)
EXPECTED_TARGET_TAR_SHA256 = (
    "e20fd5e3abbc9715d82a8f5d3821e746d71ef1b530e3b146053423e8bb133a8c"
)
EXPECTED_TARGET_TAR_SIZE = 27893760
EXPECTED_PREDECESSOR_REF = "local/n3w-mosquitto:2.1.2-3184566d"
EXPECTED_TARGET_REF = "local/n3w-mosquitto:2.1.4-5d96ab48"
EXPECTED_DYNSEC_SEMANTIC_SHA256 = (
    "4dcb256a88dadbed7b0fefe2d98ee1c0c649dda450a0b107df8a977e401f709d"
)

DEFAULT_AUTH_ID = "N3W_T1_CORE_UPDATER_BOTA08_BATCH1_COMMIT_20261127"
REQUIRED_CONFIRMATION = "T1_CORE_UPDATER_APPLY"
AUTH_ID_RE = re.compile(r"^N3W_T1_CORE_UPDATER_[A-Za-z0-9_-]{1,160}$")

STAGING_DIR = Path("/var/lib/n3w-t1-core-updater/bota08-staging")
LIVE_PYZ = Path("/opt/n3w-t1-core-updater/ha-recovery.pyz")
DROPIN_ACTIVATION_DEST = Path(
    "/etc/systemd/system/n3wfc4-broker-activation.service.d/ota-broker-recovery.conf"
)
DROPIN_CERT_DEST = Path(
    "/etc/systemd/system/n3wfc4-broker-certificate-lifecycle.service.d/ota-broker-recovery.conf"
)
UPDATER_STATE_ROOT = Path("/var/lib/n3w-t1-core-updater")
HOST_ED25519_PUB = Path("/etc/ssh/ssh_host_ed25519_key.pub")

SSH_OPTIONS = (
    "-o",
    "StrictHostKeyChecking=yes",
    "-o",
    "ConnectTimeout=15",
)


class GateError(RuntimeError):
    """Fail-closed gate error."""


@dataclass(frozen=True)
class RemotePaths:
    staging_dir: Path = STAGING_DIR
    live_pyz: Path = LIVE_PYZ
    dropin_activation: Path = DROPIN_ACTIVATION_DEST
    dropin_cert: Path = DROPIN_CERT_DEST
    state_root: Path = UPDATER_STATE_ROOT
    host_ed25519_pub: Path = HOST_ED25519_PUB


def _ssh_options() -> tuple[str, ...]:
    control_path = os.environ.get(SSH_CONTROL_PATH_ENV, "").strip()
    if control_path:
        return (
            *SSH_OPTIONS,
            "-o",
            f"ControlPath={control_path}",
            "-o",
            "ControlMaster=auto",
        )
    return SSH_OPTIONS


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise GateError(f"file_invalid:{path}")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def run_cmd(
    argv: tuple[str, ...] | list[str],
    *,
    check: bool = True,
    timeout: int = 120,
    input_bytes: bytes | None = None,
) -> subprocess.CompletedProcess[bytes]:
    result = subprocess.run(
        argv,
        input=input_bytes,
        stdin=None if input_bytes is not None else subprocess.DEVNULL,
        check=False,
        capture_output=True,
        timeout=timeout,
    )
    if check and result.returncode != 0:
        detail = (result.stderr or result.stdout).decode("utf-8", "replace").strip()
        raise GateError(f"command_failed:{argv[0]}:{detail[:240]}")
    return result


def require_authorized_repo(repo: Path) -> str:
    result = run_cmd(("git", "-C", str(repo), "remote", "get-url", "origin"), timeout=30)
    remote_url = result.stdout.decode("utf-8", "replace").strip()
    normalized = remote_url.removesuffix(".git")
    if not normalized.endswith(ALLOWED_REPO_SLUG):
        raise GateError(f"unauthorized_repository_origin:{remote_url}")
    return remote_url


def _atomic_write_file(path: Path, payload: bytes, *, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(tmp_path, mode)
        os.replace(tmp_path, path)
        dir_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    finally:
        tmp_path.unlink(missing_ok=True)


def build_local_staged_bundle(
    repo: Path,
    target_tar: Path,
) -> dict[str, bytes]:
    """Verify & assemble exact local payloads to stream to spare T1."""
    require_authorized_repo(repo)
    if target_tar.is_symlink() or not target_tar.is_file():
        raise GateError(f"target_tar_missing:{target_tar}")
    tar_size = target_tar.stat().st_size
    tar_sha = sha256_file(target_tar)
    if tar_size != EXPECTED_TARGET_TAR_SIZE or tar_sha != EXPECTED_TARGET_TAR_SHA256:
        raise GateError(
            f"target_tar_mismatch:size={tar_size}:sha={tar_sha}"
        )

    manifest_bytes = run_cmd(
        ("git", "-C", str(repo), "show", f"{CANDIDATE_SOURCE_HEAD}:{TARGET_MANIFEST_REL}"),
        timeout=30,
    ).stdout
    if sha256_bytes(manifest_bytes) != EXPECTED_TARGET_MANIFEST_SHA256:
        raise GateError("target_manifest_sha256_drift")

    dropin_act_bytes = run_cmd(
        ("git", "-C", str(repo), "show", f"{CANDIDATE_SOURCE_HEAD}:{DROPIN_ACTIVATION_REL}"),
        timeout=30,
    ).stdout
    if sha256_bytes(dropin_act_bytes) != EXPECTED_DROPIN_ACTIVATION_SHA256:
        raise GateError("dropin_activation_sha256_drift")

    dropin_cert_bytes = run_cmd(
        ("git", "-C", str(repo), "show", f"{CANDIDATE_SOURCE_HEAD}:{DROPIN_CERT_REL}"),
        timeout=30,
    ).stdout
    if sha256_bytes(dropin_cert_bytes) != EXPECTED_DROPIN_CERT_SHA256:
        raise GateError("dropin_cert_sha256_drift")

    pyz_modules = (
        "n3w_t1_core_stack_release",
        "n3w_t1_core_updater_a1_policy",
        "n3w_t1_core_updater_broker",
        "n3w_t1_core_updater_broker_acceptance",
        "n3w_t1_core_updater_broker_backup",
        "n3w_t1_core_updater_broker_state",
        "n3w_t1_core_updater_common",
        "n3w_t1_core_updater_components",
        "n3w_t1_core_updater_ha_acceptance",
        "n3w_t1_core_updater_ha_backup",
        "n3w_t1_core_updater_ha_data_evidence",
        "n3w_t1_core_updater_ha_ipc",
        "n3w_t1_core_updater_ha_monitoring_evidence",
        "n3w_t1_core_updater_ha_mounted_media",
        "n3w_t1_core_updater_ha_recovery",
        "n3w_t1_core_updater_ha_recovery_deploy",
        "n3w_t1_core_updater_ha_recovery_startup",
        "n3w_t1_core_updater_ha_usb",
        "n3w_t1_core_updater_ha_usb_media",
        "n3w_t1_core_updater_ha_usb_state",
        "n3w_t1_core_updater_host",
        "n3w_t1_core_updater_signed_release",
        "n3w_t1_core_updater_v2_common",
        "n3w_t1_core_updater_v2_state",
        "n3w_t1_portable_image_identity",
    )
    modules = {
        f"{name}.py": run_cmd(
            ("git", "-C", str(repo), "show", f"{CANDIDATE_SOURCE_HEAD}:tools/{name}.py"),
            timeout=30,
        ).stdout
        for name in pyz_modules
    }
    modules["__main__.py"] = (
        b"from n3w_t1_core_updater_ha_recovery_deploy import bundle_main\n"
        b"raise SystemExit(bundle_main())\n"
    )
    pyz_buf = io.BytesIO()
    with zipfile.ZipFile(pyz_buf, "w") as archive:
        for name, content in sorted(modules.items()):
            archive.writestr(zipfile.ZipInfo(name), content)
    pyz_bytes = pyz_buf.getvalue()
    if (
        len(pyz_bytes) != EXPECTED_CANDIDATE_PYZ_SIZE
        or sha256_bytes(pyz_bytes) != EXPECTED_CANDIDATE_PYZ_SHA256
    ):
        raise GateError(
            f"candidate_pyz_digest_drift:size={len(pyz_bytes)}:sha={sha256_bytes(pyz_bytes)}"
        )

    return {
        "ha-recovery.pyz": pyz_bytes,
        "ota-broker-activation.conf": dropin_act_bytes,
        "ota-broker-cert-lifecycle.conf": dropin_cert_bytes,
        "broker-2.1.4.json": manifest_bytes,
        "broker-2.1.4-arm64.tar": target_tar.read_bytes(),
    }


def _pack_staging_tar(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.GNU_FORMAT) as tf:
        for name, data in files.items():
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            info.mode = 0o600
            info.mtime = 0
            tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _verify_host_fingerprint(pub_path: Path) -> str:
    if not pub_path.is_file():
        raise GateError("host_ed25519_pub_missing")
    tokens = (
        run_cmd(("ssh-keygen", "-lf", str(pub_path)), timeout=30)
        .stdout.decode("utf-8", "replace")
        .strip()
        .split()
    )
    if len(tokens) < 2 or tokens[1] != EXPECTED_HOST_ED25519_FINGERPRINT:
        raise GateError("host_ed25519_fingerprint_drift")
    return tokens[1]


def deploy_control_plane_on_t1(paths: RemotePaths) -> dict[str, Any]:
    """Atomically replace ha-recovery.pyz and install 2 Broker drop-ins with rollback-on-error."""
    staged_pyz = paths.staging_dir / "ha-recovery.pyz"
    staged_act = paths.staging_dir / "ota-broker-activation.conf"
    staged_cert = paths.staging_dir / "ota-broker-cert-lifecycle.conf"

    if sha256_file(staged_pyz) != EXPECTED_CANDIDATE_PYZ_SHA256:
        raise GateError("staged_pyz_sha256_mismatch")
    if sha256_file(staged_act) != EXPECTED_DROPIN_ACTIVATION_SHA256:
        raise GateError("staged_dropin_activation_sha256_mismatch")
    if sha256_file(staged_cert) != EXPECTED_DROPIN_CERT_SHA256:
        raise GateError("staged_dropin_cert_sha256_mismatch")

    before_pyz_sha = sha256_file(paths.live_pyz)
    if before_pyz_sha not in {
        EXPECTED_R8V13_14_LIVE_PYZ_SHA256,
        EXPECTED_CANDIDATE_PYZ_SHA256,
    }:
        raise GateError(f"live_pyz_unexpected:{before_pyz_sha}")

    backup_pyz = paths.live_pyz.read_bytes()
    act_existed = paths.dropin_activation.exists()
    cert_existed = paths.dropin_cert.exists()
    backup_act = paths.dropin_activation.read_bytes() if act_existed else None
    backup_cert = paths.dropin_cert.read_bytes() if cert_existed else None

    run_cmd(("systemctl", "stop", "n3w-t1-ha-recovery-retry.timer"), timeout=30)
    run_cmd(
        ("systemctl", "stop", "n3w-t1-ha-recovery-retry.service"),
        check=False,
        timeout=30,
    )
    try:
        _atomic_write_file(paths.live_pyz, staged_pyz.read_bytes(), mode=0o644)
        _atomic_write_file(paths.dropin_activation, staged_act.read_bytes(), mode=0o644)
        _atomic_write_file(paths.dropin_cert, staged_cert.read_bytes(), mode=0o644)
        run_cmd(("systemctl", "daemon-reload"), timeout=60)

        for flag in (
            "--check-broker-start",
            "--check-broker-cert-lifecycle",
            "--check-application-start",
        ):
            res = run_cmd(
                ("/usr/bin/python3", "-I", str(paths.live_pyz), flag),
                check=False,
                timeout=30,
            )
            if res.returncode != 0:
                raise GateError(f"post_deploy_guard_check_failed:{flag}:rc={res.returncode}")

        after_pyz_sha = sha256_file(paths.live_pyz)
        if after_pyz_sha != EXPECTED_CANDIDATE_PYZ_SHA256:
            raise GateError("post_deploy_pyz_sha256_mismatch")
    except Exception as error:
        _atomic_write_file(paths.live_pyz, backup_pyz, mode=0o644)
        if act_existed and backup_act is not None:
            _atomic_write_file(paths.dropin_activation, backup_act, mode=0o644)
        else:
            paths.dropin_activation.unlink(missing_ok=True)
        if cert_existed and backup_cert is not None:
            _atomic_write_file(paths.dropin_cert, backup_cert, mode=0o644)
        else:
            paths.dropin_cert.unlink(missing_ok=True)
        run_cmd(("systemctl", "daemon-reload"), check=False, timeout=60)
        run_cmd(("systemctl", "start", "n3w-t1-ha-recovery-retry.timer"), check=False, timeout=30)
        raise GateError(f"deploy_rolled_back:{error}") from error

    run_cmd(("systemctl", "start", "n3w-t1-ha-recovery-retry.timer"), timeout=30)
    return {
        "pyz_before_sha256": before_pyz_sha,
        "pyz_after_sha256": EXPECTED_CANDIDATE_PYZ_SHA256,
        "dropin_activation_sha256": sha256_file(paths.dropin_activation),
        "dropin_cert_sha256": sha256_file(paths.dropin_cert),
        "guards_verified": True,
    }


def run_remote_batch1(
    *,
    authorization_id: str,
    confirmation: str,
    paths: RemotePaths = RemotePaths(),
    require_root: bool = True,
) -> int:
    if require_root and os.geteuid() != 0:
        raise GateError("root_required")
    if confirmation != REQUIRED_CONFIRMATION:
        raise GateError("confirmation_invalid")
    if AUTH_ID_RE.fullmatch(authorization_id) is None:
        raise GateError("authorization_id_invalid")

    fingerprint = _verify_host_fingerprint(paths.host_ed25519_pub)

    ha_tx_path = paths.state_root / "homeassistant-usb-upgrade.json"
    if sha256_file(ha_tx_path) != EXPECTED_HA_TX_FILE_SHA256:
        raise GateError("ha_tx_prestate_drift")

    broker_tx_path = paths.state_root / "broker-upgrade.json"
    if broker_tx_path.exists():
        raise GateError("broker_tx_already_exists_before_batch1")

    staged_manifest = paths.staging_dir / "broker-2.1.4.json"
    staged_tar = paths.staging_dir / "broker-2.1.4-arm64.tar"
    if sha256_file(staged_manifest) != EXPECTED_TARGET_MANIFEST_SHA256:
        raise GateError("staged_manifest_sha256_mismatch")
    if (
        staged_tar.stat().st_size != EXPECTED_TARGET_TAR_SIZE
        or sha256_file(staged_tar) != EXPECTED_TARGET_TAR_SHA256
    ):
        raise GateError("staged_tar_mismatch")

    deploy_evidence = deploy_control_plane_on_t1(paths)

    if str(paths.live_pyz) not in sys.path:
        sys.path.insert(0, str(paths.live_pyz))

    from n3w_t1_core_updater_a1_policy import LocalA1Policy
    from n3w_t1_core_updater_broker import BrokerOtaEngine
    from n3w_t1_core_updater_broker_backup import parse_dynsec_summary
    from n3w_t1_core_updater_broker_state import BrokerStateStore
    from n3w_t1_core_updater_host import LocalHost
    from n3w_t1_core_updater_v2_common import (
        A1_CLASSIFICATION_SHA256,
        ComponentTarget,
        UpgradeBaseline,
    )

    host = LocalHost()
    policy = LocalA1Policy()
    store = BrokerStateStore(paths.state_root)
    engine = BrokerOtaEngine(host=host, store=store, policy=policy)

    pre_snapshot = host.inspect_v2()
    pre_policy = policy.capture()
    if pre_snapshot["image_bindings"]["broker"] != EXPECTED_PREDECESSOR_REF:
        raise GateError(
            f"predecessor_broker_drift:{pre_snapshot['image_bindings']['broker']}"
        )
    pre_broker_mode = pre_snapshot["image_binding_modes"]["broker"]
    pre_broker_container_id = pre_snapshot["runtime"]["broker"]["container_id"]

    baseline = UpgradeBaseline(
        stack_images=pre_snapshot["image_bindings"],
        image_binding_modes=pre_snapshot["image_binding_modes"],
        platforms={
            name: pre_snapshot["runtime"][name]["platform"]
            for name in ("manager", "homeassistant", "broker")
        },
        runtime_contract_sha256={
            name: pre_snapshot["runtime"][name]["runtime_contract_sha256"]
            for name in ("manager", "homeassistant", "broker")
        },
        a1_hard_authority=policy.hard_authority(pre_policy),
        a1_classification_sha256=A1_CLASSIFICATION_SHA256,
    )
    target = ComponentTarget.load(staged_manifest)

    # Phase 1: prepare (B1 -> B3), zero service stop
    prep_result = engine.prepare(target, baseline, staged_tar)
    if prep_result.get("phase") != "B3_READY_TO_INSTALL" or prep_result.get("status") != "ACTIVE":
        raise GateError(
            f"prepare_unexpected:phase={prep_result.get('phase')}:status={prep_result.get('status')}:failure={prep_result.get('failure_code')}"
        )
    mid_snapshot = host.inspect_v2()
    if mid_snapshot["runtime"]["broker"]["container_id"] != pre_broker_container_id:
        raise GateError("prepare_restarted_broker_unexpectedly")

    # Phase 2: install (B4 -> B10A_COMMITTED)
    t0 = time.monotonic()
    install_result = engine.install(
        authorization_id=authorization_id,
        confirmation=confirmation,
    )
    install_elapsed_s = round(time.monotonic() - t0, 2)

    tx_doc = store.read()
    tx_file_sha = sha256_file(broker_tx_path) if broker_tx_path.is_file() else None

    if (
        install_result.get("phase") != "B10A_COMMITTED"
        or install_result.get("status") != "COMMITTED"
    ):
        report_fail = {
            "schema": "gh.n3w-t1-broker-ota-bota08-batch1/1",
            "host_ed25519_fingerprint": fingerprint,
            "deploy": deploy_evidence,
            "prepare": prep_result,
            "install": install_result,
            "install_elapsed_seconds": install_elapsed_s,
            "broker_tx_file_sha256": tx_file_sha,
            "last_acceptance_report": (tx_doc or {}).get("last_acceptance_report"),
            "result": "BOTA08_BATCH1_NOT_COMMITTED",
        }
        print(json.dumps(report_fail, indent=2, sort_keys=True))
        raise GateError(
            f"install_not_committed:phase={install_result.get('phase')}:failure={install_result.get('failure_code')}"
        )

    # Phase 3: Post-commit verification (non-replay, guards open, HA/Manager live reconnect, zero volumes)
    recover_noop = engine.advance_or_recover(pending_only=True)
    if recover_noop.get("status") != "NO_PENDING_RECOVERY":
        raise GateError(f"terminal_replay_violation:{recover_noop.get('status')}")

    for flag in (
        "--check-broker-start",
        "--check-broker-cert-lifecycle",
        "--check-application-start",
    ):
        res = run_cmd(
            ("/usr/bin/python3", "-I", str(paths.live_pyz), flag),
            check=False,
            timeout=30,
        )
        if res.returncode != 0:
            raise GateError(f"post_commit_guard_blocked:{flag}")

    # Allow Manager & HA ~1-5s to reconnect cleanly after client_id acceptance probe
    host.wait_services(timeout=60)
    post_snapshot = host.inspect_v2()
    post_volumes = list(host.docker_volume_names())
    post_dynsec = parse_dynsec_summary(Path("/var/lib/n3wfc4-broker/dynamic-security.json"))
    ha_tx_after_sha = sha256_file(ha_tx_path)

    if post_snapshot["image_bindings"]["broker"] != EXPECTED_TARGET_REF:
        raise GateError("post_commit_broker_binding_mismatch")
    if post_snapshot["image_binding_modes"]["broker"] != "dynamic":
        raise GateError("post_commit_broker_mode_not_dynamic")
    if post_snapshot["runtime"]["broker"]["image_ref"] != EXPECTED_TARGET_REF:
        raise GateError("post_commit_broker_runtime_mismatch")
    if post_volumes:
        raise GateError(f"post_commit_orphan_volumes:{post_volumes}")
    if post_dynsec["semantic_sha256"] != EXPECTED_DYNSEC_SEMANTIC_SHA256:
        raise GateError("post_commit_dynsec_semantic_drift")
    if ha_tx_after_sha != EXPECTED_HA_TX_FILE_SHA256:
        raise GateError("post_commit_ha_tx_drift")

    report = {
        "schema": "gh.n3w-t1-broker-ota-bota08-batch1/1",
        "host_ed25519_fingerprint": fingerprint,
        "candidate_source_head": CANDIDATE_SOURCE_HEAD,
        "deploy": deploy_evidence,
        "pre_broker_binding_mode": pre_broker_mode,
        "pre_broker_container_id": pre_broker_container_id,
        "prepare_result": prep_result,
        "install_result": install_result,
        "install_elapsed_seconds": install_elapsed_s,
        "transaction_id_sha256": (tx_doc or {}).get("transaction_id_sha256"),
        "broker_tx_file_sha256": tx_file_sha,
        "capacity_events": (tx_doc or {}).get("capacity_events"),
        "last_acceptance_report": (tx_doc or {}).get("last_acceptance_report"),
        "post_commit": {
            "broker_image_ref": post_snapshot["runtime"]["broker"]["image_ref"],
            "broker_image_id": post_snapshot["runtime"]["broker"]["image_id"],
            "broker_container_id": post_snapshot["runtime"]["broker"]["container_id"],
            "broker_binding_mode": post_snapshot["image_binding_modes"]["broker"],
            "manager_image_ref": post_snapshot["runtime"]["manager"]["image_ref"],
            "homeassistant_image_ref": post_snapshot["runtime"]["homeassistant"]["image_ref"],
            "mqtt_authenticated": post_snapshot["mqtt_authenticated"],
            "homeassistant_http_status": post_snapshot["homeassistant_http_status"],
            "docker_volumes": post_volumes,
            "dynsec_semantic_sha256": post_dynsec["semantic_sha256"],
            "recover_noop_status": recover_noop["status"],
            "ha_tx_unchanged": True,
        },
        "result": "BOTA08_BATCH1_DEPLOY_AND_COMMIT_PASS",
    }
    print(json.dumps(report, indent=2, sort_keys=True))
    print(f"HOST_ED25519_FINGERPRINT={fingerprint}")
    print(f"LIVE_RECOVERY_PYZ_SHA256={EXPECTED_CANDIDATE_PYZ_SHA256}")
    print(f"PRE_BROKER_BINDING_MODE={pre_broker_mode}")
    print(f"POST_BROKER_BINDING_MODE={post_snapshot['image_binding_modes']['broker']}")
    print(f"POST_BROKER_IMAGE_REF={post_snapshot['runtime']['broker']['image_ref']}")
    print(f"BROKER_TX_ID={(tx_doc or {}).get('transaction_id_sha256')}")
    print(f"BROKER_TX_FILE_SHA256={tx_file_sha}")
    print(f"POST_DOCKER_VOLUME_COUNT={len(post_volumes)}")
    print(f"POST_DYNSEC_SEMANTIC_SHA256={post_dynsec['semantic_sha256']}")
    print(f"INSTALL_ELAPSED_SECONDS={install_elapsed_s}")
    print("RESULT=BOTA08_BATCH1_DEPLOY_AND_COMMIT_PASS")
    return 0


def run_remote_resume_kf160(
    *,
    paths: RemotePaths = RemotePaths(),
    require_root: bool = True,
) -> int:
    """Replace ha-recovery.pyz with KF-160 fix (6d49417e...) and resume live B8 tx -> B10A_COMMITTED."""
    if require_root and os.geteuid() != 0:
        raise GateError("root_required")
    fingerprint = _verify_host_fingerprint(paths.host_ed25519_pub)

    ha_tx_path = paths.state_root / "homeassistant-usb-upgrade.json"
    if sha256_file(ha_tx_path) != EXPECTED_HA_TX_FILE_SHA256:
        raise GateError("ha_tx_prestate_drift")

    broker_tx_path = paths.state_root / "broker-upgrade.json"
    if not broker_tx_path.is_file() or broker_tx_path.is_symlink():
        raise GateError("broker_tx_missing_for_kf160_resume")
    pre_tx_sha = sha256_file(broker_tx_path)
    pre_tx_doc = json.loads(broker_tx_path.read_text(encoding="utf-8"))
    if (
        pre_tx_doc.get("phase") != "B8_TARGET_ACCEPTANCE"
        or pre_tx_doc.get("status") not in {"ACTIVE", "RECOVERING"}
        or pre_tx_doc.get("target_image") != EXPECTED_TARGET_REF
    ):
        raise GateError(
            f"broker_tx_prestate_unexpected:phase={pre_tx_doc.get('phase')}:status={pre_tx_doc.get('status')}"
        )

    staged_pyz = paths.staging_dir / "ha-recovery.pyz"
    if sha256_file(staged_pyz) != EXPECTED_CANDIDATE_PYZ_SHA256:
        raise GateError("staged_kf160_pyz_sha256_mismatch")

    before_pyz_sha = sha256_file(paths.live_pyz)
    if before_pyz_sha not in {
        EXPECTED_PRE_KF160_PYZ_SHA256,
        EXPECTED_CANDIDATE_PYZ_SHA256,
    }:
        raise GateError(f"live_pyz_unexpected_before_kf160:{before_pyz_sha}")

    # Stop retry timer while atomically replacing ha-recovery.pyz and invoking --resume-pending
    run_cmd(("systemctl", "stop", "n3w-t1-ha-recovery-retry.timer"), timeout=30)
    run_cmd(
        ("systemctl", "stop", "n3w-t1-ha-recovery-retry.service"),
        check=False,
        timeout=30,
    )
    backup_pyz = paths.live_pyz.read_bytes()
    try:
        _atomic_write_file(paths.live_pyz, staged_pyz.read_bytes(), mode=0o644)
        if sha256_file(paths.live_pyz) != EXPECTED_CANDIDATE_PYZ_SHA256:
            raise GateError("post_kf160_pyz_sha256_mismatch")
        if sha256_file(broker_tx_path) != pre_tx_sha:
            raise GateError("broker_tx_mutated_during_pyz_replace")
    except Exception as error:
        _atomic_write_file(paths.live_pyz, backup_pyz, mode=0o644)
        run_cmd(("systemctl", "start", "n3w-t1-ha-recovery-retry.timer"), check=False, timeout=30)
        raise GateError(f"kf160_pyz_replace_rolled_back:{error}") from error

    # Run the REAL product host-autonomous recovery entrypoint (--resume-pending)
    resume_proc = run_cmd(
        ("/usr/bin/python3", "-I", str(paths.live_pyz), "--resume-pending"),
        check=False,
        timeout=180,
    )
    resume_stdout = resume_proc.stdout.decode("utf-8", "replace").strip()
    resume_stderr = resume_proc.stderr.decode("utf-8", "replace").strip()

    # Re-arm retry timer regardless of outcome
    run_cmd(("systemctl", "start", "n3w-t1-ha-recovery-retry.timer"), timeout=30)

    if resume_proc.returncode != 0:
        raise GateError(
            f"kf160_resume_pending_failed:rc={resume_proc.returncode}:out={resume_stdout[:160]}:err={resume_stderr[:160]}"
        )

    post_tx_doc = json.loads(broker_tx_path.read_text(encoding="utf-8"))
    post_tx_sha = sha256_file(broker_tx_path)
    if (
        post_tx_doc.get("phase") != "B10A_COMMITTED"
        or post_tx_doc.get("status") != "COMMITTED"
        or post_tx_doc.get("recovery_required") is not False
    ):
        raise GateError(
            f"kf160_post_resume_not_committed:phase={post_tx_doc.get('phase')}:status={post_tx_doc.get('status')}"
        )

    # Verify second --resume-pending is terminal NO_PENDING_RECOVERY (silent rc=0)
    noop_proc = run_cmd(
        ("/usr/bin/python3", "-I", str(paths.live_pyz), "--resume-pending"),
        check=False,
        timeout=60,
    )
    if noop_proc.returncode != 0 or sha256_file(broker_tx_path) != post_tx_sha:
        raise GateError("kf160_terminal_non_replay_failed")

    # Verify all 3 systemd ExecCondition guards return 0 after terminal commit
    for flag in (
        "--check-broker-start",
        "--check-broker-cert-lifecycle",
        "--check-application-start",
    ):
        res = run_cmd(
            ("/usr/bin/python3", "-I", str(paths.live_pyz), flag),
            check=False,
            timeout=30,
        )
        if res.returncode != 0:
            raise GateError(f"post_commit_guard_blocked:{flag}")

    if str(paths.live_pyz) not in sys.path:
        sys.path.insert(0, str(paths.live_pyz))
    from n3w_t1_core_updater_broker_backup import parse_dynsec_summary
    from n3w_t1_core_updater_host import LocalHost

    host = LocalHost()
    host.wait_services(timeout=60)
    post_snapshot = host.inspect_v2()
    post_volumes = list(host.docker_volume_names())
    post_dynsec = parse_dynsec_summary(Path("/var/lib/n3wfc4-broker/dynamic-security.json"))
    ha_tx_after_sha = sha256_file(ha_tx_path)

    if post_snapshot["image_bindings"]["broker"] != EXPECTED_TARGET_REF:
        raise GateError("post_commit_broker_binding_mismatch")
    if post_snapshot["image_binding_modes"]["broker"] != "dynamic":
        raise GateError("post_commit_broker_mode_not_dynamic")
    if post_snapshot["runtime"]["broker"]["image_ref"] != EXPECTED_TARGET_REF:
        raise GateError("post_commit_broker_runtime_mismatch")
    if post_volumes:
        raise GateError(f"post_commit_orphan_volumes:{post_volumes}")
    expected_backup_dynsec_sha = (
        (post_tx_doc.get("broker_backup") or {})
        .get("dynsec_summary", {})
        .get("semantic_sha256")
    )
    if post_dynsec["semantic_sha256"] != expected_backup_dynsec_sha:
        raise GateError("post_commit_dynsec_semantic_drift")
    if ha_tx_after_sha != EXPECTED_HA_TX_FILE_SHA256:
        raise GateError("post_commit_ha_tx_drift")

    report = {
        "schema": "gh.n3w-t1-broker-ota-bota08-batch1-kf160-resume/1",
        "host_ed25519_fingerprint": fingerprint,
        "candidate_source_head": CANDIDATE_SOURCE_HEAD,
        "pyz_before_sha256": before_pyz_sha,
        "pyz_after_sha256": EXPECTED_CANDIDATE_PYZ_SHA256,
        "pre_resume_tx_phase": pre_tx_doc.get("phase"),
        "pre_resume_tx_file_sha256": pre_tx_sha,
        "resume_pending_stdout": resume_stdout,
        "transaction_id_sha256": post_tx_doc.get("transaction_id_sha256"),
        "broker_tx_file_sha256": post_tx_sha,
        "predecessor_binding_mode": post_tx_doc.get("predecessor_binding_mode"),
        "acceptance_attempts": post_tx_doc.get("acceptance_attempts"),
        "capacity_events": post_tx_doc.get("capacity_events"),
        "last_acceptance_report": post_tx_doc.get("last_acceptance_report"),
        "post_commit": {
            "broker_image_ref": post_snapshot["runtime"]["broker"]["image_ref"],
            "broker_image_id": post_snapshot["runtime"]["broker"]["image_id"],
            "broker_container_id": post_snapshot["runtime"]["broker"]["container_id"],
            "broker_binding_mode": post_snapshot["image_binding_modes"]["broker"],
            "manager_image_ref": post_snapshot["runtime"]["manager"]["image_ref"],
            "homeassistant_image_ref": post_snapshot["runtime"]["homeassistant"]["image_ref"],
            "mqtt_authenticated": post_snapshot["mqtt_authenticated"],
            "homeassistant_http_status": post_snapshot["homeassistant_http_status"],
            "docker_volumes": post_volumes,
            "dynsec_semantic_sha256": post_dynsec["semantic_sha256"],
            "terminal_non_replay_verified": True,
            "guards_all_zero": True,
            "ha_tx_unchanged": True,
        },
        "result": "BOTA08_BATCH1_KF160_RESUME_COMMIT_PASS",
    }
    print(json.dumps(report, indent=2, sort_keys=True))
    print(f"HOST_ED25519_FINGERPRINT={fingerprint}")
    print(f"LIVE_RECOVERY_PYZ_SHA256={EXPECTED_CANDIDATE_PYZ_SHA256}")
    print(f"PRE_BROKER_BINDING_MODE={post_tx_doc.get('predecessor_binding_mode')}")
    print(f"POST_BROKER_BINDING_MODE={post_snapshot['image_binding_modes']['broker']}")
    print(f"POST_BROKER_IMAGE_REF={post_snapshot['runtime']['broker']['image_ref']}")
    print(f"BROKER_TX_ID={post_tx_doc.get('transaction_id_sha256')}")
    print(f"BROKER_TX_FILE_SHA256={post_tx_sha}")
    print(f"POST_DOCKER_VOLUME_COUNT={len(post_volumes)}")
    print(f"POST_DYNSEC_SEMANTIC_SHA256={post_dynsec['semantic_sha256']}")
    print("RESULT=BOTA08_BATCH1_KF160_RESUME_COMMIT_PASS")
    return 0


def run_remote_capture_evidence(
    *,
    paths: RemotePaths = RemotePaths(),
    require_root: bool = True,
) -> int:
    """Strictly read-only capture of committed BOTA-08 Batch 1 physical evidence."""
    if require_root and os.geteuid() != 0:
        raise GateError("root_required")
    fingerprint = _verify_host_fingerprint(paths.host_ed25519_pub)
    live_pyz_sha = sha256_file(paths.live_pyz)
    if live_pyz_sha != EXPECTED_CANDIDATE_PYZ_SHA256:
        raise GateError(f"live_pyz_mismatch:{live_pyz_sha}")
    ha_tx_path = paths.state_root / "homeassistant-usb-upgrade.json"
    ha_tx_sha = sha256_file(ha_tx_path)
    if ha_tx_sha != EXPECTED_HA_TX_FILE_SHA256:
        raise GateError("ha_tx_drift")
    broker_tx_path = paths.state_root / "broker-upgrade.json"
    tx_sha = sha256_file(broker_tx_path)
    tx_doc = json.loads(broker_tx_path.read_text(encoding="utf-8"))
    if tx_doc.get("phase") != "B10A_COMMITTED" or tx_doc.get("status") != "COMMITTED":
        raise GateError(f"tx_not_committed:{tx_doc.get('phase')}:{tx_doc.get('status')}")

    if str(paths.live_pyz) not in sys.path:
        sys.path.insert(0, str(paths.live_pyz))
    from n3w_t1_core_updater_broker_backup import parse_dynsec_summary
    from n3w_t1_core_updater_host import LocalHost

    host = LocalHost()
    post_snapshot = host.inspect_v2()
    post_volumes = list(host.docker_volume_names())
    dynsec_path = Path("/var/lib/n3wfc4-broker/dynamic-security.json")
    post_dynsec = parse_dynsec_summary(dynsec_path)
    dynsec_file_sha = sha256_file(dynsec_path)
    backup_dynsec_sha = (
        (tx_doc.get("broker_backup") or {})
        .get("dynsec_summary", {})
        .get("semantic_sha256")
    )
    if post_dynsec["semantic_sha256"] != backup_dynsec_sha:
        raise GateError("dynsec_semantic_mismatch_vs_backup")
    if post_volumes:
        raise GateError(f"orphan_volumes:{post_volumes}")

    for flag in (
        "--check-broker-start",
        "--check-broker-cert-lifecycle",
        "--check-application-start",
    ):
        res = run_cmd(
            ("/usr/bin/python3", "-I", str(paths.live_pyz), flag),
            check=False,
            timeout=30,
        )
        if res.returncode != 0:
            raise GateError(f"guard_blocked:{flag}")

    report = {
        "schema": "gh.n3w-t1-broker-ota-bota08-batch1-evidence/1",
        "host_ed25519_fingerprint": fingerprint,
        "candidate_source_head": CANDIDATE_SOURCE_HEAD,
        "live_pyz_sha256": live_pyz_sha,
        "dropin_activation_sha256": sha256_file(paths.dropin_activation),
        "dropin_cert_sha256": sha256_file(paths.dropin_cert),
        "transaction_id_sha256": tx_doc.get("transaction_id_sha256"),
        "broker_tx_file_sha256": tx_sha,
        "phase": tx_doc.get("phase"),
        "status": tx_doc.get("status"),
        "recovery_required": tx_doc.get("recovery_required"),
        "predecessor_image": tx_doc.get("predecessor_image"),
        "predecessor_binding_mode": tx_doc.get("predecessor_binding_mode"),
        "target_image": tx_doc.get("target_image"),
        "target_runtime_image_id": tx_doc.get("target_runtime_image_id"),
        "acceptance_attempts": tx_doc.get("acceptance_attempts"),
        "capacity_events": tx_doc.get("capacity_events"),
        "broker_backup": tx_doc.get("broker_backup"),
        "last_acceptance_report": tx_doc.get("last_acceptance_report"),
        "post_commit": {
            "broker_image_ref": post_snapshot["runtime"]["broker"]["image_ref"],
            "broker_image_id": post_snapshot["runtime"]["broker"]["image_id"],
            "broker_container_id": post_snapshot["runtime"]["broker"]["container_id"],
            "broker_binding_mode": post_snapshot["image_binding_modes"]["broker"],
            "manager_image_ref": post_snapshot["runtime"]["manager"]["image_ref"],
            "homeassistant_image_ref": post_snapshot["runtime"]["homeassistant"]["image_ref"],
            "mqtt_authenticated": post_snapshot["mqtt_authenticated"],
            "homeassistant_http_status": post_snapshot["homeassistant_http_status"],
            "docker_volumes": post_volumes,
            "dynsec_file_sha256": dynsec_file_sha,
            "dynsec_semantic_sha256": post_dynsec["semantic_sha256"],
            "dynsec_matches_backup": True,
            "guards_all_zero": True,
            "ha_tx_sha256": ha_tx_sha,
        },
        "t1_mutation": False,
        "result": "BOTA08_BATCH1_COMMIT_EVIDENCE_PASS",
    }
    print(json.dumps(report, indent=2, sort_keys=True))
    print(f"BROKER_TX_ID={tx_doc.get('transaction_id_sha256')}")
    print(f"BROKER_TX_FILE_SHA256={tx_sha}")
    print(f"POST_BROKER_IMAGE_REF={post_snapshot['runtime']['broker']['image_ref']}")
    print(f"POST_BROKER_BINDING_MODE={post_snapshot['image_binding_modes']['broker']}")
    print(f"POST_DOCKER_VOLUME_COUNT={len(post_volumes)}")
    print(f"POST_DYNSEC_FILE_SHA256={dynsec_file_sha}")
    print(f"POST_DYNSEC_SEMANTIC_SHA256={post_dynsec['semantic_sha256']}")
    print("T1_MUTATION=false")
    print("RESULT=BOTA08_BATCH1_COMMIT_EVIDENCE_PASS")
    return 0


def _build_candidate_pyz_only(repo: Path) -> bytes:
    require_authorized_repo(repo)
    pyz_modules = (
        "n3w_t1_core_stack_release",
        "n3w_t1_core_updater_a1_policy",
        "n3w_t1_core_updater_broker",
        "n3w_t1_core_updater_broker_acceptance",
        "n3w_t1_core_updater_broker_backup",
        "n3w_t1_core_updater_broker_state",
        "n3w_t1_core_updater_common",
        "n3w_t1_core_updater_components",
        "n3w_t1_core_updater_ha_acceptance",
        "n3w_t1_core_updater_ha_backup",
        "n3w_t1_core_updater_ha_data_evidence",
        "n3w_t1_core_updater_ha_ipc",
        "n3w_t1_core_updater_ha_monitoring_evidence",
        "n3w_t1_core_updater_ha_mounted_media",
        "n3w_t1_core_updater_ha_recovery",
        "n3w_t1_core_updater_ha_recovery_deploy",
        "n3w_t1_core_updater_ha_recovery_startup",
        "n3w_t1_core_updater_ha_usb",
        "n3w_t1_core_updater_ha_usb_media",
        "n3w_t1_core_updater_ha_usb_state",
        "n3w_t1_core_updater_host",
        "n3w_t1_core_updater_signed_release",
        "n3w_t1_core_updater_v2_common",
        "n3w_t1_core_updater_v2_state",
        "n3w_t1_portable_image_identity",
    )
    modules = {
        f"{name}.py": run_cmd(
            ("git", "-C", str(repo), "show", f"{CANDIDATE_SOURCE_HEAD}:tools/{name}.py"),
            timeout=30,
        ).stdout
        for name in pyz_modules
    }
    modules["__main__.py"] = (
        b"from n3w_t1_core_updater_ha_recovery_deploy import bundle_main\n"
        b"raise SystemExit(bundle_main())\n"
    )
    pyz_buf = io.BytesIO()
    with zipfile.ZipFile(pyz_buf, "w") as archive:
        for name, content in sorted(modules.items()):
            archive.writestr(zipfile.ZipInfo(name), content)
    pyz_bytes = pyz_buf.getvalue()
    if (
        len(pyz_bytes) != EXPECTED_CANDIDATE_PYZ_SIZE
        or sha256_bytes(pyz_bytes) != EXPECTED_CANDIDATE_PYZ_SHA256
    ):
        raise GateError(
            f"candidate_pyz_digest_drift:size={len(pyz_bytes)}:sha={sha256_bytes(pyz_bytes)}"
        )
    return pyz_bytes


def run_local_resume_kf160(*, repo: Path) -> int:
    ssh_target = os.environ.get(SSH_TARGET_ENV, "").strip()
    if not ssh_target:
        raise GateError(f"ssh_target_required:{SSH_TARGET_ENV}")
    pyz_bytes = _build_candidate_pyz_only(repo)
    staging_tar_bytes = _pack_staging_tar({"ha-recovery.pyz": pyz_bytes})
    print(f"KF160_SOURCE_HEAD={CANDIDATE_SOURCE_HEAD}")
    print(f"KF160_PYZ_SHA256={EXPECTED_CANDIDATE_PYZ_SHA256}")
    print(f"STAGING_STREAM_BYTES={len(staging_tar_bytes)}", flush=True)

    stage_cmd = (
        f"mkdir -p -m 0700 {STAGING_DIR} && chmod 0700 {STAGING_DIR} && "
        f"tar -xf - -C {STAGING_DIR}"
    )
    run_cmd(
        ("ssh", *_ssh_options(), ssh_target, stage_cmd),
        input_bytes=staging_tar_bytes,
        timeout=120,
    )
    print("STAGING_TRANSFER=OK", flush=True)

    script_bytes = Path(__file__).read_bytes()
    sys.stdout.flush()
    result = subprocess.run(
        ("ssh", *_ssh_options(), ssh_target, "/usr/bin/python3 - --remote-resume-kf160"),
        input=script_bytes,
        check=False,
        timeout=300,
    )
    return result.returncode


def run_local_driver(
    *,
    repo: Path,
    target_tar: Path,
    authorization_id: str,
    confirmation: str,
) -> int:
    ssh_target = os.environ.get(SSH_TARGET_ENV, "").strip()
    if not ssh_target:
        raise GateError(f"ssh_target_required:{SSH_TARGET_ENV}")
    if confirmation != REQUIRED_CONFIRMATION:
        raise GateError("confirmation_invalid")
    if AUTH_ID_RE.fullmatch(authorization_id) is None:
        raise GateError("authorization_id_invalid")

    bundle = build_local_staged_bundle(repo, target_tar)
    staging_tar_bytes = _pack_staging_tar(bundle)
    print(f"CANDIDATE_SOURCE_HEAD={CANDIDATE_SOURCE_HEAD}")
    print(f"CANDIDATE_PYZ_SHA256={EXPECTED_CANDIDATE_PYZ_SHA256}")
    print(f"STAGING_STREAM_BYTES={len(staging_tar_bytes)}", flush=True)

    # Stream staged files into /var/lib/n3w-t1-core-updater/bota08-staging/
    stage_cmd = (
        f"mkdir -p -m 0700 {STAGING_DIR} && chmod 0700 {STAGING_DIR} && "
        f"tar -xf - -C {STAGING_DIR}"
    )
    run_cmd(
        ("ssh", *_ssh_options(), ssh_target, stage_cmd),
        input_bytes=staging_tar_bytes,
        timeout=240,
    )
    print("STAGING_TRANSFER=OK", flush=True)

    # Execute remote Batch 1 script via stdin
    script_bytes = Path(__file__).read_bytes()
    remote_cmd = (
        f"/usr/bin/python3 - --remote-batch1 "
        f"--authorization-id {authorization_id} "
        f"--confirmation {confirmation}"
    )
    sys.stdout.flush()
    result = subprocess.run(
        ("ssh", *_ssh_options(), ssh_target, remote_cmd),
        input=script_bytes,
        check=False,
        timeout=900,
    )
    return result.returncode


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="BOTA-08 Batch 1 controlled deploy + normal Broker 2.1.2->2.1.4 B10A commit"
    )
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path(__file__).resolve().parents[4]
        if len(Path(__file__).resolve().parents) >= 5
        else Path.cwd(),
    )
    parser.add_argument(
        "--target-tar",
        type=Path,
        default=Path("/tmp/broker-2.1.4-arm64.tar"),
    )
    parser.add_argument("--authorization-id", default=DEFAULT_AUTH_ID)
    parser.add_argument("--confirmation", default="")
    parser.add_argument("--remote-batch1", action="store_true")
    parser.add_argument("--resume-kf160", action="store_true")
    parser.add_argument("--remote-resume-kf160", action="store_true")
    parser.add_argument("--capture-evidence", action="store_true")
    parser.add_argument("--remote-capture-evidence", action="store_true")
    return parser.parse_args(argv)


def run_local_capture_evidence(*, repo: Path) -> int:
    require_authorized_repo(repo)
    ssh_target = os.environ.get(SSH_TARGET_ENV, "").strip()
    if not ssh_target:
        raise GateError(f"ssh_target_required:{SSH_TARGET_ENV}")
    script_bytes = Path(__file__).read_bytes()
    sys.stdout.flush()
    result = subprocess.run(
        ("ssh", *_ssh_options(), ssh_target, "/usr/bin/python3 - --remote-capture-evidence"),
        input=script_bytes,
        check=False,
        timeout=120,
    )
    return result.returncode


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.remote_batch1:
            return run_remote_batch1(
                authorization_id=args.authorization_id,
                confirmation=args.confirmation,
            )
        if args.remote_resume_kf160:
            return run_remote_resume_kf160()
        if args.remote_capture_evidence:
            return run_remote_capture_evidence()
        if args.resume_kf160:
            return run_local_resume_kf160(repo=args.repo)
        if args.capture_evidence:
            return run_local_capture_evidence(repo=args.repo)
        return run_local_driver(
            repo=args.repo,
            target_tar=args.target_tar,
            authorization_id=args.authorization_id,
            confirmation=args.confirmation,
        )
    except GateError as error:
        print(f"GATE_STOP={error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
