#!/usr/bin/env python3
"""R8V13-10 Part 1 (Tx C1 + Tx C2): non-destructive V1.3 dynamic capacity fault injection.

Strictly bound to chrenguo-stack/HomeAssistant_Anti and spare-T1 post-KF-158 baseline
(live ha-recovery.pyz 26afb32e..., HA exact 2026.10.4-5881590f, terminal Tx B2
f16cc8ee... U13A_COMMITTED).

Covers 5 R8V13-10 scenarios without deleting any historical USB files or modifying
product code/config:
  1. Tx C1: target_archive USB space insufficient (~1.0 GiB < 2.28 GiB) ->
     U3 fail-closed (ha_usb_target_space_insufficient), PREPARE_WAITING_FOR_USB_SPACE,
     IPC status reports error_code, and fresh PREPARE replaces & archives Tx C1
     (preserving Tx C1 USB directory).
  2. Tx C2 (Stage A1): target_archive space insufficient -> shrink reversible USB
     balloon to ~3.30 GiB -> same-transaction continuation writes & verifies target.tar.
  3. Tx C2 (Stage A2): predecessor_archive USB space insufficient (~1.02 GiB < 2.28 GiB)
     -> U3 fail-closed before export (ha_usb_predecessor_space_insufficient),
     PREPARE_WAITING_FOR_USB_SPACE -> remove USB balloon -> same-transaction continuation
     reuses target.tar (same inode/mtime) and completes predecessor.tar to U4.
  4. Tx C2 (Stage B1): verify non-blocked U4 rejects replacement PREPARE
     (ha_usb_transaction_active) and pre-stop internal '/' shortage (~1.86 GiB < 2.29 GiB)
     fails closed at U5 -> U4 without stopping HA.
  5. Tx C2 (Stage B2): protected_data_backup USB space insufficient (~1.1 MiB < 2.11 MiB)
     after U7 stop -> fail-closed before backup write (ha_usb_backup_space_insufficient)
     and automatic recovery of healthy exact 2026.10.4 (terminal ROLLED_BACK,
     pre_cutover_predecessor_restored=true, authorization_claimed=false).

All temporary fallocate balloons are cleaned unconditionally in finally.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

APPROVAL_ENV = "N3W_T1_R8V13_10_PART1_APPROVED"
SSH_TARGET_ENV = "N3W_T1_SSH_TARGET"
ALLOWED_REPO_SLUG = "chrenguo-stack/HomeAssistant_Anti"

TARGET_MANIFEST_REL = (
    "infra/n3w-t1/upgrades/homeassistant-2026.10.0-r8-predecessor-preparation.json"
)
EXPECTED_TARGET_MANIFEST_BLOB = "e5adcd18867330f82381c96ee5fe1084bf2b64ba"
RELEASE_IDENTITY = "homeassistant-r8-v13-2026.10.0-r8v13-10"
TARGET_VERSION = "2026.10.0"

EXPECTED_HOST_ED25519_FINGERPRINT = (
    "SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE"
)
EXPECTED_LIVE_PYZ_SHA256 = (
    "26afb32ebc02d929818f2263d7b624f294c892692913f2de8cf732980911d3dd"
)
EXPECTED_TX_A_ID = (
    "86b2fb28429672f6bd27269a62549d774e50814e1e428d6a79a8de531eb0cea0"
)
EXPECTED_TX_B1_ID = (
    "c6f8f9a04f04215a894cb47f0c07f87e125c35e841394de006e3bbee56cc10fb"
)
EXPECTED_TX_B2_ID = (
    "f16cc8ee83c01671b95a7e8b8a6d15de2b24a804a103ed0a9d2d04f476c6805d"
)
EXPECTED_TX_B2_FILE_SHA256 = (
    "24008b661dcf55dd02bab09ae898b1de1da02d397c8dff9e67e1590a73250f55"
)
EXPECTED_PREDECESSOR_REF = "local/n3w-homeassistant:2026.10.4-5881590f"
EXPECTED_PREDECESSOR_ID = (
    "sha256:31bc185bfa185ed3dddce2f5bab867eb7d4ae96302bfd8b7f839fb0a9d5b7365"
)
EXPECTED_TARGET_REF = "local/n3w-homeassistant:2026.10.0-0c73235a"
EXPECTED_TARGET_ARCHIVE_SHA256 = (
    "e52d12779f7562d3f37a265d622fbaf31e758deba5998e40cafb5a33a118b663"
)
EXPECTED_TARGET_ARCHIVE_SIZE = 2448553472
EXPECTED_MANAGER_REF = "local/greenhouse-manager:fresh-1cae18039eee"
EXPECTED_BROKER_REF = "local/n3w-mosquitto:2.1.2-3184566d"
EXPECTED_LAUNCH_SHA256 = (
    "987189ccd61c0784db089b08e51a9ad3ff317372ad8a952dcda7a03a6d844c70"
)
EXPECTED_USB_UUID = "b72ac2fc-79a0-4fb8-888e-f35b0114f959"

LIVE_PYZ = Path("/opt/n3w-t1-core-updater/ha-recovery.pyz")
UPDATER_STATE_ROOT = Path("/var/lib/n3w-t1-core-updater")
TX_FILE = UPDATER_STATE_ROOT / "homeassistant-usb-upgrade.json"
HOST_ED25519_PUB = Path("/etc/ssh/ssh_host_ed25519_key.pub")
REMOTE_STAGE_DIR = Path("/tmp/n3w-r8v13-10-part1-20261126")
ROOT_BALLOON_FILE = Path("/var/tmp/r8v13-10-root-balloon.bin")
USB_BALLOON_DIRNAME = ".r8v13_10_balloon_tmp"
USB_BALLOON_FILENAME = "usb_balloon.bin"

RETRY_SERVICE = "n3w-t1-ha-recovery-retry.service"
RETRY_TIMER = "n3w-t1-ha-recovery-retry.timer"
IPC_SOCKET_UNIT = "n3w-t1-ha-ota-ipc.socket"
AUTHORITY_TTL_SECONDS = 7200

TARGET_SHORT_USB_FREE_BYTES = 1 * 1024**3  # ~1.0 GiB (< 2.28 GiB target)
PREDECESSOR_SHORT_USB_FREE_BYTES = int(3.30 * 1024**3)  # ~3.30 GiB (> target, < target+pred)
BACKUP_SHORT_USB_FREE_BYTES = 1_200_000  # ~1.14 MiB (< ~2.11 MiB backup, >= 256 KiB safe floor)
ROOT_BALLOON_ALLOC_BYTES = int(2.50 * 1024**3)  # leaves ~1.86 GiB free on / (< ~2.29 GiB required)

SSH_OPTIONS = (
    "-o",
    "StrictHostKeyChecking=yes",
    "-o",
    "ConnectTimeout=15",
    "-o",
    "ServerAliveInterval=30",
)

REMOTE_PRECHECK_SCRIPT = r"""
import hashlib
import json
import os
import sys
from pathlib import Path

