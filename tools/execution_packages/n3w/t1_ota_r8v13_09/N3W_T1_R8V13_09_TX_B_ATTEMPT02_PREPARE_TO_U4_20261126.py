#!/usr/bin/env python3
"""Controlled R8V13-09 fresh transaction B Attempt 02 PREPARE executor (2026.10.0 -> 2026.10.4 to U4).

Runs after KF-156 + KF-157 live ha-recovery.pyz replacement (0357cdd2...).
Strictly bound to chrenguo-stack/HomeAssistant_Anti and exact frozen target
infra/n3w-t1/upgrades/homeassistant-2026.10.4.json (eba1da95..., 835,309,535 bytes).

Mandatory stop boundary: U4_READY_TO_INSTALL.
Never replays terminal transaction A (86b2fb28...) or terminal transaction B Attempt 01 (c6f8f9a0...),
never submits INSTALL intent, never issues INSTALL authority for Attempt 02,
never stops or restarts HA/Manager/Broker, never loads 2026.10.4 into Docker,
never deletes USB history, and never reboots the host.

Local Mac driver uses Python 3.9+ stdlib only.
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
from dataclasses import dataclass
from pathlib import Path
from typing import Any

APPROVAL_ENV = "N3W_T1_R8V13_09_TX_B_ATTEMPT02_PREPARE_APPROVED"
SSH_TARGET_ENV = "N3W_T1_SSH_TARGET"
SSH_CONTROL_PATH_ENV = "N3W_T1_SSH_CONTROL_PATH"
ARTIFACT_ZIP_ENV = "N3W_T1_R8V13_09_ARTIFACT_ZIP"
ALLOWED_REPO_SLUG = "chrenguo-stack/HomeAssistant_Anti"

TARGET_MANIFEST_REL = "infra/n3w-t1/upgrades/homeassistant-2026.10.4.json"
EXPECTED_TARGET_MANIFEST_BLOB = "6966b4fe4d7620ccc436643cc840da9ae95e6010"
RELEASE_IDENTITY = "homeassistant-r8-v13-2026.10.4"
TARGET_VERSION = "2026.10.4"
EXPECTED_TARGET_REF = "local/n3w-homeassistant:2026.10.4-5881590f"
EXPECTED_PREDECESSOR_REF = "local/n3w-homeassistant:2026.10.0-0c73235a"
EXPECTED_PREDECESSOR_ID = (
    "sha256:c261fa53f30508951833492ba2a19af6cfbb6aa8f2806b531d8f5c6599265306"
)
EXPECTED_MANAGER_REF = "local/greenhouse-manager:fresh-1cae18039eee"
EXPECTED_BROKER_REF = "local/n3w-mosquitto:2.1.2-3184566d"

DEFAULT_ARTIFACT_ZIP_NAME = (
    "n3w-t1-core-updater-homeassistant-2026.10.4-arm64-"
    "fb7cfc857003ace3d368521d76ca2320ba399736.zip"
)
EXPECTED_FROZEN_ZIP_SHA256 = (
    "df95749cec1e48796d2cf3241d19739601fe7be78c48638284d10eec786e4fd2"
)
EXPECTED_ARCHIVE_MEMBER = "homeassistant-arm64.tar.gz"
EXPECTED_FROZEN_ARCHIVE_SHA256 = (
    "eba1da958fc9c759c30d1cb34445c364e895bcd8d5e6c0d8392ab6849ece9973"
)
EXPECTED_FROZEN_ARCHIVE_SIZE = 835309535

EXPECTED_HOST_ED25519_FINGERPRINT = (
    "SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE"
)
EXPECTED_LIVE_PYZ_SHA256 = (
    "0357cdd27139aad8fbb768d59e69ae5b6ec45cacc2a0b7603ff0c7a3140c28c3"
)
EXPECTED_TX_A_ID = (
    "86b2fb28429672f6bd27269a62549d774e50814e1e428d6a79a8de531eb0cea0"
)
EXPECTED_PRIOR_TX_B1_ID = (
    "c6f8f9a04f04215a894cb47f0c07f87e125c35e841394de006e3bbee56cc10fb"
)
EXPECTED_PRIOR_TX_B1_FILE_SHA256 = (
    "ab3ae24fbc830676cd17df09795f7c1ba23eeced25ba1f73fea291290e7cbb5b"
)
EXPECTED_LIVE_2026_10_0_LAUNCH_SHA256 = (
    "6df314ff886a9960c1ee9c52928391d4d36cc288242425bccb16ad1c00c8209d"
)
EXPECTED_USB_UUID = "b72ac2fc-79a0-4fb8-888e-f35b0114f959"
AUTHORITY_TTL_SECONDS = 21600

LIVE_PYZ = Path("/opt/n3w-t1-core-updater/ha-recovery.pyz")
UPDATER_STATE_ROOT = Path("/var/lib/n3w-t1-core-updater")
TX_FILE = UPDATER_STATE_ROOT / "homeassistant-usb-upgrade.json"
HOST_ED25519_PUB = Path("/etc/ssh/ssh_host_ed25519_key.pub")
REMOTE_STAGE_DIR = Path("/var/tmp/n3w-r8v13-09-tx-b-attempt02-prepare-20261126")

SSH_OPTIONS = (
    "-o",
    "StrictHostKeyChecking=yes",
    "-o",
    "ConnectTimeout=15",
    "-o",
    "ServerAliveInterval=30",
    "-o",
    "ServerAliveCountMax=60",
)

REMOTE_PREMUTATION_SCRIPT = r"""
import json
import os
import sys
from pathlib import Path

