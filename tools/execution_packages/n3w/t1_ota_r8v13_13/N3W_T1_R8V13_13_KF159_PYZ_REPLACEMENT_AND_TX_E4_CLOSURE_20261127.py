#!/usr/bin/env python3
"""Controlled single-file KF-159 ha-recovery.pyz replacement and R8V13-13 Tx E4 (Boundary 3+4) closure.

Strictly bound to chrenguo-stack/HomeAssistant_Anti and live post-Reboot-#2 spare T1 state:
  - Live Tx E4: 6d0f36d1... (ACTIVE / U11_TARGET_INSTALLED_STARTED / recovery_required=True,
    file sha256 817bcf82..., host USB unmounted, .r8v13_13_precommit_canary present)
  - Base source head: ac2b183bc7fea636e5f65a2cd53d6d5971805e43 (ha-recovery.pyz 26afb32e...)
  - KF-159 source repair head: 8bf8a94c071a0db2f6f9f2c12d2f5100b3dadd85 (ha-recovery.pyz a9339b21...)
  - 10/10 non-pyz control-plane files byte-identical.

Sequence:
  1. Build base & candidate packages locally from git commits and prove only ha-recovery.pyz changed.
  2. Stream candidate ha-recovery.pyz to spare T1, verify exact post-Reboot-#2 Tx E4 state and
     POST_REBOOT_2_HOST_USB_MOUNTED=false, stop updater units, atomically replace ONLY
     /opt/n3w-t1-core-updater/ha-recovery.pyz (with automatic rollback on error), verify boot guard
     still blocks start (rc != 0) and Tx E4 file SHA256 unchanged, re-arm control plane.
  3. Keep host USB UNMOUNTED so product retry.service (PrivateMounts=yes) mounts USB ro,noload and
     autonomously proves KF-159 (verify_rollback_materials on ro mount) + Boundary 3 (boot takeover
     rollback) + Boundary 4 (secondary SIGKILL after PUBLISHED + preload + service start) -> durable
     U13B_ROLLED_BACK on exact healthy 2026.10.4-5881590f.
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
import time
import zipfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

APPROVAL_ENV = "N3W_T1_R8V13_13_KF159_PYZ_REPLACE_APPROVED"
SSH_TARGET_ENV = "N3W_T1_SSH_TARGET"
ALLOWED_REPO_SLUG = "chrenguo-stack/HomeAssistant_Anti"

BASE_SOURCE_HEAD = "ac2b183bc7fea636e5f65a2cd53d6d5971805e43"
CANDIDATE_SOURCE_HEAD = "8bf8a94c071a0db2f6f9f2c12d2f5100b3dadd85"
EXPECTED_CANDIDATE_MANIFEST_SHA256 = (
    "efd32c2bcbb7e817332a8dc620f8372a81b19da7e27fbc202f36e3bf8ec6e8a7"
)
EXPECTED_OLD_PYZ_SHA256 = (
    "26afb32ebc02d929818f2263d7b624f294c892692913f2de8cf732980911d3dd"
)
EXPECTED_NEW_PYZ_SHA256 = (
    "a9339b217b72d537d5895cc90c06fe0a8fe6f40476abf790ae5e174cbe1c8e15"
)
EXPECTED_NEW_PYZ_SIZE = 509280

EXPECTED_HOST_ED25519_FINGERPRINT = (
    "SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE"
)
EXPECTED_POST_REBOOT_2_BOOT_ID = "12f3f772-55b3-4f25-accc-3f6e7498914a"
EXPECTED_TX_E4_ID = (
    "6d0f36d1dfa8584477f2046bad5cb3ccf5458fea75b27da34a49c71e3758f102"
)
EXPECTED_TX_E4_PRE_PATCH_SHA256 = (
    "817bcf82999c79dc0f6952f19f43d1dffa274ad2b98755b680ed0fe88561f142"
)
EXPECTED_TX_E4_AUTH_SHA256 = (
    "5653f5b806de3fb8f0fb512e3d337d7a78bdef2fa82c726768608002ca2161cf"
)
EXPECTED_PRE_REBOOT_INODE = 92
EXPECTED_PRE_REBOOT_LAUNCH_SHA256 = (
    "f2e9a8c07afe2887ebfd31ef176a74040251ed592ea866ef083708b63e4e20a1"
)
EXPECTED_BASELINE_SAMPLE_E4: dict[str, Any] = {
    "history": {
        "at": 1795834976.3486009,
        "entity": "sun.sun",
        "sha256": "5c60c4f193a0008c0103d2e867d8762625f6f953c166c20eb0345badec278be9",
    },
    "pairing": {
        "node": "node_3c10dbcc1b71929fb50bd4d7acd3bb2d",
        "sha256": "740e3d4401b80f8e9b4ab548c37b9c185c613cdc7557245d241b38611e9b9f6e",
    },
}

EXPECTED_10_4_REF = "local/n3w-homeassistant:2026.10.4-5881590f"
EXPECTED_10_4_ID = (
    "sha256:31bc185bfa185ed3dddce2f5bab867eb7d4ae96302bfd8b7f839fb0a9d5b7365"
)
EXPECTED_10_0_REF = "local/n3w-homeassistant:2026.10.0-0c73235a"
EXPECTED_MANAGER_REF = "local/greenhouse-manager:fresh-1cae18039eee"
EXPECTED_BROKER_REF = "local/n3w-mosquitto:2.1.2-3184566d"
EXPECTED_USB_UUID = "b72ac2fc-79a0-4fb8-888e-f35b0114f959"
DEFAULT_USB_MOUNT = Path("/mnt/n3w-ha-r8-predecessor")
HA_DATA_ROOT = Path("/var/lib/n3wfc4-homeassistant")
PRECOMMIT_CANARY = ".r8v13_13_precommit_canary"

LIVE_PYZ = Path("/opt/n3w-t1-core-updater/ha-recovery.pyz")
UPDATER_STATE_ROOT = Path("/var/lib/n3w-t1-core-updater")
TX_FILE = UPDATER_STATE_ROOT / "homeassistant-usb-upgrade.json"
HOST_ED25519_PUB = Path("/etc/ssh/ssh_host_ed25519_key.pub")
STAGE_DIR = Path("/tmp/n3w-r8v13-13-kf159-pyz-replacement-20261127")
CANDIDATE_FILE = STAGE_DIR / "new-ha-recovery.pyz"

SERVICES_UNIT = "n3wfc4-services-activation.service"
STARTUP_SERVICE = "n3w-t1-ha-recovery-startup.service"
RETRY_SERVICE = "n3w-t1-ha-recovery-retry.service"
RETRY_TIMER = "n3w-t1-ha-recovery-retry.timer"
IPC_SOCKET_UNIT = "n3w-t1-ha-ota-ipc.socket"
IPC_SERVICE_UNIT = "n3w-t1-ha-ota-ipc.service"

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

SSH_OPTIONS = (
    "-o",
    "StrictHostKeyChecking=yes",
    "-o",
    "ConnectTimeout=15",
    "-o",
    "ServerAliveInterval=15",
    "-o",
    "ServerAliveCountMax=20",
    "-o",
    "TCPKeepAlive=yes",
)

REMOTE_IPC_STATUS_SCRIPT = r"""
import json
import sys
from pathlib import Path