live_pyz = sys.argv[1]
tx_path = Path(sys.argv[2])
expected_tx_a = sys.argv[3]
expected_tx_b1 = sys.argv[4]
expected_tx_b2 = sys.argv[5]
expected_pred_ref = sys.argv[6]
expected_pred_id = sys.argv[7]
expected_target_ref = sys.argv[8]
expected_mgr_ref = sys.argv[9]
expected_broker_ref = sys.argv[10]
expected_launch_sha = sys.argv[11]
expected_usb_uuid = sys.argv[12]
expected_target_sha = sys.argv[13]
expected_target_size = int(sys.argv[14])

sys.path.insert(0, live_pyz)
from n3w_t1_core_updater_ha_recovery_startup import LocalHaPredecessorRuntime
from n3w_t1_core_updater_ha_usb_state import validate_transaction_document
from n3w_t1_portable_image_identity import observe_docker_image

tx = validate_transaction_document(json.loads(tx_path.read_text(encoding="utf-8")))
if (
    tx.get("transaction_id_sha256") != expected_tx_b2
    or tx.get("status") != "COMMITTED"
    or tx.get("phase") != "U13A_COMMITTED"
    or tx.get("recovery_required") is not False
):
    raise SystemExit("prior_tx_b2_not_terminal_committed")

runtime = LocalHaPredecessorRuntime()
binding, _ = runtime._restart_binding()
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
    raise SystemExit("target_2026_10_0_already_present")

self_test = runtime.acceptance_observer().run_monitoring_self_test()
if self_test.verdict != "PASS" or not self_test.sha256:
    raise SystemExit("premutation_self_test_failed")

mount = runtime._original_mountpoint(expected_usb_uuid)
for hist_id in (expected_tx_a, expected_tx_b1, expected_tx_b2):
    if not (mount / "N3W-OTA" / hist_id).is_dir():
        raise SystemExit(f"historical_usb_dir_missing:{hist_id}")

source_tar = mount / "N3W-OTA" / expected_tx_a / "target.tar"
if not source_tar.is_file() or source_tar.is_symlink():
    raise SystemExit("tx_a_target_tar_missing")
if source_tar.lstat().st_size != expected_target_size:
    raise SystemExit("tx_a_target_tar_size_drift")
h = hashlib.sha256()
with source_tar.open("rb") as fh:
    while True:
        chunk = fh.read(1024 * 1024)
        if not chunk:
            break
        h.update(chunk)
if h.hexdigest() != expected_target_sha:
    raise SystemExit("tx_a_target_tar_sha256_drift")

usb_vfs = os.statvfs(mount)
root_vfs = os.statvfs("/")
usb_avail = usb_vfs.f_bavail * usb_vfs.f_frsize
root_avail = root_vfs.f_bavail * root_vfs.f_frsize
if usb_avail < 8 * 1024**3:
    raise SystemExit(f"usb_free_too_low:{usb_avail}")
if root_avail < int(3.5 * 1024**3):
    raise SystemExit(f"root_free_too_low:{root_avail}")

print(
    json.dumps(
        {
            "live_launch_sha256": binding["launch_sha256"],
            "premutation_self_test_sha256": self_test.sha256,
            "usb_mount": str(mount),
            "source_tar": str(source_tar),
            "usb_available_bytes": usb_avail,
            "root_available_bytes": root_avail,
        },
        sort_keys=True,
    )
)
"""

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

REMOTE_FINAL_VERIFY_SCRIPT = r"""
import hashlib
import json
import os
import sys
from pathlib import Path

live_pyz = sys.argv[1]
tx_path = Path(sys.argv[2])
expected_tx_c2 = sys.argv[3]
expected_tx_c1 = sys.argv[4]
expected_tx_a = sys.argv[5]
expected_tx_b1 = sys.argv[6]
expected_tx_b2 = sys.argv[7]
expected_pred_ref = sys.argv[8]
expected_pred_id = sys.argv[9]
expected_target_ref = sys.argv[10]
expected_launch_sha = sys.argv[11]
expected_usb_uuid = sys.argv[12]

