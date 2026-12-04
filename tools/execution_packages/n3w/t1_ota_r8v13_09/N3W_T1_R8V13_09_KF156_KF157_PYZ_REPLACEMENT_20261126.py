#!/usr/bin/env python3
"""Controlled spare-T1 read-only rebind and ha-recovery.pyz replacement for KF-156 + KF-157.

Strictly bound to chrenguo-stack/HomeAssistant_Anti and post-U13B spare T1 state
(healthy exact 2026.10.0-0c73235a, terminal transaction B c6f8f9a0... U13B_ROLLED_BACK).
Never touches chrenguo-stack/HomeAssistant, never edits or replays any transaction,
never restarts application containers, and never reboots the host.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

APPROVAL_ENV = "N3W_T1_R8V13_09_KF156_KF157_PYZ_REPLACE_APPROVED"
SSH_TARGET_ENV = "N3W_T1_SSH_TARGET"
ALLOWED_REPO_SLUG = "chrenguo-stack/HomeAssistant_Anti"

BASE_SOURCE_HEAD = "ead4b5d4c687da8b7ebd3ce7656567e9337bc9bd"
CANDIDATE_SOURCE_HEAD = "b5dafbd4c28e3647a52e9af4b9f3142ea57cb6a5"
EXPECTED_CANDIDATE_MANIFEST_SHA256 = (
    "e38775f551a018b1ba4966e590684b75ac5348707a115927c1b359666df9f164"
)
EXPECTED_OLD_PYZ_SHA256 = (
    "507b23c92fcd853fa06340c713e247da28bcce5c572e466bae8ba3bcff029bd0"
)
EXPECTED_NEW_PYZ_SHA256 = (
    "0357cdd27139aad8fbb768d59e69ae5b6ec45cacc2a0b7603ff0c7a3140c28c3"
)
EXPECTED_NEW_PYZ_SIZE = 509236

EXPECTED_HOST_ED25519_FINGERPRINT = (
    "SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE"
)
EXPECTED_TX_B_ID = (
    "c6f8f9a04f04215a894cb47f0c07f87e125c35e841394de006e3bbee56cc10fb"
)
EXPECTED_TX_B_FILE_SHA256 = (
    "ab3ae24fbc830676cd17df09795f7c1ba23eeced25ba1f73fea291290e7cbb5b"
)
EXPECTED_HA_REF = "local/n3w-homeassistant:2026.10.0-0c73235a"
EXPECTED_HA_ID = (
    "sha256:c261fa53f30508951833492ba2a19af6cfbb6aa8f2806b531d8f5c6599265306"
)
EXPECTED_TARGET_ABSENT_REF = "local/n3w-homeassistant:2026.10.4-5881590f"
EXPECTED_MANAGER_REF = "local/greenhouse-manager:fresh-1cae18039eee"
EXPECTED_BROKER_REF = "local/n3w-mosquitto:2.1.2-3184566d"
EXPECTED_USB_UUID = "b72ac2fc-79a0-4fb8-888e-f35b0114f959"

LIVE_PYZ = Path("/opt/n3w-t1-core-updater/ha-recovery.pyz")
TX_FILE = Path("/var/lib/n3w-t1-core-updater/homeassistant-usb-upgrade.json")
HOST_ED25519_PUB = Path("/etc/ssh/ssh_host_ed25519_key.pub")
STAGE_DIR = Path("/tmp/n3w-r8v13-09-kf156-kf157-pyz-replacement-20261126")
CANDIDATE_FILE = STAGE_DIR / "new-ha-recovery.pyz"

PACKAGE_SCHEMA = "gh.n3w-t1-ha-recovery-install/1"
PACKAGE_ARCHIVE = "ha-recovery.pyz"
PACKAGE_MODULES = (
    "n3w_t1_core_stack_release",
    "n3w_t1_core_updater_common",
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
PACKAGE_DESTINATIONS = {
    "ha-recovery.pyz": "opt/n3w-t1-core-updater/ha-recovery.pyz",
    "n3w-t1-ha-recovery-startup.service": "etc/systemd/system/n3w-t1-ha-recovery-startup.service",
    "n3w-t1-ha-recovery-retry.service": "etc/systemd/system/n3w-t1-ha-recovery-retry.service",
    "n3w-t1-ha-recovery-retry.timer": "etc/systemd/system/n3w-t1-ha-recovery-retry.timer",
    "n3w-t1-ha-ota-ipc.socket": "etc/systemd/system/n3w-t1-ha-ota-ipc.socket",
    "n3w-t1-ha-ota-ipc.service": "etc/systemd/system/n3w-t1-ha-ota-ipc.service",
    "ota-ha-recovery.conf": "etc/systemd/system/n3wfc4-services-activation.service.d/ota-ha-recovery.conf",
    "ha-ota-candidate.compose.yml": "opt/n3w-t1-core-updater/ha-ota-candidate.compose.yml",
    "ha-ota-monitoring.configuration.yaml": "opt/n3w-t1-core-updater/ha-ota-monitoring.configuration.yaml",
    "ha-ota-monitoring.py": "opt/n3w-t1-core-updater/n3w_ota_monitoring/__init__.py",
    "ha-ota-monitoring.manifest.json": "opt/n3w-t1-core-updater/n3w_ota_monitoring/manifest.json",
}
MONITORING_CONFIGURATION = b"\nn3w_ota_monitoring:\n  system_id: !env_var GH_SYSTEM_ID\n"

UPDATER_UNITS = {
    "timer": "n3w-t1-ha-recovery-retry.timer",
    "retry": "n3w-t1-ha-recovery-retry.service",
    "socket": "n3w-t1-ha-ota-ipc.socket",
    "ipc": "n3w-t1-ha-ota-ipc.service",
}
APP_UNITS = (
    "n3wfc4-services-activation.service",
    "n3wfc4-broker-activation.service",
)
SSH_OPTIONS = (
    "-o",
    "StrictHostKeyChecking=yes",
    "-o",
    "ConnectTimeout=15",
    "-o",
    "ServerAliveInterval=30",
)


class GateError(RuntimeError):
    """Fail-closed gate error."""


@dataclass(frozen=True)
class RemotePaths:
    root: Path = Path("/")
    live_pyz: Path = LIVE_PYZ
    tx_file: Path = TX_FILE
    host_ed25519_pub: Path = HOST_ED25519_PUB
    stage_dir: Path = STAGE_DIR

    @property
    def candidate_file(self) -> Path:
        return self.stage_dir / "new-ha-recovery.pyz"

    @property
    def backup_file(self) -> Path:
        return self.stage_dir / "old-ha-recovery.pyz"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def run_cmd(
    argv: tuple[str, ...] | list[str],
    *,
    check: bool = True,
    input_bytes: bytes | None = None,
    timeout: int = 180,
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        argv,
        check=check,
        input=input_bytes,
        capture_output=True,
        timeout=timeout,
    )


def require_authorized_repo(repo: Path) -> str:
    result = run_cmd(("git", "-C", str(repo), "remote", "get-url", "origin"))
    remote_url = result.stdout.decode("utf-8", "replace").strip()
    normalized = remote_url[:-4] if remote_url.endswith(".git") else remote_url
    if not normalized.endswith(ALLOWED_REPO_SLUG):
        raise GateError(f"unauthorized_repository_origin:{remote_url}")
    return remote_url


def _build_candidate_compose(base: bytes) -> bytes:
    prefix, manager_header, rest = base.decode().partition("\n  manager:\n")
    manager, ha_header, suffix = rest.partition("\n  homeassistant:\n")
    environment = "    environment:\n"
    volumes = "    volumes:\n"
    ipc_parent = "/run/n3w/t1-ota"
    if (
        not manager_header
        or not ha_header
        or manager.count(environment) != 1
        or manager.count(volumes) != 1
        or "GH_N3W_T1_OTA_" in manager
        or ipc_parent in manager
    ):
        raise GateError("ha_recovery_candidate_compose_template_drift")
    settings = {
        "GH_N3W_T1_OTA_ENABLED": "true",
        "GH_N3W_T1_OTA_INSTALLED_VERSION": (
            "${GH_N3W_T1_OTA_INSTALLED_VERSION:?HA predecessor version required}"
        ),
        "GH_N3W_T1_OTA_MANIFEST_PATH": "/run/n3w/t1-ota/approved-homeassistant.json",
        "GH_N3W_T1_OTA_SOCKET_PATH": "/run/n3w/t1-ota/ha-ota.sock",
    }
    manager = manager.replace(
        environment,
        environment
        + "".join(f'      {key}: "{value}"\n' for key, value in settings.items()),
    )
    manager = manager.replace(
        volumes,
        volumes
        + (
            "      - type: bind\n"
            f"        source: {ipc_parent}\n"
            f"        target: {ipc_parent}\n"
            "        read_only: true\n"
            "        bind:\n"
            "          create_host_path: false\n"
        ),
    )
    active_ha_config = (
        "/opt/HomeAssistant/infra/n3w-t1/production/homeassistant-configuration.yaml"
    )
    ha_config_target = "/config/configuration.yaml"
    monitoring_dest = "/opt/n3w-t1-core-updater/n3w_ota_monitoring"
    monitoring_target = "/config/custom_components/n3w_ota_monitoring"
    config = (
        f"        source: {active_ha_config}\n"
        f"        target: {ha_config_target}\n"
        "        read_only: true\n"
    )
    if (
        suffix.count(volumes) != 1
        or suffix.count(config) != 1
        or environment in suffix
        or monitoring_target in suffix
    ):
        raise GateError("ha_recovery_candidate_ha_template_drift")
    suffix = suffix.replace(
        volumes,
        (
            "    environment:\n"
            '      GH_SYSTEM_ID: "${GH_SYSTEM_ID:?GH_SYSTEM_ID required}"\n'
            "    volumes:\n"
            "      - type: bind\n"
            f"        source: {monitoring_dest}\n"
            f"        target: {monitoring_target}\n"
            "        read_only: true\n"
            "        bind:\n"
            "          create_host_path: false\n"
        ),
    )
    suffix = suffix.replace(
        config,
        (
            "        source: /opt/n3w-t1-core-updater/ha-ota-monitoring.configuration.yaml\n"
            f"        target: {ha_config_target}\n"
            "        read_only: true\n"
            "        bind:\n"
            "          create_host_path: false\n"
        ),
    )
    return (prefix + manager_header + manager + ha_header + suffix).encode()


def _build_package_stdlib(repo: Path, source_head: str, destination: Path) -> str:
    """Build recovery package using Python 3.9+ stdlib only (byte-identical to deploy.build)."""

    def git_show(rel_path: str) -> bytes:
        return run_cmd(
            ("git", "-C", str(repo), "show", f"{source_head}:{rel_path}"),
            timeout=60,
        ).stdout

    modules = {f"{name}.py": git_show(f"tools/{name}.py") for name in PACKAGE_MODULES}
    modules["__main__.py"] = (
        b"from n3w_t1_core_updater_ha_recovery_deploy import bundle_main\n"
        b"raise SystemExit(bundle_main())\n"
    )
    unit_source = "infra/n3w-t1/systemd"
    units = (
        "n3w-t1-ha-recovery-startup.service",
        "n3w-t1-ha-recovery-retry.timer",
        "n3w-t1-ha-ota-ipc.socket",
        "n3w-t1-ha-recovery-retry.service",
        "n3w-t1-ha-ota-ipc.service",
    )
    payload: dict[str, bytes] = {
        unit: git_show(f"{unit_source}/{unit}") for unit in units
    }
    payload["ota-ha-recovery.conf"] = git_show(
        f"{unit_source}/n3wfc4-services-activation.service.d/ota-ha-recovery.conf"
    )
    payload["ha-ota-candidate.compose.yml"] = _build_candidate_compose(
        git_show("infra/n3w-t1/production/docker-compose.fresh.yml")
    )
    base_config = git_show("infra/n3w-t1/production/homeassistant-configuration.yaml")
    if not base_config.endswith(b"\n") or b"n3w_ota_monitoring" in base_config:
        raise GateError("ha_recovery_candidate_ha_config_template_drift")
    payload["ha-ota-monitoring.configuration.yaml"] = (
        base_config + MONITORING_CONFIGURATION
    )
    mon_src = "infra/n3w-t1/homeassistant/custom_components/n3w_ota_monitoring"
    payload["ha-ota-monitoring.py"] = git_show(f"{mon_src}/__init__.py")
    payload["ha-ota-monitoring.manifest.json"] = git_show(f"{mon_src}/manifest.json")

    destination.mkdir(mode=0o700, parents=True)
    with zipfile.ZipFile(destination / PACKAGE_ARCHIVE, "w") as archive:
        for name, content in sorted(modules.items()):
            archive.writestr(zipfile.ZipInfo(name), content)
    for name, content in payload.items():
        (destination / name).write_bytes(content)

    files = {
        name: sha256_file(destination / name) for name in PACKAGE_DESTINATIONS
    }
    manifest = (
        json.dumps(
            {"schema": PACKAGE_SCHEMA, "source_head": source_head, "files": files},
            sort_keys=True,
            indent=2,
        ).encode()
        + b"\n"
    )
    (destination / "manifest.json").write_bytes(manifest)
    return sha256_bytes(manifest)


def build_and_verify_candidate_delta(
    repo: Path,
    work_dir: Path,
) -> tuple[Path, dict[str, str]]:
    """Build base and candidate packages locally and prove only ha-recovery.pyz differs."""
    require_authorized_repo(repo)
    base_dir = work_dir / "base"
    cand_dir = work_dir / "candidate"
    _build_package_stdlib(repo, BASE_SOURCE_HEAD, base_dir)
    manifest_digest = _build_package_stdlib(repo, CANDIDATE_SOURCE_HEAD, cand_dir)
    if manifest_digest != EXPECTED_CANDIDATE_MANIFEST_SHA256:
        raise GateError(f"candidate_manifest_digest_drift:{manifest_digest}")

    base_pyz = base_dir / PACKAGE_ARCHIVE
    cand_pyz = cand_dir / PACKAGE_ARCHIVE
    if sha256_file(base_pyz) != EXPECTED_OLD_PYZ_SHA256:
        raise GateError("base_pyz_digest_drift")
    if sha256_file(cand_pyz) != EXPECTED_NEW_PYZ_SHA256:
        raise GateError("candidate_pyz_digest_drift")
    if cand_pyz.stat().st_size != EXPECTED_NEW_PYZ_SIZE:
        raise GateError("candidate_pyz_size_drift")

    expected_non_pyz: dict[str, str] = {}
    changed: list[str] = []
    for name, rel_dest in sorted(PACKAGE_DESTINATIONS.items()):
        base_sha = sha256_file(base_dir / name)
        cand_sha = sha256_file(cand_dir / name)
        if base_sha != cand_sha:
            changed.append(name)
        else:
            expected_non_pyz[rel_dest] = cand_sha
    if changed != [PACKAGE_ARCHIVE] or len(expected_non_pyz) != 10:
        raise GateError(f"non_pyz_payload_drift:{changed}")

    return cand_pyz, expected_non_pyz


def atomic_publish(source: Path, destination: Path) -> None:
    fd, raw_temp = tempfile.mkstemp(
        prefix=".ha-recovery.pyz.kf156-kf157.",
        dir=destination.parent,
    )
    temporary = Path(raw_temp)
    try:
        with os.fdopen(fd, "wb") as output, source.open("rb") as incoming:
            os.fchmod(output.fileno(), 0o644)
            shutil.copyfileobj(incoming, output, length=1024 * 1024)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, destination)
        dir_fd = os.open(destination.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    finally:
        temporary.unlink(missing_ok=True)


def _systemd_state(unit: str) -> str:
    result = run_cmd(("systemctl", "is-active", unit), check=False, timeout=30)
    return result.stdout.decode("utf-8", "replace").strip()


def _verify_host_fingerprint(paths: RemotePaths) -> str:
    if not paths.host_ed25519_pub.is_file():
        raise GateError("host_ed25519_pub_missing")
    result = run_cmd(
        ("ssh-keygen", "-lf", str(paths.host_ed25519_pub)),
        timeout=30,
    )
    tokens = result.stdout.decode("utf-8", "replace").strip().split()
    if len(tokens) < 2 or tokens[1] != EXPECTED_HOST_ED25519_FINGERPRINT:
        raise GateError("host_ed25519_fingerprint_drift")
    return tokens[1]


def _verify_non_pyz_payloads(
    paths: RemotePaths,
    expected_non_pyz: dict[str, str],
) -> None:
    if len(expected_non_pyz) != 10:
        raise GateError("expected_non_pyz_count_invalid")
    for rel_dest, expected_sha in sorted(expected_non_pyz.items()):
        target = paths.root / rel_dest
        if not target.is_file() or target.is_symlink():
            raise GateError(f"installed_non_pyz_missing:{rel_dest}")
        if sha256_file(target) != expected_sha:
            raise GateError(f"installed_non_pyz_drift:{rel_dest}")


def _verify_tx_with_pyz(pyz: Path, tx_file: Path) -> None:
    validator = (
        "import json, sys; "
        "sys.path.insert(0, sys.argv[1]); "
        "from n3w_t1_core_updater_ha_usb_state import validate_transaction_document; "
        "validate_transaction_document(json.load(open(sys.argv[2], encoding='utf-8')))"
    )
    run_cmd((sys.executable, "-I", "-c", validator, str(pyz), str(tx_file)), timeout=60)


def _verify_terminal_tx_b(
    paths: RemotePaths,
    pyz: Path,
) -> dict[str, Any]:
    if not paths.tx_file.is_file() or paths.tx_file.is_symlink():
        raise GateError("transaction_file_missing")
    if sha256_file(paths.tx_file) != EXPECTED_TX_B_FILE_SHA256:
        raise GateError("transaction_file_sha256_drift")
    document = json.loads(paths.tx_file.read_text(encoding="utf-8"))
    expected_fields: dict[str, Any] = {
        "transaction_id_sha256": EXPECTED_TX_B_ID,
        "status": "ROLLED_BACK",
        "phase": "U13B_ROLLED_BACK",
        "failure_code": None,
        "recovery_required": False,
        "authorization_claimed": True,
        "authorization_consumed": True,
        "usb_filesystem_uuid": EXPECTED_USB_UUID,
    }
    for key, expected in expected_fields.items():
        if document.get(key) != expected:
            raise GateError(f"terminal_tx_b_field_drift:{key}")
    _verify_tx_with_pyz(pyz, paths.tx_file)
    return document


def _verify_containers_and_usb() -> dict[str, str]:
    expected_containers = {
        "n3wfc4-homeassistant-1": (EXPECTED_HA_REF, EXPECTED_HA_ID),
        "n3wfc4-manager-1": (EXPECTED_MANAGER_REF, None),
        "n3wfc4-broker-1": (EXPECTED_BROKER_REF, None),
    }
    for container, (expected_ref, expected_id) in expected_containers.items():
        result = run_cmd(
            (
                "docker",
                "inspect",
                container,
                "--format",
                "{{.State.Status}}|{{.Config.Image}}|{{.Image}}",
            ),
            timeout=30,
        )
        raw = result.stdout.decode("utf-8", "replace").strip()
        parts = raw.split("|")
        if len(parts) != 3:
            raise GateError(f"container_inspect_invalid:{container}")
        status, image_ref, image_id = parts
        if status != "running" or image_ref != expected_ref:
            raise GateError(f"container_state_drift:{container}")
        if expected_id is not None and image_id != expected_id:
            raise GateError(f"container_image_id_drift:{container}")

    target_probe = run_cmd(
        ("docker", "image", "inspect", EXPECTED_TARGET_ABSENT_REF),
        check=False,
        timeout=30,
    )
    if target_probe.returncode == 0:
        raise GateError("target_2026_10_4_unexpectedly_present")

    mount_raw = (
        run_cmd(
            (
                "findmnt",
                "--list",
                "--noheadings",
                "--source",
                f"UUID={EXPECTED_USB_UUID}",
                "--output",
                "TARGET,FSTYPE,OPTIONS",
            ),
            timeout=30,
        )
        .stdout.decode("utf-8", "replace")
        .strip()
    )
    mount_parts = mount_raw.split(maxsplit=2)
    if (
        len(mount_parts) != 3
        or mount_parts[1] != "ext4"
        or "rw" not in mount_parts[2].split(",")
    ):
        raise GateError("bound_usb_mount_drift")
    return {"usb_mount_target": mount_parts[0], "usb_fstype": mount_parts[1]}


def _verify_unit_prestates() -> dict[str, str]:
    for unit in APP_UNITS:
        if _systemd_state(unit) != "active":
            raise GateError(f"application_unit_not_active:{unit}")
    states = {name: _systemd_state(unit) for name, unit in UPDATER_UNITS.items()}
    if states["timer"] != "active" or states["socket"] != "active":
        raise GateError("updater_control_plane_not_active")
    if states["retry"] not in {"inactive", "failed"}:
        raise GateError(f"updater_retry_service_busy:{states['retry']}")
    return states


def _restore_updater_units(states: dict[str, str]) -> None:
    if states["socket"] in {"active", "activating"}:
        run_cmd(("systemctl", "start", UPDATER_UNITS["socket"]), timeout=60)
    if states["ipc"] in {"active", "activating"}:
        run_cmd(("systemctl", "start", UPDATER_UNITS["ipc"]), timeout=60)
    if states["timer"] in {"active", "activating"}:
        run_cmd(("systemctl", "start", UPDATER_UNITS["timer"]), timeout=60)


def run_remote_readonly_rebind(
    expected_non_pyz: dict[str, str],
    *,
    paths: RemotePaths = RemotePaths(),
    require_root: bool = True,
) -> int:
    if require_root and os.geteuid() != 0:
        raise GateError("root_required")
    fingerprint = _verify_host_fingerprint(paths)
    if not paths.live_pyz.is_file() or paths.live_pyz.is_symlink():
        raise GateError("live_pyz_missing")
    live_sha = sha256_file(paths.live_pyz)
    if live_sha != EXPECTED_OLD_PYZ_SHA256:
        raise GateError(f"live_pyz_digest_drift:{live_sha}")
    _verify_non_pyz_payloads(paths, expected_non_pyz)
    _verify_terminal_tx_b(paths, paths.live_pyz)
    usb_info = _verify_containers_and_usb()
    states = _verify_unit_prestates()

    print(f"HOST_ED25519_FINGERPRINT={fingerprint}")
    print(f"LIVE_RECOVERY_PYZ_SHA256={live_sha}")
    print(f"CANDIDATE_RECOVERY_PYZ_SHA256={EXPECTED_NEW_PYZ_SHA256}")
    print("TEN_NON_PYZ_INSTALLED_EXACT=true")
    print(f"TERMINAL_TRANSACTION_B_ID={EXPECTED_TX_B_ID}")
    print(f"TERMINAL_TRANSACTION_B_FILE_SHA256={EXPECTED_TX_B_FILE_SHA256}")
    print("TERMINAL_TRANSACTION_B_PHASE=U13B_ROLLED_BACK")
    print("CONTAINERS_RUNNING_EXACT=true")
    print("TARGET_2026_10_4_PRESENT=false")
    print(f"BOUND_USB_MOUNT={usb_info['usb_mount_target']}")
    print(f"UPDATER_TIMER_STATE={states['timer']}")
    print(f"UPDATER_RETRY_STATE={states['retry']}")
    print(f"UPDATER_SOCKET_STATE={states['socket']}")
    print("T1_MUTATION=false")
    print("RESULT=R8V13_09_KF156_KF157_PYZ_READONLY_REBIND_PASS")
    return 0


def run_remote_replace(
    expected_non_pyz: dict[str, str],
    *,
    paths: RemotePaths = RemotePaths(),
    require_root: bool = True,
) -> int:
    if require_root and os.geteuid() != 0:
        raise GateError("root_required")
    fingerprint = _verify_host_fingerprint(paths)

    stage_stat = paths.stage_dir.lstat()
    if (
        not stat.S_ISDIR(stage_stat.st_mode)
        or (require_root and stage_stat.st_uid != 0)
        or (stage_stat.st_mode & 0o077)
    ):
        raise GateError("stage_directory_invalid")
    cand_stat = paths.candidate_file.lstat()
    if (
        not stat.S_ISREG(cand_stat.st_mode)
        or (require_root and cand_stat.st_uid != 0)
        or cand_stat.st_size != EXPECTED_NEW_PYZ_SIZE
    ):
        raise GateError("candidate_file_invalid")
    if sha256_file(paths.candidate_file) != EXPECTED_NEW_PYZ_SHA256:
        raise GateError("candidate_pyz_digest_drift")
    if sha256_file(paths.live_pyz) != EXPECTED_OLD_PYZ_SHA256:
        raise GateError("live_pyz_digest_drift")

    _verify_non_pyz_payloads(paths, expected_non_pyz)
    _verify_terminal_tx_b(paths, paths.live_pyz)
    _verify_containers_and_usb()
    states = _verify_unit_prestates()

    published = False
    quiesced = False
    try:
        for key in ("timer", "retry", "socket", "ipc"):
            run_cmd(("systemctl", "stop", UPDATER_UNITS[key]), check=False, timeout=60)
        quiesced = True
        if _systemd_state(UPDATER_UNITS["timer"]) != "inactive":
            raise GateError("updater_timer_quiesce_failed")
        if _systemd_state(UPDATER_UNITS["socket"]) not in {"inactive", "failed"}:
            raise GateError("updater_socket_quiesce_failed")

        if (
            sha256_file(paths.live_pyz) != EXPECTED_OLD_PYZ_SHA256
            or sha256_file(paths.tx_file) != EXPECTED_TX_B_FILE_SHA256
        ):
            raise GateError("premutation_recheck_drift")

        shutil.copyfile(paths.live_pyz, paths.backup_file)
        os.chmod(paths.backup_file, 0o600)
        if sha256_file(paths.backup_file) != EXPECTED_OLD_PYZ_SHA256:
            raise GateError("backup_pyz_digest_drift")

        atomic_publish(paths.candidate_file, paths.live_pyz)
        published = True
        if sha256_file(paths.live_pyz) != EXPECTED_NEW_PYZ_SHA256:
            raise GateError("new_pyz_readback_drift")

        run_cmd((sys.executable, "-I", str(paths.live_pyz), "--help"), timeout=60)
        guard = run_cmd(
            (sys.executable, "-I", str(paths.live_pyz), "--check-application-start"),
            check=False,
            timeout=60,
        )
        if guard.returncode != 0:
            raise GateError(f"new_pyz_boot_guard_failed:{guard.returncode}")
        _verify_non_pyz_payloads(paths, expected_non_pyz)
        _verify_terminal_tx_b(paths, paths.live_pyz)
        _verify_containers_and_usb()

        _restore_updater_units(states)
        quiesced = False
        if (
            _systemd_state(UPDATER_UNITS["timer"]) != "active"
            or _systemd_state(UPDATER_UNITS["socket"]) != "active"
        ):
            raise GateError("updater_control_plane_restore_failed")
    except Exception:
        if published and paths.backup_file.is_file():
            for key in ("timer", "retry", "socket", "ipc"):
                run_cmd(
                    ("systemctl", "stop", UPDATER_UNITS[key]),
                    check=False,
                    timeout=60,
                )
            atomic_publish(paths.backup_file, paths.live_pyz)
            if sha256_file(paths.live_pyz) == EXPECTED_OLD_PYZ_SHA256:
                print("PYZ_ROLLBACK=PASS")
            else:
                print("PYZ_ROLLBACK=FAIL")
        if quiesced or published:
            try:
                _restore_updater_units(states)
            except (OSError, subprocess.SubprocessError):
                print("CONTROL_PLANE_RESTORE=FAIL")
        print("RESULT=R8V13_09_KF156_KF157_PYZ_REPLACEMENT_STOP")
        raise

    shutil.rmtree(paths.stage_dir, ignore_errors=True)
    print(f"HOST_ED25519_FINGERPRINT={fingerprint}")
    print(f"OLD_RECOVERY_PYZ_SHA256={EXPECTED_OLD_PYZ_SHA256}")
    print(f"LIVE_RECOVERY_PYZ_SHA256={EXPECTED_NEW_PYZ_SHA256}")
    print(f"LIVE_RECOVERY_PYZ_SIZE={EXPECTED_NEW_PYZ_SIZE}")
    print("TEN_NON_PYZ_INSTALLED_EXACT=true")
    print(f"TERMINAL_TRANSACTION_B_FILE_SHA256={EXPECTED_TX_B_FILE_SHA256}")
    print("BOOT_GUARD_CHECK=PASS")
    print("CONTAINERS_UNTOUCHED=true")
    print("TARGET_2026_10_4_PRESENT=false")
    print("HOST_REBOOT=false")
    print("TRANSACTION_B_REPLAY=false")
    print("RESULT=R8V13_09_KF156_KF157_PYZ_REPLACEMENT_PASS")
    return 0


def _ssh_opts_with_control(control_path: str) -> tuple[str, ...]:
    return (
        *SSH_OPTIONS,
        "-o",
        f"ControlPath={control_path}",
        "-o",
        "ControlMaster=no",
        "-o",
        "BatchMode=yes",
    )


def _ssh_exec_self(
    ssh_target: str,
    ssh_opts: tuple[str, ...],
    remote_mode: str,
    config: dict[str, Any],
) -> int:
    script_bytes = Path(__file__).read_bytes()
    payload_b64 = base64.urlsafe_b64encode(
        json.dumps(config, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).decode("ascii")
    remote_cmd = (
        f"/usr/bin/python3 - --remote-mode {remote_mode} --config-b64 {payload_b64}"
    )
    command = ("ssh", *ssh_opts, ssh_target, remote_cmd)
    sys.stdout.flush()
    result = subprocess.run(command, input=script_bytes, check=False, timeout=300)
    return result.returncode


def _ssh_stream_file(
    ssh_target: str,
    ssh_opts: tuple[str, ...],
    local_path: Path,
    remote_path: Path,
) -> None:
    remote_cmd = f"umask 077 && cat > {remote_path} && chmod 600 {remote_path}"
    with local_path.open("rb") as stream:
        result = subprocess.run(
            ("ssh", *ssh_opts, ssh_target, remote_cmd),
            stdin=stream,
            check=False,
            timeout=180,
        )
    if result.returncode != 0:
        raise GateError(f"ssh_stream_upload_failed:{remote_path}:{result.returncode}")


def run_local_driver(mode: str, repo: Path) -> int:
    if mode == "replace" and os.environ.get(APPROVAL_ENV) != "YES":
        raise GateError(f"explicit_approval_required:{APPROVAL_ENV}=YES")
    ssh_target = os.environ.get(SSH_TARGET_ENV, "").strip()
    if not ssh_target:
        raise GateError(f"ssh_target_required:{SSH_TARGET_ENV}")

    with tempfile.TemporaryDirectory(prefix="n3w-kf156-pyz-") as raw_tmp:
        work_dir = Path(raw_tmp)
        cand_pyz, expected_non_pyz = build_and_verify_candidate_delta(
            repo,
            work_dir,
        )
        print(f"LOCAL_CANDIDATE_PYZ_SHA256={EXPECTED_NEW_PYZ_SHA256}")
        print(f"LOCAL_CANDIDATE_MANIFEST_SHA256={EXPECTED_CANDIDATE_MANIFEST_SHA256}")
        print("LOCAL_DELTA_VERIFIED=ha-recovery.pyz_only", flush=True)

        ctl_path = str(work_dir / "ssh.ctl")
        ssh_opts = _ssh_opts_with_control(ctl_path)
        master_started = False
        try:
            master = subprocess.run(
                ("ssh", *SSH_OPTIONS, "-MNf", "-S", ctl_path, ssh_target),
                check=False,
                timeout=120,
            )
            if master.returncode != 0:
                raise GateError(f"ssh_control_master_failed:{master.returncode}")
            master_started = True

            if mode == "readonly-rebind":
                return _ssh_exec_self(
                    ssh_target,
                    ssh_opts,
                    "readonly-rebind",
                    {"expected_non_pyz": expected_non_pyz},
                )

            subprocess.run(
                (
                    "ssh",
                    *ssh_opts,
                    ssh_target,
                    f"rm -rf {STAGE_DIR} && install -d -m 700 {STAGE_DIR}",
                ),
                check=True,
                timeout=120,
            )
            _ssh_stream_file(ssh_target, ssh_opts, cand_pyz, CANDIDATE_FILE)
            return _ssh_exec_self(
                ssh_target,
                ssh_opts,
                "replace",
                {"expected_non_pyz": expected_non_pyz},
            )
        finally:
            if master_started:
                subprocess.run(
                    ("ssh", "-S", ctl_path, "-O", "exit", ssh_target),
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=30,
                )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "R8V13-09 KF-156 + KF-157 controlled single-file ha-recovery.pyz replacement"
        )
    )
    parser.add_argument(
        "--mode",
        choices=("readonly-rebind", "replace"),
        default="readonly-rebind",
    )
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path(__file__).resolve().parents[4]
        if len(Path(__file__).resolve().parents) >= 5
        else Path.cwd(),
    )
    parser.add_argument(
        "--remote-mode",
        choices=("readonly-rebind", "replace"),
        default=None,
    )
    parser.add_argument("--config-b64", default="")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.remote_mode is not None:
            config = (
                json.loads(base64.urlsafe_b64decode(args.config_b64.encode("ascii")))
                if args.config_b64
                else {}
            )
            if args.remote_mode == "readonly-rebind":
                return run_remote_readonly_rebind(config["expected_non_pyz"])
            return run_remote_replace(config["expected_non_pyz"])
        return run_local_driver(args.mode, args.repo)
    except GateError as error:
        print(f"GATE_STOP={error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