live_pyz = sys.argv[1]
state_root = Path(sys.argv[2])
sys.path.insert(0, live_pyz)
from n3w_t1_core_updater_ha_ipc import HaUsbIpcExecutor
from n3w_t1_core_updater_ha_usb_state import HaUsbStateStore

store = HaUsbStateStore(state_root)
executor = HaUsbIpcExecutor(store=store, admission_resolver=None)
print(json.dumps(executor.status(), sort_keys=True))
"""

REMOTE_VALIDATE_TX_SCRIPT = r"""
import hashlib
import json
import sys
from pathlib import Path

live_pyz = sys.argv[1]
tx_path = Path(sys.argv[2])
sys.path.insert(0, live_pyz)
from n3w_t1_core_updater_ha_usb_state import validate_transaction_document

raw = tx_path.read_bytes()
doc = validate_transaction_document(json.loads(raw.decode("utf-8")))
print(json.dumps({"file_sha256": hashlib.sha256(raw).hexdigest(), "tx": doc}, sort_keys=True))
"""

REMOTE_RUNTIME_PROBE_SCRIPT = r"""
import json
import os
import sys
from pathlib import Path

live_pyz = sys.argv[1]
expected_ha_ref = sys.argv[2]
expected_ha_id = sys.argv[3]
absent_ha_ref = sys.argv[4]
expected_mgr_ref = sys.argv[5]
expected_broker_ref = sys.argv[6]
expected_launch_sha = sys.argv[7]
expected_usb_uuid = sys.argv[8]
baseline_sample_json = sys.argv[9]
published_json = sys.argv[10]