sys.path.insert(0, live_pyz)
from n3w_t1_core_updater_ha_recovery_startup import LocalHaPredecessorRuntime
from n3w_t1_core_updater_ha_usb_state import validate_transaction_document
from n3w_t1_portable_image_identity import observe_docker_image

tx_raw = tx_path.read_bytes()
tx = validate_transaction_document(json.loads(tx_raw.decode("utf-8")))
if (
    tx.get("transaction_id_sha256") != expected_tx_c2
    or tx.get("status") != "ROLLED_BACK"
    or tx.get("phase") != "U7_HA_QUIESCED_DATA_BACKUP_PREPARING"
    or tx.get("failure_code") != "ha_usb_backup_space_insufficient"
    or tx.get("recovery_required") is not False
    or tx.get("pre_cutover_predecessor_restored") is not True
    or tx.get("authorization_claimed") is not False
    or tx.get("authorization_consumed") is not False
    or tx.get("authorization_id_sha256") is not None
):
    raise SystemExit(f"tx_c2_terminal_invariants_drift:{json.dumps(tx, sort_keys=True)[:300]}")

events = tx.get("usb_capacity_events") or []
ops = [(e["operation"], e["capacity_pass"], e["actual_written_bytes"] is not None) for e in events]
if (
    ("target_archive", False, False) not in ops
    or ("target_archive", True, True) not in ops
    or ("predecessor_archive", False, False) not in ops
    or ("predecessor_archive", True, True) not in ops
    or events[-1]["operation"] != "protected_data_backup"
    or events[-1]["capacity_pass"] is not False
    or events[-1]["actual_written_bytes"] is not None
):
    raise SystemExit(f"tx_c2_capacity_events_unexpected:{ops}")

runtime = LocalHaPredecessorRuntime()
binding, _ = runtime._restart_binding()
if binding["launch_sha256"] != expected_launch_sha:
    raise SystemExit(f"post_recovery_launch_drift:{binding['launch_sha256']}")
if (
    binding["images"]["homeassistant"]["reference"] != expected_pred_ref
    or binding["images"]["homeassistant"]["runtime_id"] != expected_pred_id
):
    raise SystemExit("post_recovery_ha_drift")

obs_target = observe_docker_image(
    expected_target_ref,
    runner=lambda argv, **kw: runtime._run(argv, timeout=kw["timeout"], check=False),
)
if obs_target.status != "NOT_FOUND":
    raise SystemExit("target_2026_10_0_unexpectedly_loaded")

self_test = runtime.acceptance_observer().run_monitoring_self_test()
if self_test.verdict != "PASS" or not self_test.sha256:
    raise SystemExit("post_recovery_self_test_failed")

mount = runtime._original_mountpoint(expected_usb_uuid)
for hist_id in (expected_tx_a, expected_tx_b1, expected_tx_b2, expected_tx_c1, expected_tx_c2):
    if not (mount / "N3W-OTA" / hist_id).is_dir():
        raise SystemExit(f"usb_dir_missing:{hist_id}")
if (mount / "N3W-OTA" / expected_tx_c1 / "target.tar").exists():
    raise SystemExit("tx_c1_unexpected_target_tar")
if (mount / "N3W-OTA" / expected_tx_c2 / "ha-backup").exists():
    raise SystemExit("tx_c2_unexpected_ha_backup_dir")

usb_vfs = os.statvfs(mount)
root_vfs = os.statvfs("/")

