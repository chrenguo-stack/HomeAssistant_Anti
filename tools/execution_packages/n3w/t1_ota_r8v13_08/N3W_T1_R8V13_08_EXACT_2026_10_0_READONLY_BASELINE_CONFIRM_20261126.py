#!/usr/bin/env python3
"""Strictly read-only R8V13-08 exact 2026.10.0 predecessor baseline confirmation.

Bound to chrenguo-stack/HomeAssistant_Anti and spare-T1 terminal transaction A
(86b2fb28... / COMMITTED / U13A_COMMITTED). Performs zero persistent writes on
the spare T1, never mutates or replays transactions/authorities, never restarts
containers or units, never reboots the host, and never enters R8V13-09.

Local Mac driver uses Python 3.9+ stdlib only.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SSH_TARGET_ENV = "N3W_T1_SSH_TARGET"
SSH_CONTROL_PATH_ENV = "N3W_T1_SSH_CONTROL_PATH"
ALLOWED_REPO_SLUG = "chrenguo-stack/HomeAssistant_Anti"

CANDIDATE_SOURCE_HEAD = "c47d24294306be1b121aaadaf7c03f3d144e46b4"
EXPECTED_CANDIDATE_MANIFEST_SHA256 = (
    "48d4ccd69f512bd21b5a7600cba583e035433113006d7280f0251f83c31e596a"
)
EXPECTED_LIVE_PYZ_SHA256 = (
    "507b23c92fcd853fa06340c713e247da28bcce5c572e466bae8ba3bcff029bd0"
)
EXPECTED_LIVE_PYZ_SIZE = 502850

EXPECTED_HOST_ED25519_FINGERPRINT = (
    "SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE"
)
EXPECTED_TX_ID = (
    "86b2fb28429672f6bd27269a62549d774e50814e1e428d6a79a8de531eb0cea0"
)
EXPECTED_TX_FILE_SHA256 = (
    "7de77da1a77b68d2cebd2e4fb66cfd437af454daed6af8e7310307b9bffbb94c"
)
EXPECTED_AUTHORIZATION_ID_SHA256 = (
    "ce90b8725e3849209ad6a2efbacff83f404db467160864e4450eb983bfea17fd"
)
EXPECTED_OLD_HA_REF = "local/n3w-homeassistant:2026.10.4-5881590f"
EXPECTED_OLD_HA_ID = (
    "sha256:31bc185bfa185ed3dddce2f5bab867eb7d4ae96302bfd8b7f839fb0a9d5b7365"
)
EXPECTED_HA_REF = "local/n3w-homeassistant:2026.10.0-0c73235a"
EXPECTED_HA_ID = (
    "sha256:c261fa53f30508951833492ba2a19af6cfbb6aa8f2806b531d8f5c6599265306"
)
EXPECTED_HA_VERSION = "2026.10.0"
EXPECTED_MANAGER_REF = "local/greenhouse-manager:fresh-1cae18039eee"
EXPECTED_MANAGER_ID = (
    "sha256:c4bcb441de0554ebb20e3feb2b98a65cc435750539a2c951eb7be710ff191221"
)
EXPECTED_BROKER_REF = "local/n3w-mosquitto:2.1.2-3184566d"
EXPECTED_BROKER_ID = (
    "sha256:df265f1e2b2e3dc35d5eb194e698c598e01c5ebca370da307b34332f9bf0a563"
)
EXPECTED_USB_UUID = "b72ac2fc-79a0-4fb8-888e-f35b0114f959"
USB_FLOOR_BYTES = 14 * 1024**3

LIVE_PYZ = Path("/opt/n3w-t1-core-updater/ha-recovery.pyz")
UPDATER_STATE_ROOT = Path("/var/lib/n3w-t1-core-updater")
TX_FILE = UPDATER_STATE_ROOT / "homeassistant-usb-upgrade.json"
HOST_ED25519_PUB = Path("/etc/ssh/ssh_host_ed25519_key.pub")
COMPOSE_FILE = Path("/etc/n3wfc4/docker-compose.yml")
COMPOSE_ENV_FILE = Path("/etc/n3wfc4/docker-compose.env")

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
)

REMOTE_PRODUCT_INSPECT_SCRIPT = r"""
import hashlib
import json
import re
import stat
import sys
import time
from pathlib import Path

live_pyz = sys.argv[1]
tx_path = Path(sys.argv[2])
state_root = Path(sys.argv[3])
expected_ha_ref = sys.argv[4]
expected_ha_id = sys.argv[5]
expected_ha_version = sys.argv[6]
expected_old_ha_ref = sys.argv[7]
expected_old_ha_id = sys.argv[8]
expected_mgr_ref = sys.argv[9]
expected_mgr_id = sys.argv[10]
expected_broker_ref = sys.argv[11]
expected_broker_id = sys.argv[12]