sys.path.insert(0, live_pyz)
from n3w_t1_core_updater_ha_recovery_startup import (
    LocalHaPredecessorRuntime,
    _protected_data_evidence,
)
from n3w_t1_portable_image_identity import observe_docker_image

runtime = LocalHaPredecessorRuntime()
published = json.loads(published_json)
binding, origins = runtime._restart_binding(published=published)
raw_binding, _ = runtime._restart_binding()

if binding["launch_sha256"] != expected_launch_sha:
    raise SystemExit(f"live_launch_sha_drift:{binding['launch_sha256']}")
for comp, ref in (
    ("homeassistant", expected_ha_ref),
    ("manager", expected_mgr_ref),
    ("broker", expected_broker_ref),
):
    if binding["images"][comp]["reference"] != ref:
        raise SystemExit(f"runtime_ref_drift:{comp}:{binding['images'][comp]['reference']}")
if binding["images"]["homeassistant"]["runtime_id"] != expected_ha_id:
    raise SystemExit(f"runtime_ha_id_drift:{binding['images']['homeassistant']['runtime_id']}")
if runtime.image_binding_modes_v2().get("homeassistant") != "dynamic":
    raise SystemExit("ha_binding_mode_not_dynamic")
if runtime.component_container_residue("homeassistant"):
    raise SystemExit("ha_container_residue_present")

obs_absent = observe_docker_image(
    absent_ha_ref,
    runner=lambda argv, **kw: runtime._run(argv, timeout=kw["timeout"], check=False),
)
if obs_absent.status != "NOT_FOUND":
    raise SystemExit(f"unexpected_image_present:{absent_ha_ref}:{obs_absent.status}")

self_test = runtime.acceptance_observer().run_monitoring_self_test()
if self_test.verdict != "PASS" or not self_test.sha256:
    raise SystemExit("monitoring_self_test_failed")

data_ev = _protected_data_evidence(origins)
compare_verdict = data_ev.compare(json.loads(baseline_sample_json))
if compare_verdict != "PASS":
    raise SystemExit(f"protected_data_compare_failed:{compare_verdict}")