live_pyz = sys.argv[1]
tx_path = Path(sys.argv[2])
expected_pred_ref = sys.argv[3]
expected_pred_id = sys.argv[4]
expected_target_ref = sys.argv[5]
expected_mgr_ref = sys.argv[6]
expected_broker_ref = sys.argv[7]
expected_launch_sha = sys.argv[8]
expected_usb_uuid = sys.argv[9]
expected_tx_a_id = sys.argv[10]
expected_prior_tx_b1_id = sys.argv[11]
archive_size = int(sys.argv[12])

sys.path.insert(0, live_pyz)
from n3w_t1_core_updater_ha_recovery_startup import LocalHaPredecessorRuntime
from n3w_t1_core_updater_ha_usb_state import validate_transaction_document
from n3w_t1_portable_image_identity import observe_docker_image

tx = validate_transaction_document(json.loads(tx_path.read_text(encoding="utf-8")))
if (
    tx.get("transaction_id_sha256") != expected_prior_tx_b1_id
    or tx.get("status") != "ROLLED_BACK"
    or tx.get("phase") != "U13B_ROLLED_BACK"
    or tx.get("recovery_required") is not False
    or tx.get("failure_code") is not None
):
    raise SystemExit("prior_tx_b1_terminal_prestate_drift")

runtime = LocalHaPredecessorRuntime()
runtime.require_recovery_install()
binding, origins = runtime._restart_binding()
if binding["launch_sha256"] != expected_launch_sha:
    raise SystemExit(f"live_launch_sha_drift:{binding['launch_sha256']}")
for comp, ref in (
    ("homeassistant", expected_pred_ref),
    ("manager", expected_mgr_ref),
    ("broker", expected_broker_ref),
):
    if binding["images"][comp]["reference"] != ref:
        raise SystemExit(f"runtime_ref_drift:{comp}")
if binding["images"]["homeassistant"]["runtime_id"] != expected_pred_id:
    raise SystemExit("runtime_ha_id_drift")
if runtime.image_binding_modes_v2().get("homeassistant") != "dynamic":
    raise SystemExit("ha_binding_mode_not_dynamic")
if runtime.component_container_residue("homeassistant"):
    raise SystemExit("ha_container_residue_present")

obs_target = observe_docker_image(
    expected_target_ref,
    runner=lambda argv, **kw: runtime._run(argv, timeout=kw["timeout"], check=False),
)
if obs_target.status != "NOT_FOUND":
    raise SystemExit("target_2026_10_4_already_present")

self_test = runtime.acceptance_observer().run_monitoring_self_test()
if self_test.verdict != "PASS" or not self_test.sha256:
    raise SystemExit("premutation_self_test_failed")

mount = runtime._original_mountpoint(expected_usb_uuid)
if not (mount / "N3W-OTA" / expected_tx_a_id).is_dir():
    raise SystemExit("tx_a_usb_dir_missing")
if not (mount / "N3W-OTA" / expected_prior_tx_b1_id).is_dir():
    raise SystemExit("tx_b1_usb_dir_missing")

root_vfs = os.statvfs("/")
root_avail = root_vfs.f_bavail * root_vfs.f_frsize
if root_avail < (archive_size * 2 + 128 * 1024 * 1024):
    raise SystemExit(f"root_space_insufficient_for_stage_and_spool:{root_avail}")

usb_vfs = os.statvfs(mount)
usb_avail = usb_vfs.f_bavail * usb_vfs.f_frsize
if usb_avail < (archive_size + 3 * 1024**3):
    raise SystemExit(f"usb_space_insufficient_precheck:{usb_avail}")