sys.path.insert(0, live_pyz)
from n3w_t1_core_updater_common import COMPOSE, COMPOSE_ENV, canonical, sha256_bytes
from n3w_t1_core_updater_ha_ipc import (
    APPROVED_MANIFEST,
    IPC_SOCKET,
    RELEASE_PIN,
    RELEASE_PIN_SCHEMA,
)
from n3w_t1_core_updater_ha_recovery_startup import (
    INSTALL_AUTHORITY_FILE,
    INSTALL_AUTHORITY_SCHEMA,
    PREPARE_AUTHORITY_FILE,
    PREPARE_AUTHORITY_SCHEMA,
    LocalHaPredecessorRuntime,
    _exclusive_image_references,
    _protected_data_evidence,
    requested_install_binding_sha256,
)
from n3w_t1_core_updater_ha_usb_state import validate_transaction_document
from n3w_t1_core_updater_host import (
    BROKER_INGRESS_GUARD_UNIT,
    CERT_LIFECYCLE_TIMER,
    CERT_LIFECYCLE_UNIT,
    EXPECTED_LISTENERS,
    PROVISION_UNIT,
)
from n3w_t1_portable_image_identity import (
    identity_from_dict,
    observe_docker_image,
    verify_runtime_document,
)

tx = validate_transaction_document(json.loads(tx_path.read_text(encoding="utf-8")))
runtime = LocalHaPredecessorRuntime()
runtime.require_recovery_install()

state_result = runtime._run(("systemctl", "is-system-running"), timeout=15, check=False)
system_state = state_result.stdout.decode("utf-8", "replace").strip()
if state_result.returncode not in {0, 1} or system_state not in {"running", "degraded"}:
    raise SystemExit(f"system_state_invalid:{system_state}")

failed_result = runtime._run(
    ("systemctl", "--failed", "--no-legend", "--plain"), timeout=20, check=False
)
if failed_result.returncode not in {0, 1}:
    raise SystemExit("failed_unit_query_invalid")
failed_units = [
    line.split()[0]
    for line in failed_result.stdout.decode("utf-8", "replace").splitlines()
    if line.strip()
]

required_core_units = (
    "n3wfc4-services-activation.service",
    "n3wfc4-broker-activation.service",
    BROKER_INGRESS_GUARD_UNIT,
    "n3wfc4-registration-guard.service",
    CERT_LIFECYCLE_TIMER,
)
core_units = {}
for unit in (*required_core_units, CERT_LIFECYCLE_UNIT, PROVISION_UNIT):
    core_units[unit] = {
        "active": runtime._systemctl("is-active", unit),
        "enabled": runtime._systemctl("is-enabled", unit),
    }
for unit in required_core_units:
    if core_units[unit] != {"active": "active", "enabled": "enabled"}:
        raise SystemExit(f"core_unit_unhealthy:{unit}:{core_units[unit]}")
if core_units[CERT_LIFECYCLE_UNIT]["active"] != "inactive":
    raise SystemExit("cert_lifecycle_service_not_inactive")
relevant_failed = sorted(set(failed_units) & set(required_core_units))
if relevant_failed:
    raise SystemExit("relevant_failed_units:" + ",".join(relevant_failed))

runtime_services = runtime._running_project_services_v2()
runtime._activation_env()
runtime._service_unit()
if (
    COMPOSE.is_symlink()
    or not COMPOSE.is_file()
    or COMPOSE_ENV.is_symlink()
    or not COMPOSE_ENV.is_file()
):
    raise SystemExit("compose_authority_invalid")
compose_env_sha256 = sha256_bytes(COMPOSE_ENV.read_bytes())
compose_render = runtime.render_compose()
compose_render_sha256 = sha256_bytes(canonical(compose_render))
services = compose_render.get("services")
if not isinstance(services, dict):
    raise SystemExit("compose_services_invalid")
for comp in ("manager", "homeassistant", "broker"):
    svc = services.get(comp)
    if not isinstance(svc, dict) or svc.get("pull_policy") != "never":
        raise SystemExit(f"compose_pull_policy_drift:{comp}")
if (
    services["manager"].get("network_mode") != "host"
    or services["homeassistant"].get("network_mode") != "host"
):
    raise SystemExit("compose_network_mode_drift")
if services["manager"].get("image") != runtime.manager_binding():
    raise SystemExit("compose_env_manager_image_drift")

listeners = runtime._listener_snapshot()
if listeners != EXPECTED_LISTENERS:
    raise SystemExit(f"listener_contract_drift:{listeners}")

bindings, modes = runtime._image_binding_authority_v2(compose_render)
if (
    bindings.get("homeassistant") != expected_ha_ref
    or modes.get("homeassistant") != "dynamic"
):
    raise SystemExit("compose_ha_binding_drift")
if (
    bindings.get("manager") != expected_mgr_ref
    or modes.get("manager") != "dynamic"
):
    raise SystemExit("compose_manager_binding_drift")
if bindings.get("broker") != expected_broker_ref:
    raise SystemExit("compose_broker_binding_drift")