print(
    json.dumps(
        {
            "tx_c2_terminal_file_sha256": hashlib.sha256(tx_raw).hexdigest(),
            "tx_c2_capacity_events": events,
            "post_recovery_launch_sha256": binding["launch_sha256"],
            "post_recovery_self_test_sha256": self_test.sha256,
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
    root_balloon: Path = ROOT_BALLOON_FILE


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while True:
            chunk = stream.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def run_cmd(
    argv: tuple[str, ...],
    *,
    check: bool = True,
    timeout: int = 120,
    input_bytes: bytes | None = None,
) -> subprocess.CompletedProcess[bytes]:
    result = subprocess.run(
        argv,
        input=input_bytes,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
        timeout=timeout,
    )
    if check and result.returncode != 0:
        detail = (result.stderr or result.stdout).decode("utf-8", "replace").strip()
        raise GateError(f"command_failed:{argv[0]}:{result.returncode}:{detail[:240]}")
    return result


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
        or target.get("target_archive_sha256") != EXPECTED_TARGET_ARCHIVE_SHA256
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
        "target_archive_size_bytes": EXPECTED_TARGET_ARCHIVE_SIZE,
        "target": target,
    }
    raw = (json.dumps(envelope, sort_keys=True, separators=(",", ":")) + "\n").encode(
        "utf-8"
    )
    return raw, sha256_bytes(raw)


def _systemd_state(unit: str) -> str:
    return (
        run_cmd(("systemctl", "is-active", unit), check=False, timeout=30)
        .stdout.decode("utf-8", "replace")
        .strip()
    )


def _wait_retry_service_idle(timeout_seconds: int = 120) -> str:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        state = _systemd_state(RETRY_SERVICE)
        if state in {"inactive", "failed"}:
            return state
        time.sleep(2.0)
    raise GateError("retry_service_not_idle_timeout")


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


def _ha_container_started_at() -> str:
    return (
        run_cmd(
            ("docker", "inspect", "n3wfc4-homeassistant-1", "--format", "{{.State.StartedAt}}"),
            timeout=30,
        )
        .stdout.decode("utf-8", "replace")
        .strip()
    )


def _set_usb_balloon(balloon_path: Path, target_free_bytes: int) -> dict[str, int]:
    balloon_path.unlink(missing_ok=True)
    balloon_path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(balloon_path.parent, 0o700)
    vfs_before = os.statvfs(balloon_path.parent)
    block = vfs_before.f_frsize
    if block <= 0:
        raise GateError("usb_statvfs_invalid")
    avail_before = vfs_before.f_bavail * block
    if avail_before <= target_free_bytes:
        raise GateError(f"usb_already_below_target:{avail_before}:{target_free_bytes}")
    alloc = ((avail_before - target_free_bytes) // block) * block
    if alloc <= 0:
        raise GateError("usb_balloon_alloc_nonpositive")
    run_cmd(("fallocate", "-l", str(alloc), str(balloon_path)), timeout=60)
    os.chmod(balloon_path, 0o600)
    vfs_after = os.statvfs(balloon_path.parent)
    avail_after = vfs_after.f_bavail * vfs_after.f_frsize
    if avail_after >= avail_before:
        raise GateError(f"usb_fallocate_ineffective:{avail_before}:{avail_after}")
    return {
        "avail_before": avail_before,
        "alloc_bytes": alloc,
        "avail_after": avail_after,
    }


def _set_root_balloon(balloon_path: Path, alloc_bytes: int) -> dict[str, int]:
    balloon_path.unlink(missing_ok=True)
    vfs_before = os.statvfs(balloon_path.parent)
    block = vfs_before.f_frsize
    avail_before = vfs_before.f_bavail * block
    if avail_before - alloc_bytes < int(1.5 * 1024**3):
        raise GateError(f"root_balloon_unsafe_headroom:{avail_before}:{alloc_bytes}")
    run_cmd(("fallocate", "-l", str(alloc_bytes), str(balloon_path)), timeout=60)
    os.chmod(balloon_path, 0o600)
    vfs_after = os.statvfs(balloon_path.parent)
    avail_after = vfs_after.f_bavail * vfs_after.f_frsize
    if avail_after >= avail_before:
        raise GateError(f"root_fallocate_ineffective:{avail_before}:{avail_after}")
    return {
        "avail_before": avail_before,
        "alloc_bytes": alloc_bytes,
        "avail_after": avail_after,
    }


def _write_private_json(path: Path, payload: dict[str, Any]) -> None:
    raw = (json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())


def _issue_prepare_authority(
    paths: RemotePaths, tx_id: str, target_source: str, label: str
) -> None:
    req_path = paths.stage_dir / f"prepare-authority-{label}.json"
    _write_private_json(
        req_path,
        {
            "expires_at_unix": int(time.time()) + AUTHORITY_TTL_SECONDS,
            "target_source": target_source,
            "transaction_id_sha256": tx_id,
            "usb_filesystem_uuid": EXPECTED_USB_UUID,
        },
    )
    run_cmd(
        ("/usr/bin/python3", "-I", str(paths.live_pyz), "--issue-prepare-authority", str(req_path)),
        timeout=120,
    )


def _issue_install_authority(paths: RemotePaths, tx_id: str, label: str) -> str:
    binding_cmd = (
        "import json, sys; sys.path.insert(0, sys.argv[1]); "
        "from n3w_t1_core_updater_ha_recovery_startup import requested_install_binding_sha256; "
        "print(requested_install_binding_sha256(json.load(open(sys.argv[2], encoding='utf-8'))))"
    )
    binding_sha = (
        run_cmd(("/usr/bin/python3", "-I", "-c", binding_cmd, str(paths.live_pyz), str(paths.tx_file)), timeout=60)
        .stdout.decode("utf-8", "replace")
        .strip()
    )
    auth_id = f"r8v13-10-{label}-{secrets.token_hex(16)}"
    req_path = paths.stage_dir / f"install-authority-{label}.json"
    _write_private_json(
        req_path,
        {
            "authorization_id": auth_id,
            "binding_sha256": binding_sha,
            "expires_at_unix": int(time.time()) + AUTHORITY_TTL_SECONDS,
            "transaction_id_sha256": tx_id,
        },
    )
    run_cmd(
        ("/usr/bin/python3", "-I", str(paths.live_pyz), "--issue-install-authority", str(req_path)),
        timeout=120,
    )
    return sha256_bytes(auth_id.encode("utf-8"))


def _read_tx(paths: RemotePaths) -> dict[str, Any]:
    return json.loads(paths.tx_file.read_text(encoding="utf-8"))


def _ipc_status(paths: RemotePaths) -> dict[str, Any]:
    res = run_cmd(
        (
            "/usr/bin/python3",
            "-I",
            "-c",
            REMOTE_IPC_STATUS_SCRIPT,
            str(paths.live_pyz),
            str(paths.state_root),
        ),
        timeout=60,
    )
    return json.loads(res.stdout.decode("utf-8"))


def _trigger_product_retry_and_wait_tx(
    paths: RemotePaths,
    tx_id: str,
    predicate: Any,
    *,
    timeout_seconds: int = 900,
    poll_interval: float = 3.0,
) -> dict[str, Any]:
    _wait_retry_service_idle(timeout_seconds=120)
    run_cmd(("systemctl", "start", "--no-block", RETRY_SERVICE), timeout=60)
    deadline = time.monotonic() + timeout_seconds
    last_summary = ""
    while time.monotonic() < deadline:
        doc = _read_tx(paths)
        if doc.get("transaction_id_sha256") != tx_id:
            raise GateError(f"tx_id_drift:{doc.get('transaction_id_sha256')}")
        svc_state = _systemd_state(RETRY_SERVICE)
        summary = f"svc:{svc_state}|status:{doc.get('status')}|phase:{doc.get('phase')}|fail:{doc.get('failure_code')}|rec:{doc.get('recovery_required')}"
        if summary != last_summary:
            print(f"OBSERVE={summary}", flush=True)
            last_summary = summary
        if svc_state in {"inactive", "failed"} and predicate(doc):
            return doc
        time.sleep(poll_interval)
    raise GateError(f"wait_tx_timeout:{last_summary}")


def run_remote_part1(
    manifest_sha256: str,
    *,
    paths: RemotePaths = RemotePaths(),
    require_root: bool = True,
) -> int:
    if require_root and os.geteuid() != 0:
        raise GateError("root_required")
    fingerprint = _verify_host_fingerprint(paths)
    if sha256_file(paths.live_pyz) != EXPECTED_LIVE_PYZ_SHA256:
        raise GateError("live_pyz_digest_drift")
    if sha256_file(paths.tx_file) != EXPECTED_TX_B2_FILE_SHA256:
        raise GateError("prior_tx_b2_file_sha256_drift")
    if _systemd_state(RETRY_TIMER) != "active" or _systemd_state(IPC_SOCKET_UNIT) != "active":
        raise GateError("updater_control_plane_not_active")
    _wait_retry_service_idle(timeout_seconds=60)

    print("PHASE=PRECHECK", flush=True)
    pre_res = run_cmd(
        (
            "/usr/bin/python3",
            "-I",
            "-c",
            REMOTE_PRECHECK_SCRIPT,
            str(paths.live_pyz),
            str(paths.tx_file),
            EXPECTED_TX_A_ID,
            EXPECTED_TX_B1_ID,
            EXPECTED_TX_B2_ID,
            EXPECTED_PREDECESSOR_REF,
            EXPECTED_PREDECESSOR_ID,
            EXPECTED_TARGET_REF,
            EXPECTED_MANAGER_REF,
            EXPECTED_BROKER_REF,
            EXPECTED_LAUNCH_SHA256,
            EXPECTED_USB_UUID,
            EXPECTED_TARGET_ARCHIVE_SHA256,
            str(EXPECTED_TARGET_ARCHIVE_SIZE),
        ),
        timeout=300,
    )
    pre = json.loads(pre_res.stdout.decode("utf-8"))
    usb_mount = Path(pre["usb_mount"])
    source_tar = Path(pre["source_tar"])
    usb_balloon_dir = usb_mount / USB_BALLOON_DIRNAME
    usb_balloon = usb_balloon_dir / USB_BALLOON_FILENAME

    print(f"HOST_ED25519_FINGERPRINT={fingerprint}")
    print(f"LIVE_RECOVERY_PYZ_SHA256={EXPECTED_LIVE_PYZ_SHA256}")
    print(f"PRECHECK_USB_AVAILABLE_BYTES={pre['usb_available_bytes']}")
    print(f"PRECHECK_ROOT_AVAILABLE_BYTES={pre['root_available_bytes']}", flush=True)

    staged_manifest = paths.stage_dir / "approved-manifest.json"
    if not staged_manifest.is_file() or sha256_file(staged_manifest) != manifest_sha256:
        raise GateError("staged_manifest_drift")

    try:
        print("PHASE=MATERIALIZE_CANDIDATE_2026_10_0", flush=True)
        expires_at = int(time.time()) + AUTHORITY_TTL_SECONDS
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
                str(source_tar),
                "--expires-at-unix",
                str(expires_at),
            ),
            timeout=600,
        )
        mat_doc = json.loads(mat_res.stdout.decode("utf-8"))
        target_source = mat_doc.get("target_source")
        if (
            mat_doc.get("status") != "CANDIDATE_MATERIALIZED"
            or mat_doc.get("release_identity") != RELEASE_IDENTITY
            or not isinstance(target_source, str)
        ):
            raise GateError("materialize_candidate_invalid")
        print(f"CANDIDATE_TARGET_SOURCE={target_source}", flush=True)

        # ---- Scenario 1: Tx C1 target_archive insufficient + fresh PREPARE replacement ----
        print("PHASE=SCENARIO1_TX_C1_TARGET_INSUFFICIENT", flush=True)
        b1 = _set_usb_balloon(usb_balloon, TARGET_SHORT_USB_FREE_BYTES)
        print(f"S1_USB_BALLOON={json.dumps(b1, sort_keys=True)}", flush=True)

        run_cmd(
            (
                "/usr/bin/python3",
                "-I",
                str(paths.live_pyz),
                "--maintenance-submit-approved-release",
                "PREPARE",
                "--release-identity",
                RELEASE_IDENTITY,
            ),
            timeout=120,
        )
        tx_c1 = _read_tx(paths)
        tx_c1_id = tx_c1["transaction_id_sha256"]
        if (
            tx_c1_id in {EXPECTED_TX_A_ID, EXPECTED_TX_B1_ID, EXPECTED_TX_B2_ID}
            or tx_c1.get("phase") != "U1_PREPARE_REQUESTED"
        ):
            raise GateError("tx_c1_u1_invalid")
        print(f"TX_C1_ID={tx_c1_id}", flush=True)

        _issue_prepare_authority(paths, tx_c1_id, target_source, "tx-c1")
        tx_c1_blocked = _trigger_product_retry_and_wait_tx(
            paths,
            tx_c1_id,
            lambda d: d.get("phase") == "U3_TARGET_DOWNLOADING_VERIFYING"
            and d.get("failure_code") == "ha_usb_target_space_insufficient",
            timeout_seconds=180,
        )
        c1_events = tx_c1_blocked.get("usb_capacity_events") or []
        if (
            len(c1_events) != 1
            or c1_events[0]["operation"] != "target_archive"
            or c1_events[0]["capacity_pass"] is not False
            or c1_events[0]["actual_written_bytes"] is not None
        ):
            raise GateError(f"tx_c1_capacity_event_invalid:{c1_events}")
        if (usb_mount / "N3W-OTA" / tx_c1_id / "target.tar").exists():
            raise GateError("tx_c1_target_tar_should_not_exist")

        ipc_c1 = _ipc_status(paths)
        if ipc_c1.get("error_code") != "ha_usb_target_space_insufficient":
            raise GateError(f"tx_c1_ipc_error_code_drift:{ipc_c1}")

        # Verify second retry tick returns PREPARE_WAITING_FOR_USB_SPACE without repeating write
        wait_res = run_cmd(
            ("/usr/bin/python3", "-I", str(paths.live_pyz), "--resume-pending"),
            timeout=60,
        )
        wait_out = wait_res.stdout.decode("utf-8", "replace").strip()
        if "PREPARE_WAITING_FOR_USB_SPACE" not in wait_out:
            raise GateError(f"tx_c1_expected_waiting:{wait_out}")
        if len(_read_tx(paths).get("usb_capacity_events") or []) != 1:
            raise GateError("tx_c1_waiting_repeated_event")
        print("SCENARIO1_TX_C1_TARGET_BLOCK_PASS=true")
        print(f"SCENARIO1_IPC_STATUS={json.dumps(ipc_c1, sort_keys=True)}", flush=True)

        # ---- Scenario 1b: Replace capacity-blocked U3 Tx C1 with fresh PREPARE (Tx C2) ----
        print("PHASE=SCENARIO1B_REPLACE_BLOCKED_U3_WITH_TX_C2", flush=True)
        run_cmd(
            (
                "/usr/bin/python3",
                "-I",
                str(paths.live_pyz),
                "--maintenance-submit-approved-release",
                "PREPARE",
                "--release-identity",
                RELEASE_IDENTITY,
            ),
            timeout=120,
        )
        tx_c2 = _read_tx(paths)
        tx_c2_id = tx_c2["transaction_id_sha256"]
        if tx_c2_id == tx_c1_id or tx_c2.get("phase") != "U1_PREPARE_REQUESTED":
            raise GateError("tx_c2_replacement_failed")
        history_dir = paths.state_root / "history"
        archived_c1 = [
            p for p in history_dir.glob("*-homeassistant-usb-*.json")
            if json.loads(p.read_text(encoding="utf-8")).get("transaction_id_sha256") == tx_c1_id
        ]
        if not archived_c1:
            raise GateError("tx_c1_not_archived_in_history")
        if not (usb_mount / "N3W-OTA" / tx_c1_id).is_dir():
            raise GateError("tx_c1_usb_dir_deleted_on_replace")
        print(f"TX_C2_ID={tx_c2_id}")
        print("SCENARIO1B_REPLACE_BLOCKED_U3_PASS=true", flush=True)

        # ---- Scenario 2: Tx C2 target_archive blocked -> free to 3.30 GiB -> same-tx continue -> predecessor blocked ----
        print("PHASE=SCENARIO2_TX_C2_TARGET_CONTINUE_AND_PREDECESSOR_BLOCK", flush=True)
        _issue_prepare_authority(paths, tx_c2_id, target_source, "tx-c2")
        _trigger_product_retry_and_wait_tx(
            paths,
            tx_c2_id,
            lambda d: d.get("phase") == "U3_TARGET_DOWNLOADING_VERIFYING"
            and d.get("failure_code") == "ha_usb_target_space_insufficient",
            timeout_seconds=180,
        )

        # Shrink USB balloon to ~3.30 GiB (enough for target 2.28 GiB, short for predecessor 2.28 GiB)
        _wait_retry_service_idle(timeout_seconds=60)
        b2 = _set_usb_balloon(usb_balloon, PREDECESSOR_SHORT_USB_FREE_BYTES)
        print(f"S2_USB_BALLOON={json.dumps(b2, sort_keys=True)}", flush=True)

        tx_c2_pred_blocked = _trigger_product_retry_and_wait_tx(
            paths,
            tx_c2_id,
            lambda d: d.get("phase") == "U3_TARGET_DOWNLOADING_VERIFYING"
            and d.get("failure_code") == "ha_usb_predecessor_space_insufficient",
            timeout_seconds=900,
            poll_interval=5.0,
        )
        c2_target_path = usb_mount / "N3W-OTA" / tx_c2_id / "target.tar"
        c2_pred_path = usb_mount / "N3W-OTA" / tx_c2_id / "predecessor.tar"
        if not c2_target_path.is_file():
            raise GateError("tx_c2_target_tar_missing_after_continue")
        if c2_pred_path.exists():
            raise GateError("tx_c2_predecessor_tar_should_not_exist")
        target_stat_before = (
            c2_target_path.lstat().st_ino,
            c2_target_path.lstat().st_mtime_ns,
            c2_target_path.lstat().st_size,
        )
        events_before_wait = len(tx_c2_pred_blocked.get("usb_capacity_events") or [])
        ipc_c2_pred = _ipc_status(paths)
        if ipc_c2_pred.get("error_code") != "ha_usb_predecessor_space_insufficient":
            raise GateError(f"tx_c2_pred_ipc_drift:{ipc_c2_pred}")
        wait_pred = run_cmd(
            ("/usr/bin/python3", "-I", str(paths.live_pyz), "--resume-pending"),
            timeout=60,
        )
        if "PREPARE_WAITING_FOR_USB_SPACE" not in wait_pred.stdout.decode("utf-8", "replace"):
            raise GateError("tx_c2_pred_expected_waiting")
        if len(_read_tx(paths).get("usb_capacity_events") or []) != events_before_wait:
            raise GateError("tx_c2_pred_waiting_repeated_event")
        print("SCENARIO2_PREDECESSOR_BLOCK_PASS=true", flush=True)

        # ---- Scenario 3: Remove USB balloon -> same-tx continue to U4 reusing target.tar ----
        print("PHASE=SCENARIO3_TX_C2_PREDECESSOR_CONTINUE_TO_U4", flush=True)
        _wait_retry_service_idle(timeout_seconds=60)
        usb_balloon.unlink(missing_ok=True)
        _trigger_product_retry_and_wait_tx(
            paths,
            tx_c2_id,
            lambda d: d.get("status") == "ACTIVE"
            and d.get("phase") == "U4_READY_TO_INSTALL"
            and d.get("failure_code") is None,
            timeout_seconds=900,
            poll_interval=5.0,
        )
        target_stat_after = (
            c2_target_path.lstat().st_ino,
            c2_target_path.lstat().st_mtime_ns,
            c2_target_path.lstat().st_size,
        )
        if target_stat_after != target_stat_before:
            raise GateError("tx_c2_target_tar_rewritten_unexpectedly")
        if not c2_pred_path.is_file():
            raise GateError("tx_c2_predecessor_tar_missing_at_u4")
        print("SCENARIO3_SAME_TX_U4_REUSED_TARGET_PASS=true", flush=True)

        # ---- Scenario 4a: Non-blocked U4 cannot be replaced + pre-stop internal '/' shortage ----
        print("PHASE=SCENARIO4A_U4_NON_REPLACEABLE_AND_PRESTOP_ROOT_SHORTAGE", flush=True)
        replace_u4 = run_cmd(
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
            timeout=60,
        )
        if replace_u4.returncode == 0 or "ha_usb_transaction_active" not in replace_u4.stdout.decode(
            "utf-8", "replace"
        ):
            raise GateError(
                f"non_blocked_u4_replace_unexpected:{replace_u4.returncode}:{replace_u4.stdout.decode('utf-8', 'replace')[:160]}"
            )
        print("SCENARIO4A_NON_BLOCKED_U4_REJECT_REPLACE_PASS=true", flush=True)

        ha_started_before = _ha_container_started_at()
        rb = _set_root_balloon(paths.root_balloon, ROOT_BALLOON_ALLOC_BYTES)
        print(f"S4A_ROOT_BALLOON={json.dumps(rb, sort_keys=True)}", flush=True)
        try:
            run_cmd(
                (
                    "/usr/bin/python3",
                    "-I",
                    str(paths.live_pyz),
                    "--maintenance-submit-approved-release",
                    "INSTALL",
                    "--release-identity",
                    RELEASE_IDENTITY,
                ),
                timeout=120,
            )
            _issue_install_authority(paths, tx_c2_id, "tx-c2-prestop")
            tx_c2_prestop = _trigger_product_retry_and_wait_tx(
                paths,
                tx_c2_id,
                lambda d: d.get("status") == "ACTIVE"
                and d.get("phase") == "U4_READY_TO_INSTALL"
                and d.get("failure_code") == "ha_usb_install_revalidation_failed",
                timeout_seconds=480,
                poll_interval=5.0,
            )
            if (
                "predecessor_start" in tx_c2_prestop
                or tx_c2_prestop.get("authorization_claimed") is not False
                or _ha_container_started_at() != ha_started_before
            ):
                raise GateError("prestop_root_shortage_stopped_ha_unexpectedly")
        finally:
            paths.root_balloon.unlink(missing_ok=True)
        print("SCENARIO4A_PRESTOP_ROOT_SHORTAGE_PASS=true", flush=True)

        # ---- Scenario 5: protected_data_backup USB insufficient after U7 stop + auto-restore ----
        print("PHASE=SCENARIO5_POST_STOP_BACKUP_USB_SHORTAGE_AUTO_RESTORE", flush=True)
        _wait_retry_service_idle(timeout_seconds=60)
        b5 = _set_usb_balloon(usb_balloon, BACKUP_SHORT_USB_FREE_BYTES)
        if not (256 * 1024 <= b5["avail_after"] <= 1_600_000):
            raise GateError(f"s5_usb_free_out_of_window:{b5}")
        print(f"S5_USB_BALLOON={json.dumps(b5, sort_keys=True)}", flush=True)

        run_cmd(
            (
                "/usr/bin/python3",
                "-I",
                str(paths.live_pyz),
                "--maintenance-submit-approved-release",
                "INSTALL",
                "--release-identity",
                RELEASE_IDENTITY,
            ),
            timeout=120,
        )
        auth_sha_s5 = _issue_install_authority(paths, tx_c2_id, "tx-c2-backup-short")
        print(f"S5_INSTALL_AUTHORITY_ID_SHA256={auth_sha_s5}", flush=True)

        _trigger_product_retry_and_wait_tx(
            paths,
            tx_c2_id,
            lambda d: d.get("status") == "ROLLED_BACK"
            and d.get("recovery_required") is False,
            timeout_seconds=600,
            poll_interval=5.0,
        )
    finally:
        paths.root_balloon.unlink(missing_ok=True)
        shutil.rmtree(usb_balloon_dir, ignore_errors=True)
        shutil.rmtree(paths.stage_dir, ignore_errors=True)

    print("PHASE=FINAL_VERIFY", flush=True)
    fin_res = run_cmd(
        (
            "/usr/bin/python3",
            "-I",
            "-c",
            REMOTE_FINAL_VERIFY_SCRIPT,
            str(paths.live_pyz),
            str(paths.tx_file),
            tx_c2_id,
            tx_c1_id,
            EXPECTED_TX_A_ID,
            EXPECTED_TX_B1_ID,
            EXPECTED_TX_B2_ID,
            EXPECTED_PREDECESSOR_REF,
            EXPECTED_PREDECESSOR_ID,
            EXPECTED_TARGET_REF,
            EXPECTED_LAUNCH_SHA256,
            EXPECTED_USB_UUID,
        ),
        timeout=300,
    )
    fin = json.loads(fin_res.stdout.decode("utf-8"))
    guard = run_cmd(
        ("/usr/bin/python3", "-I", str(paths.live_pyz), "--check-application-start"),
        check=False,
        timeout=60,
    )
    if guard.returncode != 0:
        raise GateError(f"boot_guard_failed:{guard.returncode}")

    print(f"TX_C1_ID={tx_c1_id}")
    print(f"TX_C2_ID={tx_c2_id}")
    print(f"TX_C2_TERMINAL_FILE_SHA256={fin['tx_c2_terminal_file_sha256']}")
    print(f"TX_C2_CAPACITY_EVENTS={json.dumps(fin['tx_c2_capacity_events'], sort_keys=True)}")
    print(f"POST_RECOVERY_LAUNCH_SHA256={fin['post_recovery_launch_sha256']}")
    print(f"POST_RECOVERY_SELF_TEST_SHA256={fin['post_recovery_self_test_sha256']}")
    print(f"USB_AVAILABLE_BYTES_AFTER={fin['usb_available_bytes_after']}")
    print(f"ROOT_AVAILABLE_BYTES_AFTER={fin['root_available_bytes_after']}")
    print("BOOT_GUARD_CHECK=PASS")
    print("BALLOONS_CLEANED=true")
    print("HISTORICAL_USB_DIRS_PRESERVED=true")
    print("KF_158_LIVE_VERIFIED=true")
    print("RESULT=R8V13_10_PART1_TX_C1_C2_PASS")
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


def _ssh_stream_bytes(
    ssh_target: str, ssh_opts: tuple[str, ...], payload: bytes, remote_path: Path
) -> None:
    remote_cmd = f"umask 077 && cat > {remote_path} && chmod 600 {remote_path}"
    res = subprocess.run(
        ("ssh", *ssh_opts, ssh_target, remote_cmd),
        input=payload,
        check=False,
        timeout=120,
    )
    if res.returncode != 0:
        raise GateError(f"ssh_stream_failed:{remote_path}:{res.returncode}")


def run_local_driver(repo: Path) -> int:
    if os.environ.get(APPROVAL_ENV) != "YES":
        raise GateError(f"explicit_approval_required:{APPROVAL_ENV}=YES")
    ssh_target = os.environ.get(SSH_TARGET_ENV, "").strip()
    if not ssh_target:
        raise GateError(f"ssh_target_required:{SSH_TARGET_ENV}")

    manifest_bytes, manifest_sha = build_approved_manifest_bytes(repo)
    print(f"LOCAL_APPROVED_MANIFEST_SHA256={manifest_sha}", flush=True)

    with tempfile.TemporaryDirectory(prefix="n3w-r8v13-10-p1-") as raw_tmp:
        ctl_path = str(Path(raw_tmp) / "ssh.ctl")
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

            subprocess.run(
                (
                    "ssh",
                    *ssh_opts,
                    ssh_target,
                    f"rm -rf {REMOTE_STAGE_DIR} && install -d -m 700 {REMOTE_STAGE_DIR}",
                ),
                check=True,
                timeout=60,
            )
            _ssh_stream_bytes(
                ssh_target, ssh_opts, manifest_bytes, REMOTE_STAGE_DIR / "approved-manifest.json"
            )

            script_bytes = Path(__file__).read_bytes()
            payload_b64 = base64.urlsafe_b64encode(
                json.dumps({"manifest_sha256": manifest_sha}, sort_keys=True).encode("utf-8")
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
        description="R8V13-10 Part 1 (Tx C1 + Tx C2) dynamic capacity fault injection"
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
            return run_remote_part1(cfg["manifest_sha256"])
        return run_local_driver(args.repo)
    except GateError as error:
        print(f"GATE_STOP={error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