print(
    json.dumps(
        {
            "live_launch_sha256": binding["launch_sha256"],
            "premutation_self_test_sha256": self_test.sha256,
            "usb_mount": str(mount),
            "usb_available_bytes": usb_avail,
            "root_available_bytes": root_avail,
        },
        sort_keys=True,
    )
)
"""

REMOTE_FINAL_U4_VERIFY_SCRIPT = r"""
import hashlib
import json
import os
import sys
from pathlib import Path

live_pyz = sys.argv[1]
tx_path = Path(sys.argv[2])
state_root = Path(sys.argv[3])
expected_tx_a_id = sys.argv[4]
expected_prior_tx_b1_id = sys.argv[5]
expected_pred_ref = sys.argv[6]
expected_target_ref = sys.argv[7]
expected_target_sha = sys.argv[8]
expected_target_size = int(sys.argv[9])
expected_launch_sha = sys.argv[10]
expected_usb_uuid = sys.argv[11]

sys.path.insert(0, live_pyz)
from n3w_t1_core_updater_ha_recovery_startup import (
    INSTALL_AUTHORITY_FILE,
    LocalHaPredecessorRuntime,
    requested_install_binding_sha256,
)
from n3w_t1_core_updater_ha_usb_state import validate_transaction_document
from n3w_t1_portable_image_identity import observe_docker_image

tx_raw = tx_path.read_bytes()
tx = validate_transaction_document(json.loads(tx_raw.decode("utf-8")))
tx_b2_id = tx["transaction_id_sha256"]
if tx_b2_id in {expected_tx_a_id, expected_prior_tx_b1_id}:
    raise SystemExit("tx_b2_reused_historical_tx_id")
if tx.get("status") != "ACTIVE" or tx.get("phase") != "U4_READY_TO_INSTALL":
    raise SystemExit(f"tx_b2_not_u4:{tx.get('status')}:{tx.get('phase')}")
if (
    tx.get("current_image_ref") != expected_pred_ref
    or tx.get("target_image_ref") != expected_target_ref
    or tx.get("usb_binding_mode") != "existing_filesystem"
    or tx.get("usb_filesystem_uuid") != expected_usb_uuid
    or tx.get("target_artifact_verified") is not True
    or tx.get("recovery_required") is not False
    or tx.get("failure_code") is not None
    or tx.get("authorization_claimed") is not False
    or tx.get("authorization_consumed") is not False
    or tx.get("authorization_id_sha256") is not None
    or "predecessor_start" in tx
):
    raise SystemExit("tx_b2_u4_invariants_drift")

materials = tx.get("prepared_image_materials") or {}
tm = materials.get("target") or {}
pm = materials.get("predecessor") or {}
if (
    tm.get("image_ref") != expected_target_ref
    or tm.get("archive_sha256") != expected_target_sha
    or tm.get("archive_size_bytes") != expected_target_size
    or tm.get("verified") is not True
    or tm.get("fsynced") is not True
):
    raise SystemExit("tx_b2_prepared_target_drift")
if (
    pm.get("image_ref") != expected_pred_ref
    or pm.get("verified") is not True
    or pm.get("fsynced") is not True
):
    raise SystemExit("tx_b2_prepared_predecessor_drift")

spool = state_root / f"ha-target-{expected_target_sha}.tar"
if spool.exists():
    raise SystemExit("internal_target_spool_not_retired")

runtime = LocalHaPredecessorRuntime()
obs_target = observe_docker_image(
    expected_target_ref,
    runner=lambda argv, **kw: runtime._run(argv, timeout=kw["timeout"], check=False),
)
if obs_target.status != "NOT_FOUND":
    raise SystemExit("target_2026_10_4_unexpectedly_loaded")

binding = runtime.capture_start_binding(tx)
if binding["launch_sha256"] != expected_launch_sha:
    raise SystemExit("post_prepare_launch_sha_drift")
self_test = runtime.acceptance_observer().run_monitoring_self_test()
if self_test.verdict != "PASS" or not self_test.sha256:
    raise SystemExit("post_prepare_self_test_failed")

mount = runtime._original_mountpoint(expected_usb_uuid)
if not (mount / "N3W-OTA" / expected_tx_a_id).is_dir():
    raise SystemExit("tx_a_usb_dir_lost")
if not (mount / "N3W-OTA" / expected_prior_tx_b1_id).is_dir():
    raise SystemExit("tx_b1_usb_dir_lost")
if not (mount / "N3W-OTA" / tx_b2_id / "target.tar").is_file():
    raise SystemExit("tx_b2_usb_target_missing")
if not (mount / "N3W-OTA" / tx_b2_id / "predecessor.tar").is_file():
    raise SystemExit("tx_b2_usb_predecessor_missing")

