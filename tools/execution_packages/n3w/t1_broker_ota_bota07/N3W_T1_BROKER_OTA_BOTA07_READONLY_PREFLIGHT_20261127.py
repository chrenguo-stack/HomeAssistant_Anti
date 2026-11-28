#!/usr/bin/env python3
"""Strictly read-only BOTA-07 spare T1 Broker OTA preflight & Mac ARM64 target freeze helper.

Two explicit, separated modes:
1. Default (Spare T1 Read-Only Preflight over SSH):
   - Performs ZERO writes on macOS or spare T1 (T1_MUTATION=false).
   - Verifies repo origin is chrenguo-stack/HomeAssistant_Anti and validates
     infra/n3w-t1/upgrades/broker-2.1.4-compatibility-review.json.
   - Over SSH on spare T1, verifies host Ed25519 fingerprint and inspects:
     * GH_BROKER_IMAGE & broker image binding mode (dynamic vs legacy_static)
     * Running local/n3w-mosquitto:2.1.2-3184566d, Manager, HA & residue containers
     * /var/lib/n3wfc4-broker size, owner/mode, file hashes & secret-free DynSec summary
     * / free space & V1.3 dynamic capacity margins
     * n3wfc4-broker-ingress-guard.service & N3WFC4-BROKER-INGRESS rules
     * n3wfc4-broker-certificate-lifecycle.service/.timer & lock file lstat
     * Core systemd units & Broker OTA systemd drop-ins presence
     * Docker volumes inventory (KF-103 zero anonymous log volume check)
     * /opt/n3w-t1-core-updater/ha-recovery.pyz & /var/lib/n3w-t1-core-updater/ state
     * Listening sockets (loopback-only 1883, 8883, 47110, 47111, 47112=0)
     * TLS certificate chain & mosquitto.conf digest
     * Post-preflight file digest invariance proof (T1_MUTATION=false)
2. --freeze-broker-target (Mac-local ARM64 eclipse-mosquitto:2.1.4-alpine export & freeze):
   - Performs ZERO SSH and ZERO T1 access.
   - Pulls linux/arm64 eclipse-mosquitto:2.1.4-alpine (unless --skip-pull), verifies
     in-container version/DynSec plugin/uid 1883, tags local/n3w-mosquitto:2.1.4-<digest8>,
     exports tar, verifies portable image identity (KF-106), and optionally writes
     infra/n3w-t1/upgrades/broker-2.1.4.json validated via ComponentTarget.

Uses Python 3.9+ stdlib only for remote/driver execution.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import socket
import stat
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SSH_TARGET_ENV = "N3W_T1_SSH_TARGET"
SSH_CONTROL_PATH_ENV = "N3W_T1_SSH_CONTROL_PATH"
ALLOWED_REPO_SLUG = "chrenguo-stack/HomeAssistant_Anti"

COMPAT_REVIEW_REL = "infra/n3w-t1/upgrades/broker-2.1.4-compatibility-review.json"
TARGET_MANIFEST_REL = "infra/n3w-t1/upgrades/broker-2.1.4.json"
EXPECTED_COMPAT_REVIEW_SHA256 = (
    "bdfb41cf68a759b474436e84ff8940ec7844e094222a099c1edf9191b3a5998d"
)
A1_CLASSIFICATION_SHA256 = (
    "e664ced300ea2bb743b116550b7a3e22237e7f556f54400a060eef30671d30e7"
)

EXPECTED_HOST_ED25519_FINGERPRINT = (
    "SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE"
)
EXPECTED_PREDECESSOR_BROKER_REF = "local/n3w-mosquitto:2.1.2-3184566d"
EXPECTED_UPSTREAM_TAG = "eclipse-mosquitto:2.1.4-alpine"
EXPECTED_R8V13_14_LIVE_PYZ_SHA256 = (
    "a9339b217b72d537d5895cc90c06fe0a8fe6f40476abf790ae5e174cbe1c8e15"
)
EXPECTED_BOTA06_CANDIDATE_PYZ_SHA256 = (
    "dc03180fd076f71a068fbd6135092db4ed64c12275e10e77732fa753f093465e"
)

COMPOSE_PROJECT = "n3wfc4"
BROKER_OWNER_EXPECTED = (1883, 1883)
TARGET_LOAD_MULTIPLIER = 3
TARGET_LOAD_OVERHEAD_BYTES = 128 * 1024 * 1024
BACKUP_SIZE_MULTIPLIER = 2
BACKUP_OVERHEAD_BYTES = 64 * 1024 * 1024
CONSERVATIVE_BROKER_TAR_BYTES = 30 * 1024 * 1024

ALLOWED_ENV_KEYS = (
    "GH_BROKER_IMAGE",
    "GH_MANAGER_IMAGE",
    "GH_HOMEASSISTANT_IMAGE",
    "GH_N3W_T1_OTA_INSTALLED_VERSION",
)

SYSTEMD_UNITS = (
    "n3wfc4-broker-activation.service",
    "n3wfc4-services-activation.service",
    "n3wfc4-broker-ingress-guard.service",
    "n3wfc4-broker-certificate-lifecycle.service",
    "n3wfc4-broker-certificate-lifecycle.timer",
    "n3wfc4-provision-resume.service",
    "n3wfc4-registration-guard.service",
    "n3w-t1-ha-recovery-startup.service",
    "n3w-t1-ha-recovery-retry.timer",
    "n3w-t1-ha-ota-ipc.socket",
)

SSH_OPTIONS = (
    "-o",
    "StrictHostKeyChecking=yes",
    "-o",
    "ConnectTimeout=15",
)

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
DIGEST_RE = re.compile(r"sha256:([0-9a-f]{64})")


class GateError(RuntimeError):
    """Fail-closed gate error."""


@dataclass(frozen=True)
class RemotePaths:
    host_ed25519_pub: Path = Path("/etc/ssh/ssh_host_ed25519_key.pub")
    compose_env: Path = Path("/etc/n3wfc4/docker-compose.env")
    compose_file: Path = Path(
        "/opt/HomeAssistant/infra/n3w-t1/production/docker-compose.fresh.yml"
    )
    candidate_compose: Path = Path(
        "/opt/n3w-t1-core-updater/ha-ota-candidate.compose.yml"
    )
    mosquitto_conf: Path = Path(
        "/opt/HomeAssistant/infra/n3w-t1/broker/mosquitto.conf"
    )
    broker_data_dir: Path = Path("/var/lib/n3wfc4-broker")
    cert_lifecycle_lock: Path = Path(
        "/var/lib/n3wfc4-certificate-lifecycle/.certificate-lifecycle.lock"
    )
    tls_ca: Path = Path("/etc/n3wfc4/tls/ca.pem")
    tls_server_cert: Path = Path("/etc/n3wfc4/tls/server.pem")
    tls_server_key: Path = Path("/etc/n3wfc4/tls/server.key")
    live_pyz: Path = Path("/opt/n3w-t1-core-updater/ha-recovery.pyz")
    updater_state_root: Path = Path("/var/lib/n3w-t1-core-updater")
    broker_dropin_activation: Path = Path(
        "/etc/systemd/system/n3wfc4-broker-activation.service.d/ota-broker-recovery.conf"
    )
    broker_dropin_cert: Path = Path(
        "/etc/systemd/system/n3wfc4-broker-certificate-lifecycle.service.d/ota-broker-recovery.conf"
    )
    ha_dropin_services: Path = Path(
        "/etc/systemd/system/n3wfc4-services-activation.service.d/ota-ha-recovery.conf"
    )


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


def canonical_json_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")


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
) -> subprocess.CompletedProcess[bytes]:
    result = subprocess.run(
        argv,
        stdin=subprocess.DEVNULL,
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


def verify_compatibility_review(repo: Path) -> dict[str, Any]:
    require_authorized_repo(repo)
    review_path = repo / COMPAT_REVIEW_REL
    if review_path.is_symlink() or not review_path.is_file():
        raise GateError("compatibility_review_missing")
    doc = json.loads(review_path.read_text(encoding="utf-8"))
    payload = doc.get("payload")
    if not isinstance(payload, dict):
        raise GateError("compatibility_review_payload_invalid")
    actual_sha = sha256_bytes(canonical_json_bytes(payload))
    if (
        doc.get("canonical_payload_sha256") != actual_sha
        or actual_sha != EXPECTED_COMPAT_REVIEW_SHA256
    ):
        raise GateError(f"compatibility_review_sha256_drift:{actual_sha}")
    if (
        payload.get("component") != "broker"
        or payload.get("predecessor_image_ref") != EXPECTED_PREDECESSOR_BROKER_REF
        or payload.get("target_upstream_tag") != EXPECTED_UPSTREAM_TAG
        or payload.get("target_platform") != "linux/arm64"
        or payload.get("rollback_compatible") is not True
    ):
        raise GateError("compatibility_review_content_drift")
    return doc


def parse_allowed_compose_env(path: Path) -> dict[str, str | None]:
    """Read ONLY allowlisted non-secret image/version keys from docker-compose.env."""
    if path.is_symlink() or not path.is_file():
        raise GateError("compose_env_invalid")
    found: dict[str, list[str]] = {key: [] for key in ALLOWED_ENV_KEYS}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, value = line.split("=", 1)
        key = key.strip()
        if key in found:
            found[key].append(value.strip().strip("'\""))
    result: dict[str, str | None] = {}
    for key, values in found.items():
        if len(values) > 1:
            raise GateError(f"compose_env_duplicate_key:{key}")
        result[key] = values[0] if values else None
    return result


def parse_compose_broker_image_line(path: Path) -> dict[str, Any]:
    """Inspect broker.image template line in compose YAML without mutating anything."""
    if path.is_symlink() or not path.is_file():
        return {"exists": False, "raw_image_line": None, "binding_mode": "missing"}
    lines = path.read_text(encoding="utf-8").splitlines()
    in_services = False
    in_broker = False
    broker_indent: int | None = None
    for raw in lines:
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        if indent == 0 and stripped == "services:":
            in_services = True
            in_broker = False
            continue
        if indent == 0 and stripped.endswith(":"):
            in_services = False
            in_broker = False
            continue
        if in_services and stripped == "broker:":
            in_broker = True
            broker_indent = indent
            continue
        if in_broker:
            if broker_indent is not None and indent <= broker_indent:
                break
            if stripped.startswith("image:"):
                value = stripped.split(":", 1)[1].strip().strip("'\"")
                mode = (
                    "dynamic"
                    if "GH_BROKER_IMAGE" in value
                    else "legacy_static"
                )
                return {
                    "exists": True,
                    "raw_image_line": value,
                    "binding_mode": mode,
                }
    return {"exists": True, "raw_image_line": None, "binding_mode": "not_found"}


def parse_dynsec_secret_free_summary(path: Path) -> dict[str, Any]:
    """Extract a strictly secret-free semantic summary from dynamic-security.json."""
    if path.is_symlink() or not path.is_file():
        raise GateError("broker_dynsec_file_invalid")
    doc = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(doc, dict):
        raise GateError("broker_dynsec_json_invalid")
    clients_raw = doc.get("clients")
    roles_raw = doc.get("roles")
    groups_raw = doc.get("groups", [])
    default_acl = doc.get("defaultACLAccess")
    if not isinstance(clients_raw, list) or not isinstance(roles_raw, list):
        raise GateError("broker_dynsec_structure_invalid")
    if not isinstance(groups_raw, list):
        raise GateError("broker_dynsec_groups_invalid")

    clients = sorted(
        (
            {
                "username": str(entry["username"]),
                "disabled": bool(entry.get("disabled", False)),
                "roles": sorted(
                    str(r["rolename"])
                    for r in (entry.get("roles") or [])
                    if isinstance(r, dict) and isinstance(r.get("rolename"), str)
                ),
            }
            for entry in clients_raw
            if isinstance(entry, dict) and isinstance(entry.get("username"), str)
        ),
        key=lambda item: item["username"],
    )
    roles = sorted(
        (
            {
                "rolename": str(entry["rolename"]),
                "acl_count": len(entry.get("acls") or []),
            }
            for entry in roles_raw
            if isinstance(entry, dict) and isinstance(entry.get("rolename"), str)
        ),
        key=lambda item: item["rolename"],
    )
    groups = sorted(
        (
            {
                "groupname": str(entry["groupname"]),
                "roles": sorted(
                    str(r["rolename"])
                    for r in (entry.get("roles") or [])
                    if isinstance(r, dict) and isinstance(r.get("rolename"), str)
                ),
            }
            for entry in groups_raw
            if isinstance(entry, dict) and isinstance(entry.get("groupname"), str)
        ),
        key=lambda item: item["groupname"],
    )
    canonical_body = {
        "clients": clients,
        "roles": roles,
        "groups": groups,
        "default_acl_access": default_acl,
    }
    return {
        "client_count": len(clients),
        "client_usernames": [c["username"] for c in clients],
        "role_count": len(roles),
        "role_names": [r["rolename"] for r in roles],
        "group_count": len(groups),
        "group_names": [g["groupname"] for g in groups],
        "default_acl_access": default_acl,
        "semantic_sha256": sha256_bytes(canonical_json_bytes(canonical_body)),
    }


def inspect_broker_data_dir(path: Path) -> dict[str, Any]:
    if path.is_symlink() or not path.is_dir():
        raise GateError("broker_data_dir_invalid")
    dir_stat = path.lstat()
    dir_mode = format(stat.S_IMODE(dir_stat.st_mode), "04o")
    symlink_count = 0
    non_regular_count = 0
    total_bytes = 0
    files: list[dict[str, Any]] = []
    for current, dirnames, filenames in os.walk(path, followlinks=False):
        base = Path(current)
        for dname in list(dirnames):
            child = base / dname
            if child.is_symlink():
                symlink_count += 1
                dirnames.remove(dname)
        for fname in sorted(filenames):
            child = base / fname
            info = child.lstat()
            if stat.S_ISLNK(info.st_mode):
                symlink_count += 1
                continue
            if not stat.S_ISREG(info.st_mode):
                non_regular_count += 1
                continue
            total_bytes += info.st_size
            files.append(
                {
                    "relpath": child.relative_to(path).as_posix(),
                    "size_bytes": info.st_size,
                    "uid": info.st_uid,
                    "gid": info.st_gid,
                    "mode": format(stat.S_IMODE(info.st_mode), "04o"),
                    "sha256": sha256_file(child),
                }
            )
    files.sort(key=lambda item: item["relpath"])
    dynsec_path = path / "dynamic-security.json"
    dynsec_summary = (
        parse_dynsec_secret_free_summary(dynsec_path)
        if dynsec_path.is_file() and not dynsec_path.is_symlink()
        else None
    )
    mode_int = stat.S_IMODE(dir_stat.st_mode)
    owner_ok = (dir_stat.st_uid, dir_stat.st_gid) == BROKER_OWNER_EXPECTED
    mode_safe = (mode_int & 0o700) == 0o700 and (mode_int & 0o022) == 0
    backup_required_bytes = total_bytes * BACKUP_SIZE_MULTIPLIER + BACKUP_OVERHEAD_BYTES
    return {
        "path": str(path),
        "uid": dir_stat.st_uid,
        "gid": dir_stat.st_gid,
        "mode": dir_mode,
        "owner_expected_1883": owner_ok,
        "mode_safe": mode_safe,
        "symlink_count": symlink_count,
        "non_regular_count": non_regular_count,
        "file_count": len(files),
        "total_bytes": total_bytes,
        "backup_required_bytes": backup_required_bytes,
        "files": files,
        "dynsec_summary": dynsec_summary,
    }


def parse_ss_listeners(ss_output: str) -> dict[str, Any]:
    """Parse `ss -lntuH` output for Broker & core stack listener invariants."""
    port_1883_endpoints: list[str] = []
    counts = {"tcp_8883": 0, "tcp_47110": 0, "udp_47111": 0, "tcp_47112": 0}
    for raw in ss_output.splitlines():
        tokens = raw.split()
        if len(tokens) < 5:
            continue
        proto = tokens[0].lower()
        local = tokens[4]
        host, sep, port_str = local.rpartition(":")
        if not sep or not port_str.isdigit():
            continue
        port = int(port_str)
        if proto.startswith("tcp") and port == 1883:
            port_1883_endpoints.append(local)
        elif proto.startswith("tcp") and port == 8883:
            counts["tcp_8883"] += 1
        elif proto.startswith("tcp") and port == 47110:
            counts["tcp_47110"] += 1
        elif proto.startswith("udp") and port == 47111:
            counts["udp_47111"] += 1
        elif proto.startswith("tcp") and port == 47112:
            counts["tcp_47112"] += 1
    loopback_only_1883 = bool(port_1883_endpoints) and all(
        ep in {"127.0.0.1:1883", "[::1]:1883", "::1:1883"}
        for ep in port_1883_endpoints
    )
    return {
        "port_1883_endpoints": sorted(port_1883_endpoints),
        "loopback_1883_only": loopback_only_1883,
        "counts": counts,
        "expected_counts_match": counts
        == {"tcp_8883": 1, "tcp_47110": 1, "udp_47111": 1, "tcp_47112": 0},
    }


def _inspect_file_meta(path: Path, *, hash_content: bool = True) -> dict[str, Any]:
    if not path.exists() and not path.is_symlink():
        return {"exists": False}
    info = path.lstat()
    meta: dict[str, Any] = {
        "exists": True,
        "is_symlink": stat.S_ISLNK(info.st_mode),
        "is_file": stat.S_ISREG(info.st_mode),
        "size_bytes": info.st_size,
        "uid": info.st_uid,
        "gid": info.st_gid,
        "mode": format(stat.S_IMODE(info.st_mode), "04o"),
    }
    if hash_content and meta["is_file"] and not meta["is_symlink"]:
        meta["sha256"] = sha256_file(path)
    return meta


def _inspect_tx_file(path: Path) -> dict[str, Any]:
    meta = _inspect_file_meta(path, hash_content=True)
    if not meta.get("exists") or not meta.get("is_file") or meta.get("is_symlink"):
        return meta
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(doc, dict):
            meta["schema"] = doc.get("schema")
            meta["status"] = doc.get("status")
            meta["phase"] = doc.get("phase")
            meta["transaction_id_sha256"] = doc.get("transaction_id_sha256")
            meta["recovery_required"] = doc.get("recovery_required")
    except (OSError, UnicodeError, json.JSONDecodeError):
        meta["parse_error"] = True
    return meta


def _systemctl_query(action: str, unit: str) -> str:
    result = run_cmd(("systemctl", action, unit), check=False, timeout=30)
    return result.stdout.decode("utf-8", "replace").strip() or f"rc={result.returncode}"


def _inspect_docker_service(service: str) -> dict[str, Any]:
    running_ids = [
        line.strip()
        for line in run_cmd(
            (
                "docker",
                "ps",
                "-q",
                "--filter",
                f"label=com.docker.compose.project={COMPOSE_PROJECT}",
                "--filter",
                f"label=com.docker.compose.service={service}",
            ),
            timeout=30,
        )
        .stdout.decode("utf-8", "replace")
        .splitlines()
        if line.strip()
    ]
    all_ids = [
        line.strip()
        for line in run_cmd(
            (
                "docker",
                "ps",
                "-aq",
                "--filter",
                f"label=com.docker.compose.project={COMPOSE_PROJECT}",
                "--filter",
                f"label=com.docker.compose.service={service}",
            ),
            timeout=30,
        )
        .stdout.decode("utf-8", "replace")
        .splitlines()
        if line.strip()
    ]
    stopped_residue = [cid for cid in all_ids if cid not in set(running_ids)]
    containers: list[dict[str, Any]] = []
    for cid in running_ids:
        raw = run_cmd(("docker", "inspect", cid), timeout=30).stdout
        doc = json.loads(raw)[0]
        img_id = doc.get("Image", "")
        img_ref = (doc.get("Config") or {}).get("Image", "")
        platform = ""
        if img_id:
            img_raw = run_cmd(
                ("docker", "image", "inspect", img_id), check=False, timeout=30
            )
            if img_raw.returncode == 0:
                img_doc = json.loads(img_raw.stdout)[0]
                platform = f"{img_doc.get('Os', '')}/{img_doc.get('Architecture', '')}"
        containers.append(
            {
                "container_id": cid,
                "name": str(doc.get("Name", "")).lstrip("/"),
                "image_ref": img_ref,
                "image_id": img_id,
                "platform": platform,
                "status": (doc.get("State") or {}).get("Status"),
                "restart_count": doc.get("RestartCount"),
            }
        )
    return {
        "running_count": len(running_ids),
        "stopped_residue_count": len(stopped_residue),
        "containers": containers,
    }


def _inspect_broker_images() -> list[dict[str, Any]]:
    raw = run_cmd(
        (
            "docker",
            "image",
            "ls",
            "--format",
            "{{.Repository}}:{{.Tag}}\t{{.ID}}\t{{.Size}}",
            "local/n3w-mosquitto",
        ),
        check=False,
        timeout=30,
    )
    if raw.returncode != 0:
        return []
    images: list[dict[str, Any]] = []
    for line in raw.stdout.decode("utf-8", "replace").splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        ref = parts[0]
        inspect_res = run_cmd(("docker", "image", "inspect", ref), check=False, timeout=30)
        full_id = ""
        platform = ""
        size_bytes = None
        if inspect_res.returncode == 0:
            doc = json.loads(inspect_res.stdout)[0]
            full_id = doc.get("Id", "")
            platform = f"{doc.get('Os', '')}/{doc.get('Architecture', '')}"
            size_bytes = doc.get("Size")
        images.append(
            {
                "reference": ref,
                "image_id": full_id,
                "platform": platform,
                "size_bytes": size_bytes,
            }
        )
    return images


def _inspect_ingress_guard_rules() -> dict[str, Any]:
    for cmd in (
        ("iptables", "-S", "N3WFC4-BROKER-INGRESS"),
        ("nft", "list", "ruleset"),
    ):
        res = run_cmd(cmd, check=False, timeout=30)
        if res.returncode == 0:
            text = res.stdout.decode("utf-8", "replace")
            if cmd[0] == "iptables":
                lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
                return {
                    "backend": "iptables",
                    "chain_present": True,
                    "rule_count": len(lines),
                }
            if "N3WFC4" in text or "8883" in text:
                return {
                    "backend": "nft",
                    "chain_present": True,
                    "rule_count": text.count("8883"),
                }
    return {"backend": "unavailable", "chain_present": False, "rule_count": 0}


def _inspect_tls_certs(paths: RemotePaths) -> dict[str, Any]:
    ca_meta = _inspect_file_meta(paths.tls_ca, hash_content=True)
    srv_meta = _inspect_file_meta(paths.tls_server_cert, hash_content=True)
    key_meta = _inspect_file_meta(paths.tls_server_key, hash_content=False)
    verify_ok = False
    verify_detail = ""
    not_after = ""
    if ca_meta.get("is_file") and srv_meta.get("is_file"):
        vres = run_cmd(
            ("openssl", "verify", "-CAfile", str(paths.tls_ca), str(paths.tls_server_cert)),
            check=False,
            timeout=30,
        )
        verify_ok = vres.returncode == 0
        verify_detail = (vres.stdout or vres.stderr).decode("utf-8", "replace").strip()
        xres = run_cmd(
            ("openssl", "x509", "-in", str(paths.tls_server_cert), "-noout", "-enddate"),
            check=False,
            timeout=30,
        )
        if xres.returncode == 0:
            not_after = xres.stdout.decode("utf-8", "replace").strip()
    return {
        "ca": ca_meta,
        "server_cert": srv_meta,
        "server_key_meta_only": key_meta,
        "openssl_verify_ok": verify_ok,
        "openssl_verify_detail": verify_detail[:200],
        "server_cert_enddate": not_after,
    }


def run_remote_preflight(
    *,
    paths: RemotePaths = RemotePaths(),
    require_root: bool = True,
    tar_size_bytes: int = CONSERVATIVE_BROKER_TAR_BYTES,
) -> int:
    if require_root and os.geteuid() != 0:
        raise GateError("root_required")
    if not paths.host_ed25519_pub.is_file():
        raise GateError("host_ed25519_pub_missing")
    fp_tokens = (
        run_cmd(("ssh-keygen", "-lf", str(paths.host_ed25519_pub)), timeout=30)
        .stdout.decode("utf-8", "replace")
        .strip()
        .split()
    )
    if len(fp_tokens) < 2 or fp_tokens[1] != EXPECTED_HOST_ED25519_FINGERPRINT:
        raise GateError(
            f"host_ed25519_fingerprint_drift:{fp_tokens[1] if len(fp_tokens) >= 2 else 'empty'}"
        )

    pyz_before = _inspect_file_meta(paths.live_pyz, hash_content=True)
    ha_tx_path = paths.updater_state_root / "homeassistant-usb-upgrade.json"
    v2_tx_path = paths.updater_state_root / "upgrade.json"
    broker_tx_path = paths.updater_state_root / "broker-upgrade.json"
    ha_tx_before = _inspect_tx_file(ha_tx_path)
    dynsec_path = paths.broker_data_dir / "dynamic-security.json"
    dynsec_sha_before = (
        sha256_file(dynsec_path)
        if dynsec_path.is_file() and not dynsec_path.is_symlink()
        else None
    )

    env_values = parse_allowed_compose_env(paths.compose_env)
    compose_broker = parse_compose_broker_image_line(paths.compose_file)
    candidate_compose_broker = parse_compose_broker_image_line(paths.candidate_compose)
    broker_binding_mode = (
        "dynamic"
        if compose_broker["binding_mode"] == "dynamic"
        and bool(env_values.get("GH_BROKER_IMAGE"))
        else compose_broker["binding_mode"]
    )

    services_docker = {
        svc: _inspect_docker_service(svc)
        for svc in ("broker", "manager", "homeassistant")
    }
    broker_images = _inspect_broker_images()
    docker_volumes = sorted(
        line.strip()
        for line in run_cmd(("docker", "volume", "ls", "-q"), timeout=30)
        .stdout.decode("utf-8", "replace")
        .splitlines()
        if line.strip()
    )

    broker_data = inspect_broker_data_dir(paths.broker_data_dir)

    root_vfs = os.statvfs("/")
    root_block = root_vfs.f_frsize
    root_available_bytes = root_vfs.f_bavail * root_block
    target_load_required_bytes = (
        tar_size_bytes * TARGET_LOAD_MULTIPLIER + TARGET_LOAD_OVERHEAD_BYTES
    )
    backup_required_bytes = broker_data["backup_required_bytes"]
    combined_required_bytes = target_load_required_bytes + backup_required_bytes

    systemd_status = {
        unit: {
            "active": _systemctl_query("is-active", unit),
            "enabled": _systemctl_query("is-enabled", unit),
        }
        for unit in SYSTEMD_UNITS
    }
    ingress_guard_rules = _inspect_ingress_guard_rules()
    cert_lock_meta = _inspect_file_meta(paths.cert_lifecycle_lock, hash_content=False)

    dropins = {
        "broker_activation_ota_dropin": _inspect_file_meta(
            paths.broker_dropin_activation, hash_content=True
        ),
        "broker_cert_lifecycle_ota_dropin": _inspect_file_meta(
            paths.broker_dropin_cert, hash_content=True
        ),
        "services_ha_ota_dropin": _inspect_file_meta(
            paths.ha_dropin_services, hash_content=True
        ),
    }

    ss_out = run_cmd(("ss", "-lntuH"), timeout=30).stdout.decode("utf-8", "replace")
    listeners = parse_ss_listeners(ss_out)
    tls_info = _inspect_tls_certs(paths)
    mosquitto_conf_meta = _inspect_file_meta(paths.mosquitto_conf, hash_content=True)

    updater_state = {
        "homeassistant_usb_upgrade": ha_tx_before,
        "v2_upgrade": _inspect_tx_file(v2_tx_path),
        "broker_upgrade": _inspect_tx_file(broker_tx_path),
    }

    # Invariance re-hash proof (zero mutation on T1)
    pyz_after = _inspect_file_meta(paths.live_pyz, hash_content=True)
    ha_tx_after = _inspect_tx_file(ha_tx_path)
    dynsec_sha_after = (
        sha256_file(dynsec_path)
        if dynsec_path.is_file() and not dynsec_path.is_symlink()
        else None
    )
    if (
        pyz_before.get("sha256") != pyz_after.get("sha256")
        or ha_tx_before.get("sha256") != ha_tx_after.get("sha256")
        or dynsec_sha_before != dynsec_sha_after
    ):
        raise GateError("post_preflight_invariance_drift")

    # Classify readiness & BOTA-08 prerequisite gaps
    bota08_gaps: list[str] = []
    if broker_binding_mode != "dynamic":
        bota08_gaps.append(f"broker_binding_mode_is_{broker_binding_mode}")
    if pyz_before.get("sha256") != EXPECTED_BOTA06_CANDIDATE_PYZ_SHA256:
        bota08_gaps.append("ha_recovery_pyz_needs_bota06_upgrade")
    if not dropins["broker_activation_ota_dropin"].get("exists"):
        bota08_gaps.append("broker_activation_dropin_not_installed")
    if not dropins["broker_cert_lifecycle_ota_dropin"].get("exists"):
        bota08_gaps.append("broker_cert_lifecycle_dropin_not_installed")

    blockers: list[str] = []
    broker_containers = services_docker["broker"]["containers"]
    if len(broker_containers) != 1:
        blockers.append("broker_running_count_not_1")
    elif broker_containers[0]["image_ref"] != EXPECTED_PREDECESSOR_BROKER_REF:
        blockers.append(
            f"broker_image_unexpected:{broker_containers[0]['image_ref']}"
        )
    if services_docker["broker"]["stopped_residue_count"] != 0:
        blockers.append("broker_stopped_residue_present")
    if not broker_data["owner_expected_1883"] or not broker_data["mode_safe"]:
        blockers.append("broker_data_dir_owner_or_mode_invalid")
    if broker_data["symlink_count"] != 0 or broker_data["non_regular_count"] != 0:
        blockers.append("broker_data_dir_unsafe_entries")
    if root_available_bytes < combined_required_bytes:
        blockers.append("root_free_space_insufficient")
    if systemd_status["n3wfc4-broker-ingress-guard.service"]["active"] != "active":
        blockers.append("ingress_guard_inactive")
    if systemd_status["n3wfc4-broker-certificate-lifecycle.service"]["active"] == "active":
        blockers.append("cert_lifecycle_currently_running")
    if not listeners["loopback_1883_only"] or not listeners["expected_counts_match"]:
        blockers.append("listeners_unexpected")
    if not tls_info["openssl_verify_ok"]:
        blockers.append("tls_cert_chain_verify_failed")
    if (
        ha_tx_before.get("exists")
        and ha_tx_before.get("status") not in {"COMMITTED", "ROLLED_BACK"}
    ):
        blockers.append("ha_tx_non_terminal")
    if (
        updater_state["broker_upgrade"].get("exists")
        and updater_state["broker_upgrade"].get("status")
        not in {"COMMITTED", "ROLLED_BACK"}
    ):
        blockers.append("broker_tx_non_terminal")

    report = {
        "schema": "gh.n3w-t1-broker-ota-bota07-readonly-preflight/1",
        "hostname": socket.gethostname(),
        "host_ed25519_fingerprint": fp_tokens[1],
        "compose_env_allowlisted": env_values,
        "compose_broker_template": compose_broker,
        "candidate_compose_broker_template": candidate_compose_broker,
        "broker_binding_mode": broker_binding_mode,
        "docker_services": services_docker,
        "docker_broker_images": broker_images,
        "docker_volumes": {
            "count": len(docker_volumes),
            "names": docker_volumes,
        },
        "broker_data_dir": broker_data,
        "root_filesystem": {
            "block_size": root_block,
            "available_bytes": root_available_bytes,
            "available_gib": round(root_available_bytes / (1024**3), 3),
            "target_load_required_bytes": target_load_required_bytes,
            "backup_required_bytes": backup_required_bytes,
            "combined_required_bytes": combined_required_bytes,
            "capacity_pass": root_available_bytes >= combined_required_bytes,
        },
        "systemd_units": systemd_status,
        "ingress_guard_rules": ingress_guard_rules,
        "cert_lifecycle_lock_meta": cert_lock_meta,
        "dropins": dropins,
        "ha_recovery_pyz": {
            **pyz_before,
            "matches_r8v13_14_live": pyz_before.get("sha256")
            == EXPECTED_R8V13_14_LIVE_PYZ_SHA256,
            "matches_bota06_candidate": pyz_before.get("sha256")
            == EXPECTED_BOTA06_CANDIDATE_PYZ_SHA256,
        },
        "updater_state": updater_state,
        "listeners": listeners,
        "tls": tls_info,
        "mosquitto_conf": mosquitto_conf_meta,
        "bota08_prerequisite_gaps": bota08_gaps,
        "hard_blockers": blockers,
        "t1_mutation": False,
        "result": (
            "BOTA07_SPARE_T1_READONLY_PREFLIGHT_PASS"
            if not blockers
            else "BOTA07_SPARE_T1_READONLY_PREFLIGHT_BLOCKED"
        ),
    }

    print(json.dumps(report, indent=2, sort_keys=True))
    print(f"HOST_ED25519_FINGERPRINT={fp_tokens[1]}")
    print(f"GH_BROKER_IMAGE={env_values.get('GH_BROKER_IMAGE') or '<ABSENT>'}")
    print(f"BROKER_BINDING_MODE={broker_binding_mode}")
    print(
        f"RUNNING_BROKER_IMAGE={broker_containers[0]['image_ref'] if broker_containers else '<NONE>'}"
    )
    print(f"BROKER_DATA_TOTAL_BYTES={broker_data['total_bytes']}")
    print(
        f"BROKER_DATA_OWNER_MODE={broker_data['uid']}:{broker_data['gid']}:{broker_data['mode']}"
    )
    print(
        f"ROOT_AVAILABLE_BYTES={root_available_bytes} ({report['root_filesystem']['available_gib']} GiB)"
    )
    print(f"DOCKER_VOLUME_COUNT={len(docker_volumes)}")
    print(f"LIVE_HA_RECOVERY_PYZ_SHA256={pyz_before.get('sha256', '<MISSING>')}")
    print(f"BOTA08_PREREQUISITE_GAPS={','.join(bota08_gaps) if bota08_gaps else 'NONE'}")
    print(f"HARD_BLOCKERS={','.join(blockers) if blockers else 'NONE'}")
    print("T1_MUTATION=false")
    print(f"RESULT={report['result']}")
    return 0 if not blockers else 3


def _docker_save_supports_platform() -> bool:
    res = run_cmd(("docker", "save", "--help"), check=False, timeout=30)
    return b"--platform" in (res.stdout + res.stderr)


def build_broker_target_manifest(
    *,
    target_image_ref: str,
    target_archive_sha256: str,
    artifact_id: int,
    artifact_name: str,
    compat_review_sha256: str = EXPECTED_COMPAT_REVIEW_SHA256,
) -> dict[str, Any]:
    return {
        "schema": "gh.n3w-t1-core-updater-target/2",
        "component": "broker",
        "mutation_profile": "IMAGE_ONLY_V1",
        "target_image_ref": target_image_ref,
        "target_platform": "linux/arm64",
        "target_archive_sha256": target_archive_sha256,
        "artifact_identity": {
            "artifact_id": artifact_id,
            "artifact_digest_sha256": target_archive_sha256,
            "artifact_name": artifact_name,
        },
        "expected_predecessor_image_ref": EXPECTED_PREDECESSOR_BROKER_REF,
        "rollback_compatible": True,
        "compatibility_evidence": {
            "schema": "gh.n3w-t1-core-updater-compatibility/1",
            "mutation_profile": "IMAGE_ONLY_V1",
            "peer_contracts_compatible": True,
            "persistent_schema_compatible": True,
            "review_evidence_sha256": compat_review_sha256,
        },
        "a1_classification_sha256": A1_CLASSIFICATION_SHA256,
    }


def run_freeze_broker_target(
    *,
    repo: Path,
    output_tar: Path,
    upstream_ref: str,
    skip_pull: bool,
    write_manifest: bool,
    artifact_id: int,
) -> int:
    """Mac-local ARM64 eclipse-mosquitto:2.1.4-alpine export, KF-106 verify & manifest freeze."""
    verify_compatibility_review(repo)
    tools_dir = repo / "tools"
    if str(tools_dir) not in sys.path:
        sys.path.insert(0, str(tools_dir))
    from n3w_t1_core_updater_v2_common import ComponentTarget
    from n3w_t1_portable_image_identity import (
        parse_image_archive,
        parse_verified_load_archive,
        verify_runtime_document,
    )

    if not skip_pull:
        run_cmd(
            ("docker", "pull", "--platform", "linux/arm64", upstream_ref),
            timeout=300,
        )

    inspect_raw = run_cmd(("docker", "image", "inspect", upstream_ref), timeout=30).stdout
    inspect_docs = json.loads(inspect_raw)
    if not isinstance(inspect_docs, list) or len(inspect_docs) != 1:
        raise GateError("upstream_image_inspect_invalid")
    img_doc = inspect_docs[0]
    if img_doc.get("Os") != "linux" or img_doc.get("Architecture") != "arm64":
        raise GateError(
            f"upstream_image_platform_mismatch:{img_doc.get('Os')}/{img_doc.get('Architecture')}"
        )

    # Verify in-container invariants (version 2.1.4, dynamic security plugin, uid/gid 1883)
    probe_cmd = (
        "docker",
        "run",
        "--rm",
        "--platform",
        "linux/arm64",
        "--entrypoint",
        "/bin/sh",
        upstream_ref,
        "-c",
        "set -e; test -f /usr/lib/mosquitto_dynamic_security.so; "
        "test $(id -u mosquitto) -eq 1883; test $(id -g mosquitto) -eq 1883; "
        "(mosquitto -h 2>&1 || true) | head -n 1",
    )
    probe_out = (
        run_cmd(probe_cmd, timeout=60).stdout.decode("utf-8", "replace").strip()
    )
    if "2.1.4" not in probe_out:
        raise GateError(f"upstream_mosquitto_version_unexpected:{probe_out[:120]}")

    # Derive deterministic 8-char digest suffix from RepoDigests or image Id
    digest_hex = ""
    for rd in img_doc.get("RepoDigests") or []:
        match = DIGEST_RE.search(str(rd))
        if match:
            digest_hex = match.group(1)
            break
    if not digest_hex:
        match = DIGEST_RE.search(str(img_doc.get("Id", "")))
        if match:
            digest_hex = match.group(1)
    if not digest_hex:
        raise GateError("upstream_image_digest_missing")

    digest8 = digest_hex[:8]
    target_image_ref = f"local/n3w-mosquitto:2.1.4-{digest8}"
    run_cmd(("docker", "tag", upstream_ref, target_image_ref), timeout=30)

    output_tar.parent.mkdir(parents=True, exist_ok=True)
    save_cmd = ["docker", "save"]
    if _docker_save_supports_platform():
        save_cmd.extend(["--platform", "linux/arm64"])
    save_cmd.extend(["-o", str(output_tar), target_image_ref])
    run_cmd(save_cmd, timeout=300)

    archive_sha256 = sha256_file(output_tar)
    archive_size = output_tar.stat().st_size

    identity = parse_image_archive(
        output_tar,
        expected_archive_sha256=archive_sha256,
        expected_archive_size_bytes=archive_size,
        expected_tag=target_image_ref,
        platform_os="linux",
        platform_architecture="arm64",
    )
    with output_tar.open("rb") as stream:
        parse_verified_load_archive(
            stream,
            archive_sha256=archive_sha256,
            archive_size_bytes=archive_size,
            expected_tag=target_image_ref,
        )
    tagged_doc = json.loads(
        run_cmd(("docker", "image", "inspect", target_image_ref), timeout=30).stdout
    )[0]
    verdict = verify_runtime_document(identity, tagged_doc)
    if verdict.status != "VERIFIED":
        raise GateError(f"portable_identity_verify_failed:{verdict.reason}")

    artifact_name = f"n3w-t1-broker-2.1.4-arm64-{digest8}"
    manifest_doc = build_broker_target_manifest(
        target_image_ref=target_image_ref,
        target_archive_sha256=archive_sha256,
        artifact_id=artifact_id,
        artifact_name=artifact_name,
    )
    ComponentTarget.from_document(manifest_doc)

    manifest_path = repo / TARGET_MANIFEST_REL
    if write_manifest:
        manifest_path.write_text(
            json.dumps(manifest_doc, indent=2) + "\n", encoding="utf-8"
        )

    summary = {
        "upstream_ref": upstream_ref,
        "mosquitto_version_line": probe_out,
        "target_image_ref": target_image_ref,
        "target_archive_path": str(output_tar),
        "target_archive_size_bytes": archive_size,
        "target_archive_sha256": archive_sha256,
        "portable_identity": identity.to_dict(),
        "runtime_verdict": verdict.to_dict(),
        "manifest_path": str(manifest_path),
        "manifest_written": write_manifest,
        "manifest_document": manifest_doc,
        "t1_mutation": False,
        "result": "BOTA07_BROKER_TARGET_FROZEN_PASS",
    }
    print(json.dumps(summary, indent=2, sort_keys=True))
    print(f"TARGET_IMAGE_REF={target_image_ref}")
    print(f"TARGET_ARCHIVE_SHA256={archive_sha256}")
    print(f"TARGET_ARCHIVE_SIZE_BYTES={archive_size}")
    print(f"PORTABLE_REPRESENTATION={identity.representation}")
    print(f"MANIFEST_WRITTEN={str(write_manifest).lower()}")
    print("T1_MUTATION=false")
    print("RESULT=BOTA07_BROKER_TARGET_FROZEN_PASS")
    return 0


def _ssh_exec_self(ssh_target: str, tar_size_bytes: int) -> int:
    script_bytes = Path(__file__).read_bytes()
    remote_cmd = (
        f"/usr/bin/python3 - --remote-preflight --tar-size-bytes {tar_size_bytes}"
    )
    command = ("ssh", *_ssh_options(), ssh_target, remote_cmd)
    sys.stdout.flush()
    result = subprocess.run(command, input=script_bytes, check=False, timeout=240)
    return result.returncode


def run_local_driver(repo: Path, tar_size_bytes: int) -> int:
    ssh_target = os.environ.get(SSH_TARGET_ENV, "").strip()
    if not ssh_target:
        raise GateError(f"ssh_target_required:{SSH_TARGET_ENV}")
    verify_compatibility_review(repo)
    print(f"COMPAT_REVIEW_SHA256={EXPECTED_COMPAT_REVIEW_SHA256}")
    target_path = repo / TARGET_MANIFEST_REL
    if target_path.is_file() and not target_path.is_symlink():
        doc = json.loads(target_path.read_text(encoding="utf-8"))
        print("TARGET_MANIFEST_PRESENT=true")
        print(f"TARGET_MANIFEST_IMAGE_REF={doc.get('target_image_ref', '')}")
        print(
            f"TARGET_MANIFEST_ARCHIVE_SHA256={doc.get('target_archive_sha256', '')}",
            flush=True,
        )
    else:
        print("TARGET_MANIFEST_PRESENT=false", flush=True)
    return _ssh_exec_self(ssh_target, tar_size_bytes)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="BOTA-07 strictly read-only spare T1 Broker preflight & Mac ARM64 target freeze"
    )
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path(__file__).resolve().parents[4]
        if len(Path(__file__).resolve().parents) >= 5
        else Path.cwd(),
    )
    parser.add_argument("--remote-preflight", action="store_true")
    parser.add_argument(
        "--tar-size-bytes",
        type=int,
        default=CONSERVATIVE_BROKER_TAR_BYTES,
    )
    parser.add_argument("--freeze-broker-target", action="store_true")
    parser.add_argument("--output-tar", type=Path)
    parser.add_argument("--upstream-ref", default=EXPECTED_UPSTREAM_TAG)
    parser.add_argument("--skip-pull", action="store_true")
    parser.add_argument("--write-manifest", action="store_true")
    parser.add_argument("--artifact-id", type=int, default=2026112701)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.remote_preflight:
            return run_remote_preflight(tar_size_bytes=args.tar_size_bytes)
        if args.freeze_broker_target:
            if args.output_tar is None:
                raise GateError("output_tar_required")
            return run_freeze_broker_target(
                repo=args.repo,
                output_tar=args.output_tar,
                upstream_ref=args.upstream_ref,
                skip_pull=args.skip_pull,
                write_manifest=args.write_manifest,
                artifact_id=args.artifact_id,
            )
        return run_local_driver(args.repo, args.tar_size_bytes)
    except GateError as error:
        print(f"GATE_STOP={error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