manager_env = services["manager"].get("environment", {})
if manager_env.get("GH_N3W_T1_OTA_INSTALLED_VERSION") != expected_ha_version:
    raise SystemExit("compose_ota_installed_version_drift")

for comp in ("homeassistant", "manager", "broker"):
    if runtime.component_container_residue(comp):
        raise SystemExit(f"container_residue_present:{comp}")

rt = {comp: runtime._runtime(comp) for comp in ("broker", "manager", "homeassistant")}
expected_rt = {
    "homeassistant": (expected_ha_ref, expected_ha_id),
    "manager": (expected_mgr_ref, expected_mgr_id),
    "broker": (expected_broker_ref, expected_broker_id),
}
for comp, (exp_ref, exp_id) in expected_rt.items():
    item = rt[comp]
    if item["image_ref"] != exp_ref or item["image_id"] != exp_id:
        raise SystemExit(f"runtime_identity_drift:{comp}")
    if item["restart_count"] != 0:
        raise SystemExit(f"runtime_restart_count_nonzero:{comp}")
    if item["platform"] != "linux/arm64":
        raise SystemExit(f"runtime_platform_drift:{comp}")
if (
    rt["manager"]["network_mode"] != "host"
    or rt["homeassistant"]["network_mode"] != "host"
):
    raise SystemExit("runtime_network_mode_drift")

obs_ha = observe_docker_image(
    expected_ha_ref,
    runner=lambda argv, **kw: runtime._run(argv, timeout=kw["timeout"], check=False),
)
if obs_ha.status != "AVAILABLE" or obs_ha.document is None:
    raise SystemExit("ha_image_observe_failed")
if not _exclusive_image_references(obs_ha.document, expected_ha_ref):
    raise SystemExit("ha_image_exclusive_ref_failed")

target_identity = identity_from_dict(tx["target_load_identity"])
verdict = verify_runtime_document(target_identity, obs_ha.document)
if verdict.status != "VERIFIED" or verdict.runtime_image_id != expected_ha_id:
    raise SystemExit(f"ha_portable_identity_drift:{verdict.status}:{verdict.reason}")

obs_old_ref = observe_docker_image(
    expected_old_ha_ref,
    runner=lambda argv, **kw: runtime._run(argv, timeout=kw["timeout"], check=False),
)
obs_old_id = observe_docker_image(
    expected_old_ha_id,
    runner=lambda argv, **kw: runtime._run(argv, timeout=kw["timeout"], check=False),
)
if obs_old_ref.status != "NOT_FOUND" or obs_old_id.status != "NOT_FOUND":
    raise SystemExit("old_2026_10_4_image_still_present")

live_binding, origins = runtime._restart_binding()
if origins["homeassistant"]["/config"] != str(runtime.ha_data_root.resolve(strict=True)):
    raise SystemExit("ha_data_root_mount_drift")
counts = runtime._check_running_predecessor(live_binding, origins)
if counts != {"manager": 1, "homeassistant": 1, "broker": 1}:
    raise SystemExit("running_predecessor_counts_drift")

target_acceptance_runtime_sha = runtime.target_acceptance_runtime(tx)

protected_evidence = _protected_data_evidence(origins)
baseline_compare = protected_evidence.compare(tx["target_acceptance"]["data_sample"])
if baseline_compare != "PASS":
    raise SystemExit(f"protected_data_baseline_compare_failed:{baseline_compare}")
fresh_sample = protected_evidence.capture()
if fresh_sample.get("history") is None or fresh_sample.get("pairing") is None:
    raise SystemExit("protected_data_fresh_sample_incomplete")
fresh_sample_sha = sha256_bytes(canonical(fresh_sample))

if runtime.candidate_manager_monitoring_self_test_available() is not True:
    raise SystemExit("manager_monitoring_self_test_unavailable")
self_test = runtime.acceptance_observer().run_monitoring_self_test()
if (
    self_test.verdict != "PASS"
    or not isinstance(self_test.sha256, str)
    or re.fullmatch(r"[0-9a-f]{64}", self_test.sha256) is None
):
    raise SystemExit(f"monitoring_self_test_failed:{self_test.verdict}")

now = int(time.time())

def inspect_private_json(path: Path) -> dict:
    if not path.exists():
        return {"present": False}
    info = path.lstat()
    if (
        not stat.S_ISREG(info.st_mode)
        or stat.S_IMODE(info.st_mode) != 0o600
        or info.st_uid != 0
        or info.st_nlink != 1
        or info.st_size > 4096
    ):
        raise SystemExit(f"authority_file_metadata_drift:{path.name}")
    raw = path.read_bytes()
    doc = json.loads(raw)
    if not isinstance(doc, dict):
        raise SystemExit(f"authority_file_json_invalid:{path.name}")
    expiry = doc.get("expires_at_unix")
    if type(expiry) is not int:
        raise SystemExit(f"authority_file_expiry_invalid:{path.name}")
    return {
        "present": True,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "expires_at_unix": expiry,
        "expired": now >= expiry,
        "doc": doc,
    }