install_binding = requested_install_binding_sha256(tx)
install_auth_path = state_root / INSTALL_AUTHORITY_FILE
install_auth_state = "ABSENT"
if install_auth_path.exists():
    old_inst = json.loads(install_auth_path.read_text(encoding="utf-8"))
    if old_inst.get("binding_sha256") == install_binding:
        raise SystemExit("stale_install_authority_collides_with_tx_b2")
    install_auth_state = "OLD_TERMINAL_ONLY"

usb_vfs = os.statvfs(mount)
root_vfs = os.statvfs("/")

print(
    json.dumps(
        {
            "tx_b2_id": tx_b2_id,
            "tx_b2_file_sha256": hashlib.sha256(tx_raw).hexdigest(),
            "tx_b2_install_binding_sha256": install_binding,
            "prepared_target_sha256": tm["archive_sha256"],
            "prepared_target_size": tm["archive_size_bytes"],
            "prepared_predecessor_sha256": pm["archive_sha256"],
            "prepared_predecessor_size": pm["archive_size_bytes"],
            "usb_capacity_events": tx.get("usb_capacity_events") or [],
            "final_launch_sha256": binding["launch_sha256"],
            "final_self_test_sha256": self_test.sha256,
            "install_authority_residue": install_auth_state,
            "usb_available_bytes_after": usb_vfs.f_bavail * usb_vfs.f_frsize,
            "root_available_bytes_after": root_vfs.f_bavail * root_vfs.f_frsize,
        },
        sort_keys=True,
    )
)
"""


class GateError(RuntimeError):
    """Fail-closed gate error."""


@dataclass(frozen=True)
class RemotePaths:
    live_pyz: Path = LIVE_PYZ
    state_root: Path = UPDATER_STATE_ROOT
    tx_file: Path = TX_FILE
    host_ed25519_pub: Path = HOST_ED25519_PUB
    stage_dir: Path = REMOTE_STAGE_DIR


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


def build_approved_manifest_bytes(repo: Path) -> tuple[bytes, str]:
    require_authorized_repo(repo)
    target_path = repo / TARGET_MANIFEST_REL
    if not target_path.is_file() or target_path.is_symlink():
        raise GateError("target_manifest_missing")
    blob = (
        run_cmd(("git", "-C", str(repo), "hash-object", TARGET_MANIFEST_REL), timeout=30)
        .stdout.decode("utf-8", "replace")
        .strip()
    )
    if blob != EXPECTED_TARGET_MANIFEST_BLOB:
        raise GateError(f"target_manifest_blob_drift:{blob}")
    target = json.loads(target_path.read_text(encoding="utf-8"))
    if (
        target.get("component") != "homeassistant"
        or target.get("target_image_ref") != EXPECTED_TARGET_REF
        or target.get("expected_predecessor_image_ref") != EXPECTED_PREDECESSOR_REF
        or target.get("target_archive_sha256") != EXPECTED_FROZEN_ARCHIVE_SHA256
        or target.get("target_platform") != "linux/arm64"
    ):
        raise GateError("target_manifest_content_drift")

    envelope = {
        "schema": "gh.n3w-t1-ota-approved-manifest/1",
        "approval_status": "APPROVED",
        "signature_status": "VERIFIED",
        "validity_status": "VALID",
        "verification_status": "PASS",
        "release_identity": RELEASE_IDENTITY,
        "version": TARGET_VERSION,
        "target_archive_size_bytes": EXPECTED_FROZEN_ARCHIVE_SIZE,
        "target": target,
    }
    raw = (json.dumps(envelope, sort_keys=True, separators=(",", ":")) + "\n").encode(
        "utf-8"
    )
    return raw, sha256_bytes(raw)


def extract_and_verify_frozen_archive(artifact_zip: Path, dest_dir: Path) -> Path:
    if not artifact_zip.is_file() or artifact_zip.is_symlink():
        raise GateError(f"artifact_zip_missing:{artifact_zip}")
    if sha256_file(artifact_zip) != EXPECTED_FROZEN_ZIP_SHA256:
        raise GateError("artifact_zip_sha256_drift")
    out_path = dest_dir / EXPECTED_ARCHIVE_MEMBER
    with zipfile.ZipFile(artifact_zip, "r") as zf:
        if EXPECTED_ARCHIVE_MEMBER not in zf.namelist():
            raise GateError("artifact_zip_archive_member_missing")
        digest = hashlib.sha256()
        total = 0
        with zf.open(EXPECTED_ARCHIVE_MEMBER, "r") as src, out_path.open("wb") as dst:
            while True:
                block = src.read(1024 * 1024)
                if not block:
                    break
                dst.write(block)
                digest.update(block)
                total += len(block)
    os.chmod(out_path, 0o600)
    if total != EXPECTED_FROZEN_ARCHIVE_SIZE:
        raise GateError(f"extracted_archive_size_drift:{total}")
    if digest.hexdigest() != EXPECTED_FROZEN_ARCHIVE_SHA256:
        raise GateError("extracted_archive_sha256_drift")
    return out_path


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


def _wait_until_u4(
    tx_file: Path,
    tx_id: str,
    *,
    timeout_seconds: int = 2400,
    poll_interval: float = 5.0,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        doc = json.loads(tx_file.read_text(encoding="utf-8"))
        if doc.get("transaction_id_sha256") != tx_id:
            raise GateError("tx_b2_id_drift_while_waiting_u4")
        if doc.get("phase") == "U4_READY_TO_INSTALL" and doc.get("status") == "ACTIVE":
            return doc
        if doc.get("status") != "ACTIVE" or doc.get("failure_code") is not None:
            raise GateError(
                f"tx_b2_prepare_stopped:{doc.get('status')}:{doc.get('phase')}:{doc.get('failure_code')}"
            )
        time.sleep(poll_interval)
    raise GateError("tx_b2_prepare_u4_wait_timeout")


def run_remote_precheck(
    *,
    paths: RemotePaths = RemotePaths(),
    require_root: bool = True,
) -> int:
    if require_root and os.geteuid() != 0:
        raise GateError("root_required")
    fingerprint = _verify_host_fingerprint(paths)
    if sha256_file(paths.live_pyz) != EXPECTED_LIVE_PYZ_SHA256:
        raise GateError("live_pyz_digest_drift")
    if sha256_file(paths.tx_file) != EXPECTED_PRIOR_TX_B1_FILE_SHA256:
        raise GateError("prior_tx_b1_file_sha256_drift")

    res = run_cmd(
        (
            "/usr/bin/python3",
            "-I",
            "-c",
            REMOTE_PREMUTATION_SCRIPT,
            str(paths.live_pyz),
            str(paths.tx_file),
            EXPECTED_PREDECESSOR_REF,
            EXPECTED_PREDECESSOR_ID,
            EXPECTED_TARGET_REF,
            EXPECTED_MANAGER_REF,
            EXPECTED_BROKER_REF,
            EXPECTED_LIVE_2026_10_0_LAUNCH_SHA256,
            EXPECTED_USB_UUID,
            EXPECTED_TX_A_ID,
            EXPECTED_PRIOR_TX_B1_ID,
            str(EXPECTED_FROZEN_ARCHIVE_SIZE),
        ),
        check=False,
        timeout=180,
    )
    if res.returncode != 0:
        detail = (res.stderr or res.stdout).decode("utf-8", "replace").strip()
        raise GateError(f"premutation_check_failed:{detail[:240]}")
    info = json.loads(res.stdout.decode("utf-8"))
    print(f"HOST_ED25519_FINGERPRINT={fingerprint}")
    print(f"LIVE_RECOVERY_PYZ_SHA256={EXPECTED_LIVE_PYZ_SHA256}")
    print(f"PREMUTATION_LAUNCH_SHA256={info['live_launch_sha256']}")
    print(f"PREMUTATION_SELF_TEST_SHA256={info['premutation_self_test_sha256']}")
    print(f"PREMUTATION_USB_MOUNT={info['usb_mount']}")
    print(f"PREMUTATION_USB_AVAILABLE_BYTES={info['usb_available_bytes']}")
    print(f"PREMUTATION_ROOT_AVAILABLE_BYTES={info['root_available_bytes']}")
    print("PREMUTATION_REBIND=PASS", flush=True)
    return 0


def run_remote_prepare_u4(
    manifest_sha256: str,
    *,
    paths: RemotePaths = RemotePaths(),
    require_root: bool = True,
) -> int:
    if require_root and os.geteuid() != 0:
        raise GateError("root_required")
    _verify_host_fingerprint(paths)
    if sha256_file(paths.live_pyz) != EXPECTED_LIVE_PYZ_SHA256:
        raise GateError("live_pyz_digest_drift")
    if sha256_file(paths.tx_file) != EXPECTED_PRIOR_TX_B1_FILE_SHA256:
        raise GateError("prior_tx_b1_file_sha256_drift")

    stage_stat = paths.stage_dir.lstat()
    if (
        not stat.S_ISDIR(stage_stat.st_mode)
        or (require_root and stage_stat.st_uid != 0)
        or (stage_stat.st_mode & 0o077)
    ):
        raise GateError("remote_stage_dir_invalid")

    staged_manifest = paths.stage_dir / "approved-homeassistant.json"
    staged_archive = paths.stage_dir / EXPECTED_ARCHIVE_MEMBER
    if not staged_manifest.is_file() or staged_manifest.is_symlink():
        raise GateError("staged_manifest_missing")
    if sha256_file(staged_manifest) != manifest_sha256:
        raise GateError("staged_manifest_sha256_drift")
    if not staged_archive.is_file() or staged_archive.is_symlink():
        raise GateError("staged_archive_missing")
    if staged_archive.lstat().st_size != EXPECTED_FROZEN_ARCHIVE_SIZE:
        raise GateError("staged_archive_size_drift")
    if sha256_file(staged_archive) != EXPECTED_FROZEN_ARCHIVE_SHA256:
        raise GateError("staged_archive_sha256_drift")

    expires_at = int(time.time()) + AUTHORITY_TTL_SECONDS

    print("PHASE=MATERIALIZE_CANDIDATE", flush=True)
    mat_res = run_cmd(
        (
            "/usr/bin/python3",
            "-I",
            str(paths.live_pyz),
            "materialize-candidate",
            "--approved-manifest",
            str(staged_manifest),
            "--approved-manifest-sha256",
            manifest_sha256,
            "--target-archive",
            str(staged_archive),
            "--expires-at-unix",
            str(expires_at),
        ),
        check=False,
        timeout=900,
    )
    if mat_res.returncode != 0:
        detail = (mat_res.stderr or mat_res.stdout).decode("utf-8", "replace").strip()
        raise GateError(f"materialize_candidate_failed:{detail[:240]}")
    mat_doc = json.loads(mat_res.stdout.decode("utf-8"))
    target_source = mat_doc.get("target_source")
    if (
        mat_doc.get("status") != "CANDIDATE_MATERIALIZED"
        or mat_doc.get("release_identity") != RELEASE_IDENTITY
        or not isinstance(target_source, str)
        or not target_source.startswith("/")
    ):
        raise GateError("materialize_candidate_output_invalid")

    staged_archive.unlink(missing_ok=True)
    print("CANDIDATE_MATERIALIZED=PASS", flush=True)
    print(f"CANDIDATE_TARGET_SOURCE={target_source}", flush=True)

    print("PHASE=CREATE_FRESH_TX_B2_U1", flush=True)
    sub_res = run_cmd(
        (
            "/usr/bin/python3",
            "-I",
            str(paths.live_pyz),
            "--maintenance-submit-approved-release",
            "PREPARE",
            "--release-identity",
            RELEASE_IDENTITY,
        ),
        check=False,
        timeout=120,
    )
    if sub_res.returncode != 0:
        detail = (sub_res.stderr or sub_res.stdout).decode("utf-8", "replace").strip()
        raise GateError(f"submit_prepare_failed:{detail[:240]}")

    tx_u1 = json.loads(paths.tx_file.read_text(encoding="utf-8"))
    tx_b2_id = tx_u1.get("transaction_id_sha256")
    if (
        not isinstance(tx_b2_id, str)
        or tx_b2_id in {EXPECTED_TX_A_ID, EXPECTED_PRIOR_TX_B1_ID}
        or tx_u1.get("status") != "ACTIVE"
        or tx_u1.get("phase") != "U1_PREPARE_REQUESTED"
        or tx_u1.get("current_image_ref") != EXPECTED_PREDECESSOR_REF
        or tx_u1.get("target_image_ref") != EXPECTED_TARGET_REF
    ):
        raise GateError("fresh_tx_b2_u1_invalid")
    print(f"TRANSACTION_B2_ID={tx_b2_id}", flush=True)
    print("TRANSACTION_B2_U1=PASS", flush=True)

    print("PHASE=ISSUE_PREPARE_AUTHORITY", flush=True)
    req_path = paths.stage_dir / "prepare-authority-request.json"
    req_payload = (
        json.dumps(
            {
                "expires_at_unix": int(time.time()) + AUTHORITY_TTL_SECONDS,
                "target_source": target_source,
                "transaction_id_sha256": tx_b2_id,
                "usb_filesystem_uuid": EXPECTED_USB_UUID,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        + "\n"
    ).encode("utf-8")
    fd = os.open(req_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(req_payload)
        stream.flush()
        os.fsync(stream.fileno())

    auth_res = run_cmd(
        (
            "/usr/bin/python3",
            "-I",
            str(paths.live_pyz),
            "--issue-prepare-authority",
            str(req_path),
        ),
        check=False,
        timeout=120,
    )
    if auth_res.returncode != 0:
        detail = (auth_res.stderr or auth_res.stdout).decode("utf-8", "replace").strip()
        raise GateError(f"issue_prepare_authority_failed:{detail[:240]}")
    print("PREPARE_AUTHORITY_ISSUED=PASS", flush=True)

    print("PHASE=PREPARE_TO_U4_RUNNING", flush=True)
    prepare_started = time.monotonic()
    res_u4 = run_cmd(
        ("/usr/bin/python3", "-I", str(paths.live_pyz), "--resume-pending"),
        check=False,
        timeout=2400,
    )
    if res_u4.returncode != 0:
        detail = (res_u4.stderr or res_u4.stdout).decode("utf-8", "replace").strip()
        raise GateError(f"resume_pending_prepare_failed:{detail[:240]}")
    _wait_until_u4(paths.tx_file, tx_b2_id, timeout_seconds=2400)
    elapsed_sec = int(time.monotonic() - prepare_started)
    print(f"PREPARE_TO_U4_ELAPSED_SECONDS={elapsed_sec}", flush=True)

    print("PHASE=FINAL_U4_VERIFY", flush=True)
    ver = run_cmd(
        (
            "/usr/bin/python3",
            "-I",
            "-c",
            REMOTE_FINAL_U4_VERIFY_SCRIPT,
            str(paths.live_pyz),
            str(paths.tx_file),
            str(paths.state_root),
            EXPECTED_TX_A_ID,
            EXPECTED_PRIOR_TX_B1_ID,
            EXPECTED_PREDECESSOR_REF,
            EXPECTED_TARGET_REF,
            EXPECTED_FROZEN_ARCHIVE_SHA256,
            str(EXPECTED_FROZEN_ARCHIVE_SIZE),
            EXPECTED_LIVE_2026_10_0_LAUNCH_SHA256,
            EXPECTED_USB_UUID,
        ),
        check=False,
        timeout=180,
    )
    if ver.returncode != 0:
        detail = (ver.stderr or ver.stdout).decode("utf-8", "replace").strip()
        raise GateError(f"final_u4_verify_failed:{detail[:240]}")
    final = json.loads(ver.stdout.decode("utf-8"))

    shutil.rmtree(paths.stage_dir, ignore_errors=True)

    print(f"TRANSACTION_B2_ID={final['tx_b2_id']}")
    print(f"TRANSACTION_B2_FILE_SHA256={final['tx_b2_file_sha256']}")
    print("TRANSACTION_B2_STATUS=ACTIVE")
    print("TRANSACTION_B2_PHASE=U4_READY_TO_INSTALL")
    print(f"TRANSACTION_B2_INSTALL_BINDING_SHA256={final['tx_b2_install_binding_sha256']}")
    print(f"APPROVED_MANIFEST_SHA256={manifest_sha256}")
    print(f"PREPARED_TARGET_SHA256={final['prepared_target_sha256']}")
    print(f"PREPARED_TARGET_SIZE={final['prepared_target_size']}")
    print(f"PREPARED_PREDECESSOR_SHA256={final['prepared_predecessor_sha256']}")
    print(f"PREPARED_PREDECESSOR_SIZE={final['prepared_predecessor_size']}")
    print(
        "USB_CAPACITY_EVENTS="
        + json.dumps(final["usb_capacity_events"], sort_keys=True)
    )
    print(f"FINAL_LAUNCH_SHA256={final['final_launch_sha256']}")
    print(f"FINAL_SELF_TEST_SHA256={final['final_self_test_sha256']}")
    print(f"INSTALL_AUTHORITY_RESIDUE={final['install_authority_residue']}")
    print(f"USB_AVAILABLE_BYTES_AFTER={final['usb_available_bytes_after']}")
    print(f"ROOT_AVAILABLE_BYTES_AFTER={final['root_available_bytes_after']}")
    print("TARGET_2026_10_4_PRESENT_AFTER_PREPARE=false")
    print("HISTORICAL_TX_REPLAY=false")
    print("INSTALL_INTENT=false")
    print("INSTALL_AUTHORITY_ISSUED_FOR_TX_B2=false")
    print("HA_INSTALL_OR_CUTOVER=false")
    print("BROKER_OTA=false")
    print("HOST_REBOOT=false")
    print("MANDATORY_STOP_BOUNDARY=U4_READY_TO_INSTALL")
    print("RESULT=R8V13_09_TX_B_ATTEMPT02_PREPARE_TO_U4_PASS")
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
    ssh_target: str,
    ssh_opts: tuple[str, ...],
    local_path: Path,
    remote_path: Path,
    *,
    timeout: int = 900,
) -> None:
    remote_cmd = f"umask 077 && cat > {remote_path} && chmod 600 {remote_path}"
    with local_path.open("rb") as stream:
        subprocess.run(
            ("ssh", *ssh_opts, ssh_target, remote_cmd),
            stdin=stream,
            check=True,
            timeout=timeout,
        )


def _ssh_exec_self(
    ssh_target: str,
    ssh_opts: tuple[str, ...],
    remote_mode: str,
    config: dict[str, Any],
    *,
    timeout: int = 2700,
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
    result = subprocess.run(command, input=script_bytes, check=False, timeout=timeout)
    return result.returncode


def run_local_driver(repo: Path, artifact_zip: Path) -> int:
    if os.environ.get(APPROVAL_ENV) != "YES":
        raise GateError(f"explicit_approval_required:{APPROVAL_ENV}=YES")
    ssh_target = os.environ.get(SSH_TARGET_ENV, "").strip()
    if not ssh_target:
        raise GateError(f"ssh_target_required:{SSH_TARGET_ENV}")

    manifest_raw, manifest_sha = build_approved_manifest_bytes(repo)
    print(f"LOCAL_APPROVED_MANIFEST_SHA256={manifest_sha}")
    print(f"LOCAL_RELEASE_IDENTITY={RELEASE_IDENTITY}", flush=True)

    with tempfile.TemporaryDirectory(prefix="n3w-r8v13-09-attempt02-prepare-") as raw_tmp:
        tmp_dir = Path(raw_tmp)
        print("LOCAL_PHASE=VERIFY_AND_EXTRACT_FROZEN_ARCHIVE", flush=True)
        archive_path = extract_and_verify_frozen_archive(artifact_zip, tmp_dir)
        manifest_path = tmp_dir / "approved-homeassistant.json"
        manifest_path.write_bytes(manifest_raw)
        os.chmod(manifest_path, 0o600)
        print(f"LOCAL_ARCHIVE_VERIFIED_SHA256={EXPECTED_FROZEN_ARCHIVE_SHA256}", flush=True)

        existing_ctl = os.environ.get(SSH_CONTROL_PATH_ENV, "").strip()
        own_master = not bool(existing_ctl)
        ctl_path = (
            existing_ctl
            if existing_ctl
            else f"/tmp/n3w-r8v13-09-a2-{os.getpid()}.ctl"
        )
        ssh_opts = _ssh_opts_with_control(ctl_path)

        try:
            if own_master:
                subprocess.run(
                    ("ssh", *SSH_OPTIONS, "-MNf", "-S", ctl_path, ssh_target),
                    check=True,
                    timeout=120,
                )

            rc = _ssh_exec_self(ssh_target, ssh_opts, "precheck", {}, timeout=300)
            if rc != 0:
                return rc

            print("LOCAL_PHASE=STAGE_MANIFEST_AND_ARCHIVE_TO_T1", flush=True)
            subprocess.run(
                (
                    "ssh",
                    *ssh_opts,
                    ssh_target,
                    f"rm -rf {REMOTE_STAGE_DIR} && install -d -m 700 {REMOTE_STAGE_DIR}",
                ),
                check=True,
                timeout=120,
            )
            _ssh_stream_file(
                ssh_target,
                ssh_opts,
                manifest_path,
                REMOTE_STAGE_DIR / "approved-homeassistant.json",
                timeout=120,
            )
            _ssh_stream_file(
                ssh_target,
                ssh_opts,
                archive_path,
                REMOTE_STAGE_DIR / EXPECTED_ARCHIVE_MEMBER,
                timeout=900,
            )
            return _ssh_exec_self(
                ssh_target,
                ssh_opts,
                "prepare-u4",
                {"manifest_sha256": manifest_sha},
                timeout=2700,
            )
        finally:
            if own_master:
                subprocess.run(
                    ("ssh", "-S", ctl_path, "-O", "exit", ssh_target),
                    check=False,
                    capture_output=True,
                    timeout=30,
                )
                Path(ctl_path).unlink(missing_ok=True)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    default_zip = Path(
        os.environ.get(
            ARTIFACT_ZIP_ENV,
            str(Path.home() / "Downloads" / DEFAULT_ARTIFACT_ZIP_NAME),
        )
    )
    parser = argparse.ArgumentParser(
        description=(
            "R8V13-09 controlled fresh transaction B Attempt 02 PREPARE "
            "(2026.10.0 -> 2026.10.4, stop at U4)"
        )
    )
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path(__file__).resolve().parents[4]
        if len(Path(__file__).resolve().parents) >= 5
        else Path.cwd(),
    )
    parser.add_argument("--artifact-zip", type=Path, default=default_zip)
    parser.add_argument(
        "--remote-mode",
        choices=("precheck", "prepare-u4"),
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
            if args.remote_mode == "precheck":
                return run_remote_precheck()
            return run_remote_prepare_u4(config["manifest_sha256"])
        return run_local_driver(args.repo, args.artifact_zip)
    except GateError as error:
        print(f"GATE_STOP={error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