mount = runtime._original_mountpoint(expected_usb_uuid)
usb_vfs = os.statvfs(mount)
root_vfs = os.statvfs("/")
print(
    json.dumps(
        {
            "launch_sha256": binding["launch_sha256"],
            "raw_launch_sha256": raw_binding["launch_sha256"],
            "self_test_sha256": self_test.sha256,
            "ha_data_root": str(runtime.ha_data_root.resolve(strict=True)),
            "ha_data_inode": os.stat(runtime.ha_data_root.resolve(strict=True)).st_ino,
            "protected_data_verdict": compare_verdict,
            "usb_mount": str(mount),
            "usb_available_bytes": usb_vfs.f_bavail * usb_vfs.f_frsize,
            "root_available_bytes": root_vfs.f_bavail * root_vfs.f_frsize,
        },
        sort_keys=True,
    )
)
"""


class GateError(RuntimeError):
    """Fail-closed gate error."""


@dataclass(frozen=True)
class RemotePaths:
    root: Path = Path("/")
    live_pyz: Path = LIVE_PYZ
    state_root: Path = UPDATER_STATE_ROOT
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
    timeout: int = 180,
) -> subprocess.CompletedProcess[bytes]:
    res = subprocess.run(
        argv,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
        timeout=timeout,
    )
    if check and res.returncode != 0:
        err = res.stderr.decode("utf-8", "replace").strip()[:400]
        raise GateError(f"cmd_failed:{argv[0]}:rc={res.returncode}:{err}")
    return res


def require_authorized_repo(repo: Path) -> str:
    remote_url = (
        run_cmd(("git", "-C", str(repo), "remote", "get-url", "origin"), timeout=30)
        .stdout.decode("utf-8", "replace")
        .strip()
    )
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

    files = {name: sha256_file(destination / name) for name in PACKAGE_DESTINATIONS}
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


def build_and_verify_candidate_delta(repo: Path, work_dir: Path) -> tuple[Path, dict[str, str]]:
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
        prefix=".ha-recovery.pyz.kf159.",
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
    return (
        run_cmd(("systemctl", "is-active", unit), check=False, timeout=30)
        .stdout.decode("utf-8", "replace")
        .strip()
    )


def _wait_units_idle(units: tuple[str, ...], timeout_seconds: int = 180) -> None:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if all(_systemd_state(u) in {"inactive", "failed"} for u in units):
            return
        time.sleep(1.0)
    states = {u: _systemd_state(u) for u in units}
    raise GateError(f"units_not_idle_timeout:{states}")


@contextmanager
def _pause_retry_timer_for_sigkill() -> Iterator[None]:
    run_cmd(("systemctl", "stop", RETRY_TIMER), timeout=30)
    try:
        yield
    finally:
        run_cmd(("systemctl", "start", RETRY_TIMER), check=False, timeout=30)


def _verify_host_fingerprint(paths: RemotePaths) -> str:
    if not paths.host_ed25519_pub.is_file():
        raise GateError("host_ed25519_pub_missing")
    tokens = (
        run_cmd(("ssh-keygen", "-lf", str(paths.host_ed25519_pub)), timeout=30)
        .stdout.decode("utf-8", "replace")
        .strip()
        .split()
    )
    if len(tokens) < 2 or tokens[1] != EXPECTED_HOST_ED25519_FINGERPRINT:
        raise GateError("host_ed25519_fingerprint_drift")
    return tokens[1]


def _verify_non_pyz_payloads(paths: RemotePaths, expected_non_pyz: dict[str, str]) -> None:
    if len(expected_non_pyz) != 10:
        raise GateError("expected_non_pyz_count_invalid")
    for rel_dest, expected_sha in sorted(expected_non_pyz.items()):
        target = paths.root / rel_dest
        if not target.is_file() or target.is_symlink():
            raise GateError(f"installed_non_pyz_missing:{rel_dest}")
        if sha256_file(target) != expected_sha:
            raise GateError(f"installed_non_pyz_drift:{rel_dest}")


def _validate_tx_doc(paths: RemotePaths) -> tuple[str, dict[str, Any]]:
    res = run_cmd(
        ("/usr/bin/python3", "-I", "-c", REMOTE_VALIDATE_TX_SCRIPT, str(paths.live_pyz), str(paths.tx_file)),
        timeout=60,
    )
    parsed = json.loads(res.stdout.decode("utf-8"))
    return parsed["file_sha256"], parsed["tx"]


def _ipc_status(paths: RemotePaths) -> dict[str, Any]:
    res = run_cmd(
        ("/usr/bin/python3", "-I", "-c", REMOTE_IPC_STATUS_SCRIPT, str(paths.live_pyz), str(paths.state_root)),
        timeout=60,
    )
    return json.loads(res.stdout.decode("utf-8"))


def _read_tx(paths: RemotePaths) -> dict[str, Any]:
    return json.loads(paths.tx_file.read_text(encoding="utf-8"))


def _ensure_host_usb_mounted(mountpoint: Path) -> bool:
    if (
        run_cmd(
            ("findmnt", "--list", "--noheadings", "--source", f"UUID={EXPECTED_USB_UUID}"),
            check=False,
            timeout=30,
        ).returncode
        == 0
    ):
        return False
    mountpoint.mkdir(parents=True, exist_ok=True)
    run_cmd(("mount", "-t", "ext4", f"UUID={EXPECTED_USB_UUID}", str(mountpoint)), timeout=30)
    return True


def run_remote_replace_and_close_tx_e4(
    expected_non_pyz: dict[str, str],
    *,
    paths: RemotePaths = RemotePaths(),
    require_root: bool = True,
) -> int:
    if require_root and os.geteuid() != 0:
        raise GateError("root_required")
    fingerprint = _verify_host_fingerprint(paths)

    boot_id = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="utf-8").strip()
    if boot_id != EXPECTED_POST_REBOOT_2_BOOT_ID:
        raise GateError(f"unexpected_boot_id:{boot_id}")

    host_usb_mounted = (
        run_cmd(
            ("findmnt", "--list", "--noheadings", "--source", f"UUID={EXPECTED_USB_UUID}"),
            check=False,
            timeout=30,
        ).returncode
        == 0
    )
    if host_usb_mounted:
        raise GateError("host_usb_must_remain_unmounted_to_prove_kf159_ro_recovery")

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
    canary_path = HA_DATA_ROOT / PRECOMMIT_CANARY
    if not canary_path.is_file():
        raise GateError("tx_e4_precommit_canary_missing_before_rollback")

    print("PHASE=KF159_SINGLE_FILE_PYZ_REPLACEMENT", flush=True)
    published = False
    try:
        # Stop retry.timer first, then stop any in-flight failing retry.service tick cleanly.
        run_cmd(("systemctl", "stop", RETRY_TIMER), check=False, timeout=60)
        run_cmd(("systemctl", "stop", RETRY_SERVICE), check=False, timeout=120)
        run_cmd(("systemctl", "stop", IPC_SOCKET_UNIT), check=False, timeout=60)
        run_cmd(("systemctl", "stop", IPC_SERVICE_UNIT), check=False, timeout=60)
        _wait_units_idle((STARTUP_SERVICE, RETRY_SERVICE), timeout_seconds=120)

        pre_sha, pre_tx = _validate_tx_doc(paths)
        if (
            pre_sha != EXPECTED_TX_E4_PRE_PATCH_SHA256
            or pre_tx.get("transaction_id_sha256") != EXPECTED_TX_E4_ID
            or pre_tx.get("status") != "ACTIVE"
            or pre_tx.get("phase") != "U11_TARGET_INSTALLED_STARTED"
            or pre_tx.get("recovery_required") is not True
            or pre_tx.get("target_release_step") is not None
            or pre_tx.get("ha_data_restore") is not None
        ):
            raise GateError(f"tx_e4_pre_patch_state_drift:{pre_sha}:{pre_tx.get('status')}:{pre_tx.get('phase')}")
        if _systemd_state(SERVICES_UNIT) not in {"inactive", "failed"}:
            raise GateError(f"services_unexpectedly_active:{_systemd_state(SERVICES_UNIT)}")

        shutil.copyfile(paths.live_pyz, paths.backup_file)
        os.chmod(paths.backup_file, 0o600)
        if sha256_file(paths.backup_file) != EXPECTED_OLD_PYZ_SHA256:
            raise GateError("backup_pyz_digest_drift")

        atomic_publish(paths.candidate_file, paths.live_pyz)
        published = True
        if sha256_file(paths.live_pyz) != EXPECTED_NEW_PYZ_SHA256:
            raise GateError("new_pyz_readback_drift")

        run_cmd(("/usr/bin/python3", "-I", str(paths.live_pyz), "--help"), timeout=60)
        guard_pre = run_cmd(
            ("/usr/bin/python3", "-I", str(paths.live_pyz), "--check-application-start"),
            check=False,
            timeout=60,
        )
        if guard_pre.returncode == 0:
            raise GateError("new_pyz_boot_guard_must_block_u11_before_published")
        if sha256_file(paths.tx_file) != EXPECTED_TX_E4_PRE_PATCH_SHA256:
            raise GateError("tx_e4_mutated_during_pyz_replace")
        _verify_non_pyz_payloads(paths, expected_non_pyz)

        run_cmd(("systemctl", "start", IPC_SOCKET_UNIT), timeout=60)
        run_cmd(("systemctl", "start", RETRY_TIMER), timeout=60)
    except Exception:
        if published and paths.backup_file.is_file():
            run_cmd(("systemctl", "stop", RETRY_TIMER), check=False, timeout=60)
            run_cmd(("systemctl", "stop", RETRY_SERVICE), check=False, timeout=60)
            atomic_publish(paths.backup_file, paths.live_pyz)
            print(f"PYZ_ROLLBACK={'PASS' if sha256_file(paths.live_pyz) == EXPECTED_OLD_PYZ_SHA256 else 'FAIL'}")
        run_cmd(("systemctl", "start", IPC_SOCKET_UNIT), check=False, timeout=60)
        run_cmd(("systemctl", "start", RETRY_TIMER), check=False, timeout=60)
        raise

    print(f"HOST_ED25519_FINGERPRINT={fingerprint}")
    print(f"POST_REBOOT_2_BOOT_ID={boot_id}")
    print("POST_REBOOT_2_HOST_USB_MOUNTED=false")
    print(f"OLD_RECOVERY_PYZ_SHA256={EXPECTED_OLD_PYZ_SHA256}")
    print(f"LIVE_RECOVERY_PYZ_SHA256={EXPECTED_NEW_PYZ_SHA256}")
    print(f"LIVE_RECOVERY_PYZ_SIZE={EXPECTED_NEW_PYZ_SIZE}")
    print("TEN_NON_PYZ_INSTALLED_EXACT=true")
    print("KF159_PYZ_REPLACEMENT_PASS=true", flush=True)

    # ---- Stage C: Autonomous ro,noload Rollback + Boundary 4 Secondary SIGKILL -> U13B ----
    print("PHASE=STAGE_C_TX_E4_KF159_RO_ROLLBACK_AND_PUBLISHED_SIGKILL", flush=True)
    if _systemd_state(RETRY_SERVICE) in {"inactive", "failed"}:
        run_cmd(("systemctl", "start", "--no-block", RETRY_SERVICE), timeout=60)

    killed_published = False
    published_inode: int | None = None
    started_rec = time.monotonic()
    deadline = started_rec + 2400
    last_summary = ""
    last_emit = started_rec
    try:
        while time.monotonic() < deadline:
            doc = _read_tx(paths)
            if doc.get("transaction_id_sha256") != EXPECTED_TX_E4_ID:
                raise GateError("tx_e4_id_drift")
            status = doc.get("status")
            phase = doc.get("phase")
            rec = doc.get("recovery_required")
            trel = doc.get("target_release_step")
            restore = doc.get("ha_data_restore") or {}
            dstep = restore.get("step")
            preload = "predecessor_load_identity" in restore
            st_state = _systemd_state(STARTUP_SERVICE)
            rt_state = _systemd_state(RETRY_SERVICE)
            svc_state = _systemd_state(SERVICES_UNIT)
            summary = (
                f"startup:{st_state}|retry:{rt_state}|appsvc:{svc_state}|status:{status}|phase:{phase}"
                f"|rec:{rec}|trel:{trel}|dstep:{dstep}|preload:{preload}|killpub:{killed_published}"
            )
            now = time.monotonic()
            if summary != last_summary:
                print(f"OBSERVE_E4_POST_REBOOT={summary}", flush=True)
                last_summary = summary
                last_emit = now
            elif now - last_emit >= 60.0:
                print(f"HEARTBEAT_E4_POST_REBOOT=elapsed={int(now - started_rec)}s|{summary}", flush=True)
                last_emit = now

            if (
                not killed_published
                and status == "ACTIVE"
                and dstep == "PUBLISHED"
                and preload
                and svc_state in {"active", "activating"}
            ):
                with _pause_retry_timer_for_sigkill():
                    published_inode = os.stat(HA_DATA_ROOT).st_ino
                    run_cmd(("systemctl", "kill", "--signal=SIGKILL", RETRY_SERVICE), check=False, timeout=30)
                    run_cmd(("systemctl", "kill", "--signal=SIGKILL", STARTUP_SERVICE), check=False, timeout=30)
                    _wait_units_idle((STARTUP_SERVICE, RETRY_SERVICE), timeout_seconds=30)
                    snap_pub = _read_tx(paths)
                    if snap_pub.get("status") != "ACTIVE" or (snap_pub.get("ha_data_restore") or {}).get("step") != "PUBLISHED":
                        raise GateError(f"tx_e4_published_sigkill_state_drift:{snap_pub.get('status')}")
                if _systemd_state(RETRY_TIMER) != "active":
                    raise GateError("retry_timer_not_rearmed_after_e4_published_sigkill")
                killed_published = True
                print(f"TX_E4_PUBLISHED_SIGKILL_CAPTURED=true|published_inode={published_inode}", flush=True)

            if (
                st_state in {"inactive", "failed"}
                and rt_state in {"inactive", "failed"}
                and status == "ROLLED_BACK"
                and phase == "U13B_ROLLED_BACK"
                and rec is False
            ):
                break
            if status == "COMMITTED":
                raise GateError("tx_e4_unexpectedly_committed_after_precommit_reboot")
            time.sleep(1.0 if not killed_published else 5.0)
        else:
            raise GateError(f"tx_e4_post_reboot_rollback_timeout:{last_summary}")
    finally:
        run_cmd(("systemctl", "start", RETRY_TIMER), check=False, timeout=30)

    if not killed_published or published_inode is None:
        raise GateError("tx_e4_missed_published_secondary_sigkill")

    e4_sha, e4_term = _validate_tx_doc(paths)
    e4_restore = e4_term.get("ha_data_restore") or {}
    final_e4_inode = os.stat(HA_DATA_ROOT).st_ino
    if (
        e4_term.get("status") != "ROLLED_BACK"
        or e4_term.get("phase") != "U13B_ROLLED_BACK"
        or e4_term.get("recovery_required") is not False
        or e4_term.get("authorization_claimed") is not True
        or e4_term.get("authorization_consumed") is not True
        or e4_term.get("authorization_id_sha256") != EXPECTED_TX_E4_AUTH_SHA256
        or e4_term.get("target_release_step") != "RELEASED"
        or e4_restore.get("step") != "PUBLISHED"
        or "predecessor_load_identity" not in e4_restore
    ):
        raise GateError("tx_e4_u13b_invariants_drift")
    if canary_path.exists():
        raise GateError("tx_e4_precommit_canary_not_reverted")
    if final_e4_inode != published_inode:
        raise GateError(f"tx_e4_duplicate_data_swap_detected:pub={published_inode}:final={final_e4_inode}")
    if final_e4_inode == EXPECTED_PRE_REBOOT_INODE:
        raise GateError("tx_e4_expected_single_inode_exchange_not_observed")

    remounted = _ensure_host_usb_mounted(DEFAULT_USB_MOUNT)
    print(f"HOST_USB_REMOUNTED_AFTER_U13B={str(remounted).lower()}", flush=True)

    probe_res = run_cmd(
        (
            "/usr/bin/python3",
            "-I",
            "-c",
            REMOTE_RUNTIME_PROBE_SCRIPT,
            str(paths.live_pyz),
            EXPECTED_10_4_REF,
            EXPECTED_10_4_ID,
            EXPECTED_10_0_REF,
            EXPECTED_MANAGER_REF,
            EXPECTED_BROKER_REF,
            EXPECTED_PRE_REBOOT_LAUNCH_SHA256,
            EXPECTED_USB_UUID,
            json.dumps(EXPECTED_BASELINE_SAMPLE_E4, sort_keys=True),
            json.dumps(e4_restore, sort_keys=True),
        ),
        timeout=240,
    )
    final_probe = json.loads(probe_res.stdout.decode("utf-8"))
    e4_ipc = _ipc_status(paths)
    if e4_ipc.get("phase") != "ROLLED_BACK":
        raise GateError(f"tx_e4_ipc_drift:{e4_ipc}")
    guard_post = run_cmd(
        ("/usr/bin/python3", "-I", str(paths.live_pyz), "--check-application-start"),
        check=False,
        timeout=60,
    )
    if guard_post.returncode != 0:
        raise GateError(f"tx_e4_post_u13b_boot_guard_failed:{guard_post.returncode}")

    shutil.rmtree(paths.stage_dir, ignore_errors=True)

    print(f"TX_E4_ID={EXPECTED_TX_E4_ID}")
    print(f"TX_E4_TERMINAL_FILE_SHA256={e4_sha}")
    print(f"TX_E4_PREDECESSOR_LOAD_SHA256={e4_restore['predecessor_load_identity']['archive_sha256']}")
    print(f"TX_E4_INODE_CHAIN=pre:{EXPECTED_PRE_REBOOT_INODE}|pub:{published_inode}|final:{final_e4_inode}")
    print("TX_E4_PRECOMMIT_CANARY_ABSENT=true")
    print(f"TX_E4_NORMALIZED_LAUNCH_SHA256={final_probe['launch_sha256']}")
    print(f"TX_E4_NEW_LIVE_LAUNCH_SHA256={final_probe['raw_launch_sha256']}")
    print(f"TX_E4_IPC_FINAL={json.dumps(e4_ipc, sort_keys=True)}")
    print(f"FINAL_HA_REF={EXPECTED_10_4_REF}")
    print(f"FINAL_HA_DATA_INODE={final_probe['ha_data_inode']}")
    print(f"FINAL_PROTECTED_DATA_COMPARE={final_probe['protected_data_verdict']}")
    print(f"FINAL_SELF_TEST_SHA256={final_probe['self_test_sha256']}")
    print(f"USB_AVAILABLE_BYTES_AFTER={final_probe['usb_available_bytes']}")
    print(f"ROOT_AVAILABLE_BYTES_AFTER={final_probe['root_available_bytes']}")
    print("BOOT_GUARD_CHECK=PASS")
    print("RESULT=R8V13_13_KF159_AND_TX_E4_CLOSURE_PASS")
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


def _ssh_stream_file(
    ssh_target: str, ssh_opts: tuple[str, ...], local_path: Path, remote_path: Path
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


def run_local_driver(repo: Path) -> int:
    if os.environ.get(APPROVAL_ENV) != "YES":
        raise GateError(f"explicit_approval_required:{APPROVAL_ENV}=YES")
    ssh_target = os.environ.get(SSH_TARGET_ENV, "").strip()
    if not ssh_target:
        raise GateError(f"ssh_target_required:{SSH_TARGET_ENV}")

    with tempfile.TemporaryDirectory(prefix="n3w-kf159-pyz-") as raw_tmp:
        work_dir = Path(raw_tmp)
        cand_pyz, expected_non_pyz = build_and_verify_candidate_delta(repo, work_dir)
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
                timeout=None,
            )
            if master.returncode != 0:
                raise GateError(f"ssh_control_master_failed:{master.returncode}")
            master_started = True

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

            script_bytes = Path(__file__).read_bytes()
            payload_b64 = base64.urlsafe_b64encode(
                json.dumps({"expected_non_pyz": expected_non_pyz}, sort_keys=True).encode("utf-8")
            ).decode("ascii")
            remote_cmd = f"/usr/bin/python3 - --remote-run --config-b64 {payload_b64}"
            sys.stdout.flush()
            result = subprocess.run(
                ("ssh", *ssh_opts, ssh_target, remote_cmd),
                input=script_bytes,
                check=False,
                timeout=3600,
            )
            return result.returncode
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
        description="R8V13-13 KF-159 single-file ha-recovery.pyz replacement + Tx E4 ro-mount rollback closure"
    )
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path(__file__).resolve().parents[4]
        if len(Path(__file__).resolve().parents) >= 5
        else Path.cwd(),
    )
    parser.add_argument("--remote-run", action="store_true")
    parser.add_argument("--config-b64", default="")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.remote_run:
            cfg = json.loads(base64.urlsafe_b64decode(args.config_b64.encode("ascii")))
            return run_remote_replace_and_close_tx_e4(cfg["expected_non_pyz"])
        return run_local_driver(args.repo)
    except GateError as error:
        print(f"GATE_STOP={error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