prep_info = inspect_private_json(state_root / PREPARE_AUTHORITY_FILE)
if prep_info["present"]:
    doc = prep_info.pop("doc")
    if (
        doc.get("schema") != PREPARE_AUTHORITY_SCHEMA
        or doc.get("transaction_id_sha256") != tx["transaction_id_sha256"]
    ):
        raise SystemExit("prepare_authority_foreign_tx")
    prep_info["scope"] = "TERMINAL_TX_A_ONLY"

inst_info = inspect_private_json(state_root / INSTALL_AUTHORITY_FILE)
if inst_info["present"]:
    doc = inst_info.pop("doc")
    if (
        doc.get("schema") != INSTALL_AUTHORITY_SCHEMA
        or doc.get("binding_sha256") != requested_install_binding_sha256(tx)
    ):
        raise SystemExit("install_authority_foreign_tx")
    inst_info["scope"] = "TERMINAL_TX_A_ONLY"

pin_info = inspect_private_json(state_root / RELEASE_PIN)
if pin_info["present"]:
    doc = pin_info.pop("doc")
    if doc.get("schema") != RELEASE_PIN_SCHEMA:
        raise SystemExit("release_pin_schema_drift")

manifest_path = IPC_SOCKET.with_name(APPROVED_MANIFEST)
manifest_info = (
    {
        "present": True,
        "sha256": hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
    }
    if manifest_path.is_file() and not manifest_path.is_symlink()
    else {"present": False}
)

result = {
    "system_state": system_state,
    "failed_units": failed_units,
    "relevant_failed_units": relevant_failed,
    "core_units": core_units,
    "listeners": listeners,
    "compose_env_sha256": compose_env_sha256,
    "compose_render_sha256": compose_render_sha256,
    "image_binding_modes": modes,
    "ota_installed_version": manager_env.get("GH_N3W_T1_OTA_INSTALLED_VERSION"),
    "live_launch_sha256": live_binding["launch_sha256"],
    "target_acceptance_runtime_sha256": target_acceptance_runtime_sha,
    "ha_portable_identity": {
        "verdict": verdict.status,
        "config_digest": target_identity.config_digest,
        "config_semantics_sha256": target_identity.config_semantics_sha256,
        "rootfs_diff_ids_sha256": target_identity.rootfs_diff_ids_sha256,
    },
    "old_2026_10_4_image_present": False,
    "protected_data_baseline_compare": baseline_compare,
    "protected_data_fresh_history_present": True,
    "protected_data_fresh_pairing_present": True,
    "protected_data_fresh_sample_sha256": fresh_sample_sha,
    "monitoring_self_test_verdict": self_test.verdict,
    "monitoring_self_test_sha256": self_test.sha256,
    "runtime_contracts": {
        comp: rt[comp]["runtime_contract_sha256"]
        for comp in ("homeassistant", "manager", "broker")
    },
    "authorities": {
        "prepare": prep_info,
        "install": inst_info,
        "release_pin": pin_info,
        "approved_manifest": manifest_info,
    },
}
print(json.dumps(result, sort_keys=True))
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
    compose_file: Path = COMPOSE_FILE
    compose_env_file: Path = COMPOSE_ENV_FILE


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
    normalized = remote_url.removesuffix(".git")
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


def build_expected_installed_hashes(repo: Path, work_dir: Path) -> dict[str, str]:
    """Build exact expected hashes from CANDIDATE_SOURCE_HEAD using Python 3.9 stdlib."""
    require_authorized_repo(repo)

    def git_show(rel_path: str) -> bytes:
        return run_cmd(
            ("git", "-C", str(repo), "show", f"{CANDIDATE_SOURCE_HEAD}:{rel_path}"),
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

    destination = work_dir / "candidate"
    destination.mkdir(mode=0o700, parents=True)
    with zipfile.ZipFile(destination / PACKAGE_ARCHIVE, "w") as archive:
        for name, content in sorted(modules.items()):
            archive.writestr(zipfile.ZipInfo(name), content)
    for name, content in payload.items():
        (destination / name).write_bytes(content)

    files = {name: sha256_file(destination / name) for name in PACKAGE_DESTINATIONS}
    manifest = (
        json.dumps(
            {
                "schema": PACKAGE_SCHEMA,
                "source_head": CANDIDATE_SOURCE_HEAD,
                "files": files,
            },
            sort_keys=True,
            indent=2,
        ).encode()
        + b"\n"
    )
    if sha256_bytes(manifest) != EXPECTED_CANDIDATE_MANIFEST_SHA256:
        raise GateError("candidate_manifest_digest_drift")
    if files[PACKAGE_ARCHIVE] != EXPECTED_LIVE_PYZ_SHA256:
        raise GateError("candidate_pyz_digest_drift")
    if (destination / PACKAGE_ARCHIVE).stat().st_size != EXPECTED_LIVE_PYZ_SIZE:
        raise GateError("candidate_pyz_size_drift")

    expected_non_pyz = {
        rel_dest: files[name]
        for name, rel_dest in sorted(PACKAGE_DESTINATIONS.items())
        if name != PACKAGE_ARCHIVE
    }
    if len(expected_non_pyz) != 10:
        raise GateError("expected_non_pyz_count_invalid")
    return expected_non_pyz


def _systemd_query(action: str, unit: str) -> str:
    result = run_cmd(("systemctl", action, unit), check=False, timeout=30)
    return result.stdout.decode("utf-8", "replace").strip()


def _verify_host_fingerprint(paths: RemotePaths) -> str:
    if not paths.host_ed25519_pub.is_file():
        raise GateError("host_ed25519_pub_missing")
    result = run_cmd(("ssh-keygen", "-lf", str(paths.host_ed25519_pub)), timeout=30)
    tokens = result.stdout.decode("utf-8", "replace").strip().split()
    if len(tokens) < 2 or tokens[1] != EXPECTED_HOST_ED25519_FINGERPRINT:
        raise GateError("host_ed25519_fingerprint_drift")
    return tokens[1]


def _verify_installed_control_plane(
    paths: RemotePaths,
    expected_non_pyz: dict[str, str],
) -> None:
    if not paths.live_pyz.is_file() or paths.live_pyz.is_symlink():
        raise GateError("live_pyz_missing")
    if paths.live_pyz.stat().st_size != EXPECTED_LIVE_PYZ_SIZE:
        raise GateError("live_pyz_size_drift")
    if sha256_file(paths.live_pyz) != EXPECTED_LIVE_PYZ_SHA256:
        raise GateError("live_pyz_digest_drift")
    if len(expected_non_pyz) != 10:
        raise GateError("expected_non_pyz_count_invalid")
    for rel_dest, expected_sha in sorted(expected_non_pyz.items()):
        target = paths.root / rel_dest
        if not target.is_file() or target.is_symlink():
            raise GateError(f"installed_non_pyz_missing:{rel_dest}")
        if sha256_file(target) != expected_sha:
            raise GateError(f"installed_non_pyz_drift:{rel_dest}")


def _verify_terminal_transaction_a(paths: RemotePaths) -> dict[str, Any]:
    if not paths.tx_file.is_file() or paths.tx_file.is_symlink():
        raise GateError("transaction_file_missing")
    if sha256_file(paths.tx_file) != EXPECTED_TX_FILE_SHA256:
        raise GateError("transaction_file_sha256_drift")
    document = json.loads(paths.tx_file.read_text(encoding="utf-8"))
    expected_fields: dict[str, Any] = {
        "transaction_id_sha256": EXPECTED_TX_ID,
        "status": "COMMITTED",
        "phase": "U13A_COMMITTED",
        "failure_code": None,
        "recovery_required": False,
        "authorization_claimed": True,
        "authorization_consumed": True,
        "authorization_id_sha256": EXPECTED_AUTHORIZATION_ID_SHA256,
        "current_image_ref": EXPECTED_OLD_HA_REF,
        "target_image_ref": EXPECTED_HA_REF,
        "target_loaded_image_id": EXPECTED_HA_ID,
        "predecessor_release_observed": True,
        "target_activation": "WRITES_POSSIBLE",
        "usb_filesystem_uuid": EXPECTED_USB_UUID,
    }
    for key, expected in expected_fields.items():
        if document.get(key) != expected:
            raise GateError(f"terminal_tx_field_drift:{key}")
    if "ha_data_restore" in document:
        raise GateError("terminal_tx_unexpected_ha_data_restore")
    acceptance = document.get("target_acceptance")
    if not isinstance(acceptance, dict):
        raise GateError("terminal_tx_target_acceptance_missing")
    if (
        acceptance.get("rule") != "HA_IMPACT_V1"
        or acceptance.get("attempts") != 2
        or acceptance.get("monitoring_method") != "MAINTENANCE_SELF_TEST_V1"
        or acceptance.get("last_attempt_verdicts")
        != {"monitoring_path": "PASS", "protected_data": "PASS"}
        or "retry_after_unix" in acceptance
        or "receipt" not in acceptance
    ):
        raise GateError("terminal_tx_target_acceptance_drift")
    return document


def _verify_updater_units_and_boot_guard(paths: RemotePaths) -> dict[str, str]:
    timer_active = _systemd_query("is-active", "n3w-t1-ha-recovery-retry.timer")
    timer_enabled = _systemd_query("is-enabled", "n3w-t1-ha-recovery-retry.timer")
    socket_active = _systemd_query("is-active", "n3w-t1-ha-ota-ipc.socket")
    socket_enabled = _systemd_query("is-enabled", "n3w-t1-ha-ota-ipc.socket")
    startup_enabled = _systemd_query("is-enabled", "n3w-t1-ha-recovery-startup.service")
    if (
        timer_active != "active"
        or timer_enabled != "enabled"
        or socket_active != "active"
        or socket_enabled != "enabled"
        or startup_enabled != "enabled"
    ):
        raise GateError("updater_systemd_units_drift")

    retry_state = _systemd_query("is-active", "n3w-t1-ha-recovery-retry.service")
    deadline = time.monotonic() + 5.0
    while retry_state == "activating" and time.monotonic() < deadline:
        time.sleep(0.5)
        retry_state = _systemd_query("is-active", "n3w-t1-ha-recovery-retry.service")
    if retry_state != "inactive":
        raise GateError(f"updater_retry_service_state_drift:{retry_state}")

    guard = run_cmd(
        ("/usr/bin/python3", "-I", str(paths.live_pyz), "--check-application-start"),
        check=False,
        timeout=30,
    )
    if guard.returncode != 0:
        raise GateError(f"boot_guard_rejected_application_start:{guard.returncode}")

    return {
        "timer": timer_active,
        "retry": retry_state,
        "socket": socket_active,
        "startup_enabled": startup_enabled,
        "boot_guard": "PASS",
    }


def _verify_product_runtime(paths: RemotePaths) -> dict[str, Any]:
    result = run_cmd(
        (
            "/usr/bin/python3",
            "-I",
            "-c",
            REMOTE_PRODUCT_INSPECT_SCRIPT,
            str(paths.live_pyz),
            str(paths.tx_file),
            str(paths.state_root),
            EXPECTED_HA_REF,
            EXPECTED_HA_ID,
            EXPECTED_HA_VERSION,
            EXPECTED_OLD_HA_REF,
            EXPECTED_OLD_HA_ID,
            EXPECTED_MANAGER_REF,
            EXPECTED_MANAGER_ID,
            EXPECTED_BROKER_REF,
            EXPECTED_BROKER_ID,
        ),
        check=False,
        timeout=180,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).decode("utf-8", "replace").strip()
        raise GateError(f"product_runtime_check_failed:{detail[:240]}")
    try:
        payload = json.loads(result.stdout.decode("utf-8"))
    except json.JSONDecodeError as error:
        raise GateError("product_runtime_output_invalid") from error
    if not isinstance(payload, dict):
        raise GateError("product_runtime_output_invalid")
    return payload


def _verify_bound_usb_and_storage(
    tx: dict[str, Any],
    *,
    root_path: Path = Path("/"),
) -> dict[str, Any]:
    raw_lsblk = run_cmd(
        (
            "lsblk",
            "--json",
            "--bytes",
            "-o",
            "PATH,TYPE,FSTYPE,UUID,SIZE,TRAN,MOUNTPOINTS",
        ),
        timeout=30,
    ).stdout
    doc = json.loads(raw_lsblk.decode("utf-8"))
    rows: list[dict[str, Any]] = []

    def walk(items: Any) -> None:
        for item in items or []:
            if str(item.get("uuid") or "").lower() == EXPECTED_USB_UUID.lower():
                rows.append(item)
            walk(item.get("children"))

    walk(doc.get("blockdevices"))
    if len(rows) != 1:
        raise GateError(f"bound_usb_device_count_drift:{len(rows)}")
    row = rows[0]
    if row.get("fstype") != "ext4":
        raise GateError("bound_usb_fstype_drift")
    mounts = [
        item for item in (row.get("mountpoints") or []) if isinstance(item, str) and item
    ]
    if len(mounts) != 1:
        raise GateError("bound_usb_mount_count_drift")
    mount = Path(mounts[0])

    findmnt_raw = (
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
    parts = findmnt_raw.split(maxsplit=2)
    if (
        len(parts) != 3
        or parts[0] != str(mount)
        or parts[1] != "ext4"
        or "rw" not in parts[2].split(",")
    ):
        raise GateError("bound_usb_findmnt_drift")

    usb_vfs = os.statvfs(mount)
    usb_total_bytes = usb_vfs.f_blocks * usb_vfs.f_frsize
    usb_avail_bytes = usb_vfs.f_bavail * usb_vfs.f_frsize
    if usb_total_bytes < USB_FLOOR_BYTES:
        raise GateError("bound_usb_below_14gib_floor")

    tx_dir = mount / "N3W-OTA" / EXPECTED_TX_ID
    if not tx_dir.is_dir() or tx_dir.is_symlink():
        raise GateError("bound_usb_tx_dir_missing")

    expected_target_size = tx.get("target_archive_size")
    pred_mat = (tx.get("prepared_image_materials") or {}).get("predecessor") or {}
    expected_pred_size = pred_mat.get("archive_size_bytes")
    target_file = tx_dir / "target.tar"
    pred_file = tx_dir / "predecessor.tar"
    for label, path, expected_size in (
        ("target", target_file, expected_target_size),
        ("predecessor", pred_file, expected_pred_size),
    ):
        if not path.is_file() or path.is_symlink():
            raise GateError(f"bound_usb_tx_archive_missing:{label}")
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size != expected_size:
            raise GateError(f"bound_usb_tx_archive_size_drift:{label}")

    root_vfs = os.statvfs(root_path)
    root_avail_bytes = root_vfs.f_bavail * root_vfs.f_frsize

    return {
        "device": str(row.get("path")),
        "type": str(row.get("type")),
        "transport": str(row.get("tran")),
        "block_size_bytes": int(row.get("size") or 0),
        "mount": str(mount),
        "usb_total_bytes": usb_total_bytes,
        "usb_available_bytes": usb_avail_bytes,
        "root_available_bytes": root_avail_bytes,
        "tx_dir_preserved": True,
        "tx_target_size": target_file.lstat().st_size,
        "tx_predecessor_size": pred_file.lstat().st_size,
    }


def run_remote_verify(
    expected_non_pyz: dict[str, str],
    *,
    paths: RemotePaths = RemotePaths(),
    require_root: bool = True,
) -> int:
    if require_root and os.geteuid() != 0:
        raise GateError("root_required")
    fingerprint = _verify_host_fingerprint(paths)
    _verify_installed_control_plane(paths, expected_non_pyz)
    tx = _verify_terminal_transaction_a(paths)

    if not paths.compose_file.is_file() or paths.compose_file.is_symlink():
        raise GateError("compose_file_missing")
    compose_yml_sha = sha256_file(paths.compose_file)

    updater_units = _verify_updater_units_and_boot_guard(paths)
    product = _verify_product_runtime(paths)
    usb = _verify_bound_usb_and_storage(tx, root_path=paths.root)

    if sha256_file(paths.tx_file) != EXPECTED_TX_FILE_SHA256:
        raise GateError("post_verify_tx_sha256_drift")
    if sha256_file(paths.live_pyz) != EXPECTED_LIVE_PYZ_SHA256:
        raise GateError("post_verify_pyz_sha256_drift")

    cap_events = tx.get("usb_capacity_events") or []
    ha_portable = product["ha_portable_identity"]
    authorities = product["authorities"]

    print(f"HOST_ED25519_FINGERPRINT={fingerprint}")
    print(f"LIVE_RECOVERY_PYZ_SHA256={EXPECTED_LIVE_PYZ_SHA256}")
    print(f"LIVE_RECOVERY_PYZ_SIZE_BYTES={EXPECTED_LIVE_PYZ_SIZE}")
    print("TEN_NON_PYZ_INSTALLED_EXACT=true")
    print(f"TRANSACTION_A_ID={EXPECTED_TX_ID}")
    print(f"TRANSACTION_A_FILE_SHA256={EXPECTED_TX_FILE_SHA256}")
    print("TRANSACTION_A_STATUS=COMMITTED")
    print("TRANSACTION_A_PHASE=U13A_COMMITTED")
    print("TRANSACTION_A_RECOVERY_REQUIRED=false")
    print("TRANSACTION_A_ATTEMPTS=2")
    print(f"TRANSACTION_A_USB_CAPACITY_EVENT_COUNT={len(cap_events)}")
    print(f"SYSTEM_STATE={product['system_state']}")
    print(f"FAILED_UNITS={json.dumps(product['failed_units'], sort_keys=True)}")
    print(
        "RELEVANT_FAILED_UNITS="
        + json.dumps(product["relevant_failed_units"], sort_keys=True)
    )
    print(f"CORE_UNITS={json.dumps(product['core_units'], sort_keys=True)}")
    print(f"UPDATER_TIMER_STATE={updater_units['timer']}")
    print(f"UPDATER_RETRY_STATE={updater_units['retry']}")
    print(f"UPDATER_SOCKET_STATE={updater_units['socket']}")
    print(f"UPDATER_STARTUP_ENABLED={updater_units['startup_enabled']}")
    print(f"BOOT_GUARD_CHECK_APPLICATION_START={updater_units['boot_guard']}")
    print(f"COMPOSE_YML_SHA256={compose_yml_sha}")
    print(f"COMPOSE_ENV_SHA256={product['compose_env_sha256']}")
    print(f"COMPOSE_RENDER_SHA256={product['compose_render_sha256']}")
    print(
        "IMAGE_BINDING_MODES="
        + json.dumps(product["image_binding_modes"], sort_keys=True)
    )
    print(f"OTA_INSTALLED_VERSION={product['ota_installed_version']}")
    print(f"LIVE_2026_10_0_LAUNCH_SHA256={product['live_launch_sha256']}")
    print(
        "TARGET_ACCEPTANCE_RUNTIME_SHA256="
        + product["target_acceptance_runtime_sha256"]
    )
    print(f"HA_RUNNING_REF={EXPECTED_HA_REF}")
    print(f"HA_RUNNING_ID={EXPECTED_HA_ID}")
    print(f"HA_PORTABLE_IDENTITY_VERDICT={ha_portable['verdict']}")
    print(f"HA_PORTABLE_CONFIG_DIGEST={ha_portable['config_digest']}")
    print(
        "HA_PORTABLE_CONFIG_SEMANTICS_SHA256="
        + ha_portable["config_semantics_sha256"]
    )
    print(
        "HA_PORTABLE_ROOTFS_DIFF_IDS_SHA256="
        + ha_portable["rootfs_diff_ids_sha256"]
    )
    print(f"MANAGER_RUNNING_REF={EXPECTED_MANAGER_REF}")
    print(f"MANAGER_RUNNING_ID={EXPECTED_MANAGER_ID}")
    print(f"BROKER_RUNNING_REF={EXPECTED_BROKER_REF}")
    print(f"BROKER_RUNNING_ID={EXPECTED_BROKER_ID}")
    print(
        "RUNTIME_CONTRACTS="
        + json.dumps(product["runtime_contracts"], sort_keys=True)
    )
    print(f"LISTENERS={json.dumps(product['listeners'], sort_keys=True)}")
    print("OLD_2026_10_4_IMAGE_PRESENT=false")
    print(
        "PROTECTED_DATA_BASELINE_COMPARE="
        + product["protected_data_baseline_compare"]
    )
    print("PROTECTED_DATA_FRESH_HISTORY_PRESENT=true")
    print("PROTECTED_DATA_FRESH_PAIRING_PRESENT=true")
    print(
        "PROTECTED_DATA_FRESH_SAMPLE_SHA256="
        + product["protected_data_fresh_sample_sha256"]
    )
    print(
        "MANAGER_BROKER_HA_SELF_TEST=" + product["monitoring_self_test_verdict"]
    )
    print(
        "MANAGER_BROKER_HA_SELF_TEST_SHA256="
        + product["monitoring_self_test_sha256"]
    )
    print(f"AUTHORITIES_SUMMARY={json.dumps(authorities, sort_keys=True)}")
    print(f"BOUND_USB_UUID={EXPECTED_USB_UUID}")
    print(f"BOUND_USB_DEVICE={usb['device']}")
    print(f"BOUND_USB_MOUNT={usb['mount']}")
    print(f"BOUND_USB_TOTAL_BYTES={usb['usb_total_bytes']}")
    print(f"BOUND_USB_AVAILABLE_BYTES={usb['usb_available_bytes']}")
    print(f"BOUND_USB_TX_A_PRESERVED={str(usb['tx_dir_preserved']).lower()}")
    print(f"BOUND_USB_TX_A_TARGET_SIZE={usb['tx_target_size']}")
    print(f"BOUND_USB_TX_A_PREDECESSOR_SIZE={usb['tx_predecessor_size']}")
    print(f"ROOT_AVAILABLE_BYTES={usb['root_available_bytes']}")
    print("T1_MUTATION=false")
    print("TRANSACTION_A_TERMINAL_NO_REPLAY=true")
    print("HEALTHY_EXACT_2026_10_0_BASELINE=true")
    print("R8V13_09_AUTO_ADVANCE=false")
    print("RESULT=R8V13_08_EXACT_2026_10_0_READONLY_BASELINE_PASS")
    return 0


def _ssh_exec_self(ssh_target: str, config: dict[str, Any]) -> int:
    script_bytes = Path(__file__).read_bytes()
    payload_b64 = base64.urlsafe_b64encode(
        json.dumps(config, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).decode("ascii")
    remote_cmd = f"/usr/bin/python3 - --remote-verify --config-b64 {payload_b64}"
    command = ("ssh", *_ssh_options(), ssh_target, remote_cmd)
    sys.stdout.flush()
    result = subprocess.run(command, input=script_bytes, check=False, timeout=300)
    return result.returncode


def run_local_driver(repo: Path) -> int:
    ssh_target = os.environ.get(SSH_TARGET_ENV, "").strip()
    if not ssh_target:
        raise GateError(f"ssh_target_required:{SSH_TARGET_ENV}")
    with tempfile.TemporaryDirectory(prefix="n3w-r8v13-08-readonly-") as raw_tmp:
        expected_non_pyz = build_expected_installed_hashes(repo, Path(raw_tmp))
        print(f"LOCAL_EXPECTED_PYZ_SHA256={EXPECTED_LIVE_PYZ_SHA256}")
        print(
            f"LOCAL_EXPECTED_MANIFEST_SHA256={EXPECTED_CANDIDATE_MANIFEST_SHA256}"
        )
        print("LOCAL_EXPECTED_NON_PYZ_COUNT=10", flush=True)
        return _ssh_exec_self(ssh_target, {"expected_non_pyz": expected_non_pyz})


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "R8V13-08 strictly read-only exact 2026.10.0 predecessor baseline confirmation"
        )
    )
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path(__file__).resolve().parents[4]
        if len(Path(__file__).resolve().parents) >= 5
        else Path.cwd(),
    )
    parser.add_argument("--remote-verify", action="store_true")
    parser.add_argument("--config-b64", default="")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.remote_verify:
            config = (
                json.loads(base64.urlsafe_b64decode(args.config_b64.encode("ascii")))
                if args.config_b64
                else {}
            )
            return run_remote_verify(config["expected_non_pyz"])
        return run_local_driver(args.repo)
    except GateError as error:
        print(f"GATE_STOP={error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
