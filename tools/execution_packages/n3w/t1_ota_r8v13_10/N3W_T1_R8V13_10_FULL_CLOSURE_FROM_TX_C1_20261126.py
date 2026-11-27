#!/usr/bin/env python3
"""R8V13-10 Complete Non-Destructive Dynamic Capacity Fault Injection (Tx C1 -> Tx C2 -> Tx C3).

Resumes cleanly from spare-T1 live state after KF-158 pyz deployment (26afb32e...) and
Tx C1 (454288a1...) having already triggered U3 ha_usb_target_space_insufficient and
natural post-cleanup timer continuation.

Covers ALL 6 R8V13-10 exit criteria without deleting any historical USB files or modifying
product code/config:
  1. Tx C1 (454288a1...): verifies target_archive insufficient -> natural same-tx
     continuation to U4; verifies non-blocked U4 rejects replacement PREPARE
     (ha_usb_transaction_active); verifies pre-stop internal '/' shortage (U5 -> U4, HA
     untouched); verifies post-stop protected_data_backup USB shortage (~1.14 MiB < 2.11 MiB)
     -> fail-closed (ha_usb_backup_space_insufficient) + automatic recovery of healthy
     exact 2026.10.4 (terminal ROLLED_BACK, pre_cutover_predecessor_restored=true).
  2. Tx C2 (fresh, 0 bytes written to USB): verifies target_archive USB shortage
     (~1.0 GiB < 2.28 GiB) -> U3 fail-closed (ha_usb_target_space_insufficient),
     IPC status() reports error_code, PREPARE_WAITING_FOR_USB_SPACE without repeating
     writes, and fresh PREPARE replaces & archives Tx C2 to history/ while preserving
     Tx C2's USB directory.
  3. Tx C3 (fresh, replaces blocked Tx C2): verifies predecessor_archive USB shortage
     (~3.30 GiB -> writes target.tar, blocks predecessor.tar before export with
     ha_usb_predecessor_space_insufficient + IPC status() + PREPARE_WAITING_FOR_USB_SPACE)
     -> removes USB balloon -> same-tx continuation reusing target.tar (identical inode &
     mtime) to U4 -> submits INSTALL -> detects U7_HA_QUIESCED_DATA_BACKUP_PREPARING
     (post-stop!) and injects reversible 2.50 GiB root balloon (leaving ~1.86 GiB < 2.29 GiB)
     -> fails closed before U8/U9 (ha_usb_capacity_not_verified) + automatic recovery of
     healthy exact 2026.10.4 (terminal ROLLED_BACK, pre_cutover_predecessor_restored=true,
     authorization_claimed=false, authorization_consumed=false).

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
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

APPROVAL_ENV = "N3W_T1_R8V13_10_FULL_APPROVED"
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
EXPECTED_TX_C1_ID = (
    "454288a11c9c86a0db0528435d6f42343d25e3db0ae996b814c3f6eee0d18065"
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
REMOTE_STAGE_DIR = Path("/tmp/n3w-r8v13-10-full-20261126")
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

REMOTE_RUNTIME_PROBE_SCRIPT = r"""
import json
import os
import sys
from pathlib import Path

live_pyz = sys.argv[1]
expected_pred_ref = sys.argv[2]
expected_pred_id = sys.argv[3]
expected_target_ref = sys.argv[4]
expected_mgr_ref = sys.argv[5]
expected_broker_ref = sys.argv[6]
expected_launch_sha = sys.argv[7]
expected_usb_uuid = sys.argv[8]

sys.path.insert(0, live_pyz)
from n3w_t1_core_updater_ha_recovery_startup import LocalHaPredecessorRuntime
from n3w_t1_portable_image_identity import observe_docker_image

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
    raise SystemExit("target_2026_10_0_unexpectedly_present")

self_test = runtime.acceptance_observer().run_monitoring_self_test()
if self_test.verdict != "PASS" or not self_test.sha256:
    raise SystemExit("monitoring_self_test_failed")

mount = runtime._original_mountpoint(expected_usb_uuid)
usb_vfs = os.statvfs(mount)
root_vfs = os.statvfs("/")

print(
    json.dumps(
        {
            "launch_sha256": binding["launch_sha256"],
            "self_test_sha256": self_test.sha256,
            "usb_mount": str(mount),
            "usb_available_bytes": usb_vfs.f_bavail * usb_vfs.f_frsize,
            "root_available_bytes": root_vfs.f_bavail * root_vfs.f_frsize,
        },
        sort_keys=True,
    )
)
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
print(
    json.dumps(
        {
            "file_sha256": hashlib.sha256(raw).hexdigest(),
            "tx": doc,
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


def _wait_retry_service_idle(timeout_seconds: int = 900) -> str:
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


def _probe_runtime(paths: RemotePaths) -> dict[str, Any]:
    res = run_cmd(
        (
            "/usr/bin/python3",
            "-I",
            "-c",
            REMOTE_RUNTIME_PROBE_SCRIPT,
            str(paths.live_pyz),
            EXPECTED_PREDECESSOR_REF,
            EXPECTED_PREDECESSOR_ID,
            EXPECTED_TARGET_REF,
            EXPECTED_MANAGER_REF,
            EXPECTED_BROKER_REF,
            EXPECTED_LAUNCH_SHA256,
            EXPECTED_USB_UUID,
        ),
        timeout=180,
    )
    return json.loads(res.stdout.decode("utf-8"))


def _validate_tx_doc(paths: RemotePaths) -> tuple[str, dict[str, Any]]:
    res = run_cmd(
        (
            "/usr/bin/python3",
            "-I",
            "-c",
            REMOTE_VALIDATE_TX_SCRIPT,
            str(paths.live_pyz),
            str(paths.tx_file),
        ),
        timeout=60,
    )
    parsed = json.loads(res.stdout.decode("utf-8"))
    return parsed["file_sha256"], parsed["tx"]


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


def _read_tx(paths: RemotePaths) -> dict[str, Any]:
    return json.loads(paths.tx_file.read_text(encoding="utf-8"))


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


def _build_install_authorization_id(label: str) -> str:
    safe = "".join(ch if ch.isalnum() or ch in "_-" else "_" for ch in label.upper())
    return f"N3W_T1_CORE_UPDATER_R8V13_10_{safe}_{secrets.token_hex(8)}"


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
    auth_id = _build_install_authorization_id(label)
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


def _trigger_product_retry_and_wait_tx(
    paths: RemotePaths,
    tx_id: str,
    predicate: Any,
    *,
    timeout_seconds: int = 900,
    poll_interval: float = 3.0,
) -> dict[str, Any]:
    _wait_retry_service_idle(timeout_seconds=600)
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


def run_remote_full(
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
    if _systemd_state(RETRY_TIMER) != "active" or _systemd_state(IPC_SOCKET_UNIT) != "active":
        raise GateError("updater_control_plane_not_active")

    staged_manifest = paths.stage_dir / "approved-manifest.json"
    if not staged_manifest.is_file() or sha256_file(staged_manifest) != manifest_sha256:
        raise GateError("staged_manifest_drift")

    print("PHASE=PRECHECK_TX_C1", flush=True)
    probe = _probe_runtime(paths)
    usb_mount = Path(probe["usb_mount"])
    usb_balloon_dir = usb_mount / USB_BALLOON_DIRNAME
    usb_balloon = usb_balloon_dir / USB_BALLOON_FILENAME
    source_tar = usb_mount / "N3W-OTA" / EXPECTED_TX_A_ID / "target.tar"
    if not source_tar.is_file() or source_tar.lstat().st_size != EXPECTED_TARGET_ARCHIVE_SIZE:
        raise GateError("tx_a_target_tar_missing_or_size_drift")
    for hist_id in (EXPECTED_TX_A_ID, EXPECTED_TX_B1_ID, EXPECTED_TX_B2_ID):
        if not (usb_mount / "N3W-OTA" / hist_id).is_dir():
            raise GateError(f"historical_usb_dir_missing:{hist_id}")

    print(f"HOST_ED25519_FINGERPRINT={fingerprint}")
    print(f"LIVE_RECOVERY_PYZ_SHA256={EXPECTED_LIVE_PYZ_SHA256}")
    print(f"PRECHECK_USB_AVAILABLE_BYTES={probe['usb_available_bytes']}")
    print(f"PRECHECK_ROOT_AVAILABLE_BYTES={probe['root_available_bytes']}", flush=True)

    try:
        # Ensure no leftover balloon exists while Tx C1 finishes reaching U4
        shutil.rmtree(usb_balloon_dir, ignore_errors=True)
        paths.root_balloon.unlink(missing_ok=True)

        # ---- Part A: Verify Tx C1 reached U4 via natural same-tx continuation ----
        print("PHASE=TX_C1_WAIT_FOR_U4", flush=True)
        _, tx_c1 = _validate_tx_doc(paths)
        if tx_c1.get("transaction_id_sha256") != EXPECTED_TX_C1_ID:
            raise GateError(f"unexpected_active_tx:{tx_c1.get('transaction_id_sha256')}")
        if tx_c1.get("status") != "ACTIVE":
            raise GateError(f"tx_c1_not_active:{tx_c1.get('status')}:{tx_c1.get('phase')}")
        if tx_c1.get("phase") not in {
            "U4_READY_TO_INSTALL",
            "U5_INSTALL_REQUESTED_REVALIDATING",
        }:
            tx_c1 = _trigger_product_retry_and_wait_tx(
                paths,
                EXPECTED_TX_C1_ID,
                lambda d: d.get("status") == "ACTIVE"
                and d.get("phase") == "U4_READY_TO_INSTALL"
                and d.get("failure_code") is None,
                timeout_seconds=900,
                poll_interval=5.0,
            )
        if "predecessor_start" in tx_c1 or tx_c1.get("authorization_claimed") is not False:
            raise GateError("tx_c1_already_past_u5_pre_stop_boundary")
        _wait_retry_service_idle(timeout_seconds=120)
        c1_events = tx_c1.get("usb_capacity_events") or []
        c1_ops = [(e["operation"], e["capacity_pass"], e["actual_written_bytes"] is not None) for e in c1_events]
        if (
            ("target_archive", False, False) not in c1_ops
            or ("target_archive", True, True) not in c1_ops
            or ("predecessor_archive", True, True) not in c1_ops
        ):
            raise GateError(f"tx_c1_u4_capacity_events_unexpected:{c1_ops}")
        print(f"TX_C1_ID={EXPECTED_TX_C1_ID}")
        print(f"TX_C1_RESUMED_PHASE={tx_c1.get('phase')}")
        print("TX_C1_TARGET_BLOCK_AND_SAME_TX_CONTINUE_U4_PASS=true", flush=True)

        # ---- Part B: Tx C1 non-blocked U4/U5 reject replace + pre-stop '/' shortage ----
        print("PHASE=TX_C1_NON_REPLACEABLE_U4_AND_PRESTOP_ROOT_SHORTAGE", flush=True)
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
            raise GateError(f"non_blocked_u4_replace_unexpected:{replace_u4.returncode}")
        print("TX_C1_NON_BLOCKED_U4_REJECT_REPLACE_PASS=true", flush=True)

        ha_started_before = _ha_container_started_at()
        rb_pre = _set_root_balloon(paths.root_balloon, ROOT_BALLOON_ALLOC_BYTES)
        print(f"TX_C1_PRESTOP_ROOT_BALLOON={json.dumps(rb_pre, sort_keys=True)}", flush=True)
        try:
            if _read_tx(paths).get("phase") == "U4_READY_TO_INSTALL":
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
            _issue_install_authority(paths, EXPECTED_TX_C1_ID, "tx-c1-prestop")
            tx_c1_prestop = _trigger_product_retry_and_wait_tx(
                paths,
                EXPECTED_TX_C1_ID,
                lambda d: d.get("status") == "ACTIVE"
                and d.get("phase") == "U4_READY_TO_INSTALL"
                and d.get("failure_code") == "ha_usb_install_revalidation_failed",
                timeout_seconds=480,
                poll_interval=5.0,
            )
            if (
                "predecessor_start" in tx_c1_prestop
                or tx_c1_prestop.get("authorization_claimed") is not False
                or _ha_container_started_at() != ha_started_before
            ):
                raise GateError("tx_c1_prestop_root_shortage_stopped_ha")
        finally:
            paths.root_balloon.unlink(missing_ok=True)
        print("TX_C1_PRESTOP_ROOT_SHORTAGE_PASS=true", flush=True)

        # ---- Part C: Tx C1 post-stop protected_data_backup USB shortage + auto-restore ----
        print("PHASE=TX_C1_POST_STOP_BACKUP_USB_SHORTAGE_AUTO_RESTORE", flush=True)
        _wait_retry_service_idle(timeout_seconds=60)
        b_bak = _set_usb_balloon(usb_balloon, BACKUP_SHORT_USB_FREE_BYTES)
        if not (256 * 1024 <= b_bak["avail_after"] <= 1_600_000):
            raise GateError(f"tx_c1_backup_usb_window_invalid:{b_bak}")
        print(f"TX_C1_BACKUP_USB_BALLOON={json.dumps(b_bak, sort_keys=True)}", flush=True)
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
            _issue_install_authority(paths, EXPECTED_TX_C1_ID, "tx-c1-backup-short")
            _trigger_product_retry_and_wait_tx(
                paths,
                EXPECTED_TX_C1_ID,
                lambda d: d.get("status") == "ROLLED_BACK"
                and d.get("recovery_required") is False,
                timeout_seconds=600,
                poll_interval=5.0,
            )
        finally:
            usb_balloon.unlink(missing_ok=True)

        c1_sha, c1_term = _validate_tx_doc(paths)
        c1_term_events = c1_term.get("usb_capacity_events") or []
        if (
            c1_term.get("status") != "ROLLED_BACK"
            or c1_term.get("phase") != "U7_HA_QUIESCED_DATA_BACKUP_PREPARING"
            or c1_term.get("failure_code") != "ha_usb_backup_space_insufficient"
            or c1_term.get("pre_cutover_predecessor_restored") is not True
            or c1_term.get("authorization_claimed") is not False
            or c1_term.get("authorization_consumed") is not False
            or not c1_term_events
            or c1_term_events[-1]["operation"] != "protected_data_backup"
            or c1_term_events[-1]["capacity_pass"] is not False
            or c1_term_events[-1]["actual_written_bytes"] is not None
            or (usb_mount / "N3W-OTA" / EXPECTED_TX_C1_ID / "ha-backup").exists()
        ):
            raise GateError("tx_c1_backup_shortage_terminal_invariants_drift")
        probe_after_c1 = _probe_runtime(paths)
        print(f"TX_C1_TERMINAL_FILE_SHA256={c1_sha}")
        print(f"TX_C1_CAPACITY_EVENTS={json.dumps(c1_term_events, sort_keys=True)}")
        print(f"TX_C1_POST_RESTORE_SELF_TEST_SHA256={probe_after_c1['self_test_sha256']}")
        print(f"USB_AVAILABLE_AFTER_TX_C1={probe_after_c1['usb_available_bytes']}")
        print("TX_C1_POST_STOP_BACKUP_SHORTAGE_AUTO_RESTORE_PASS=true", flush=True)

        # ---- Part D: Re-materialize candidate 2026.10.0 for Tx C2 & Tx C3 ----
        print("PHASE=MATERIALIZE_CANDIDATE_FOR_TX_C2_C3", flush=True)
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
            raise GateError("materialize_candidate_c2_c3_invalid")
        print(f"CANDIDATE_TARGET_SOURCE_C2_C3={target_source}", flush=True)

        # ---- Part E: Tx C2 target_archive insufficient + IPC status + WAITING + replace with fresh PREPARE ----
        print("PHASE=TX_C2_TARGET_SHORTAGE_AND_REPLACE_BY_TX_C3", flush=True)
        b_c2 = _set_usb_balloon(usb_balloon, TARGET_SHORT_USB_FREE_BYTES)
        print(f"TX_C2_USB_BALLOON={json.dumps(b_c2, sort_keys=True)}", flush=True)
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
        if tx_c2_id in {EXPECTED_TX_A_ID, EXPECTED_TX_B1_ID, EXPECTED_TX_B2_ID, EXPECTED_TX_C1_ID}:
            raise GateError("tx_c2_reused_id")
        print(f"TX_C2_ID={tx_c2_id}", flush=True)

        _issue_prepare_authority(paths, tx_c2_id, target_source, "tx-c2")
        tx_c2_blocked = _trigger_product_retry_and_wait_tx(
            paths,
            tx_c2_id,
            lambda d: d.get("phase") == "U3_TARGET_DOWNLOADING_VERIFYING"
            and d.get("failure_code") == "ha_usb_target_space_insufficient",
            timeout_seconds=180,
        )
        c2_events = tx_c2_blocked.get("usb_capacity_events") or []
        if (
            len(c2_events) != 1
            or c2_events[0]["operation"] != "target_archive"
            or c2_events[0]["capacity_pass"] is not False
            or c2_events[0]["actual_written_bytes"] is not None
            or (usb_mount / "N3W-OTA" / tx_c2_id / "target.tar").exists()
        ):
            raise GateError(f"tx_c2_target_block_invariants_drift:{c2_events}")

        ipc_c2 = _ipc_status(paths)
        if ipc_c2.get("error_code") != "ha_usb_target_space_insufficient":
            raise GateError(f"tx_c2_ipc_error_code_drift:{ipc_c2}")
        wait_c2 = run_cmd(
            ("/usr/bin/python3", "-I", str(paths.live_pyz), "--resume-pending"),
            timeout=60,
        )
        if "PREPARE_WAITING_FOR_USB_SPACE" not in wait_c2.stdout.decode("utf-8", "replace"):
            raise GateError("tx_c2_expected_waiting")
        if len(_read_tx(paths).get("usb_capacity_events") or []) != 1:
            raise GateError("tx_c2_waiting_repeated_event")
        print(f"TX_C2_IPC_STATUS={json.dumps(ipc_c2, sort_keys=True)}")
        print("TX_C2_TARGET_SHORTAGE_WAITING_PASS=true", flush=True)

        # Replace capacity-blocked U3 Tx C2 with fresh PREPARE -> Tx C3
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
        tx_c3 = _read_tx(paths)
        tx_c3_id = tx_c3["transaction_id_sha256"]
        if tx_c3_id == tx_c2_id or tx_c3.get("phase") != "U1_PREPARE_REQUESTED":
            raise GateError("tx_c3_replacement_failed")
        archived_c2 = [
            p for p in (paths.state_root / "history").glob("*-homeassistant-usb-*.json")
            if json.loads(p.read_text(encoding="utf-8")).get("transaction_id_sha256") == tx_c2_id
        ]
        if not archived_c2 or not (usb_mount / "N3W-OTA" / tx_c2_id).is_dir():
            raise GateError("tx_c2_archive_or_usb_dir_missing")
        print(f"TX_C3_ID={tx_c3_id}")
        print("TX_C2_REPLACED_BY_FRESH_TX_C3_PASS=true", flush=True)

        # ---- Part F: Tx C3 predecessor_archive insufficient -> remove balloon -> reuse target.tar to U4 ----
        print("PHASE=TX_C3_PREDECESSOR_SHORTAGE_AND_CONTINUE_TO_U4", flush=True)
        _wait_retry_service_idle(timeout_seconds=60)
        b_c3 = _set_usb_balloon(usb_balloon, PREDECESSOR_SHORT_USB_FREE_BYTES)
        print(f"TX_C3_USB_BALLOON={json.dumps(b_c3, sort_keys=True)}", flush=True)
        _issue_prepare_authority(paths, tx_c3_id, target_source, "tx-c3")
        tx_c3_pred_blocked = _trigger_product_retry_and_wait_tx(
            paths,
            tx_c3_id,
            lambda d: d.get("phase") == "U3_TARGET_DOWNLOADING_VERIFYING"
            and d.get("failure_code") == "ha_usb_predecessor_space_insufficient",
            timeout_seconds=900,
            poll_interval=5.0,
        )
        c3_target = usb_mount / "N3W-OTA" / tx_c3_id / "target.tar"
        c3_pred = usb_mount / "N3W-OTA" / tx_c3_id / "predecessor.tar"
        if not c3_target.is_file() or c3_pred.exists():
            raise GateError("tx_c3_target_or_pred_file_state_invalid")
        c3_target_stat_before = (
            c3_target.lstat().st_ino,
            c3_target.lstat().st_mtime_ns,
            c3_target.lstat().st_size,
        )
        ipc_c3_pred = _ipc_status(paths)
        if ipc_c3_pred.get("error_code") != "ha_usb_predecessor_space_insufficient":
            raise GateError(f"tx_c3_pred_ipc_drift:{ipc_c3_pred}")
        c3_events_before_wait = len(tx_c3_pred_blocked.get("usb_capacity_events") or [])
        wait_c3 = run_cmd(
            ("/usr/bin/python3", "-I", str(paths.live_pyz), "--resume-pending"),
            timeout=60,
        )
        if "PREPARE_WAITING_FOR_USB_SPACE" not in wait_c3.stdout.decode("utf-8", "replace"):
            raise GateError("tx_c3_pred_expected_waiting")
        if len(_read_tx(paths).get("usb_capacity_events") or []) != c3_events_before_wait:
            raise GateError("tx_c3_pred_waiting_repeated_event")
        print(f"TX_C3_PREDECESSOR_IPC_STATUS={json.dumps(ipc_c3_pred, sort_keys=True)}")
        print("TX_C3_PREDECESSOR_SHORTAGE_WAITING_PASS=true", flush=True)

        # Remove USB balloon -> same-tx continuation reusing target.tar to U4
        _wait_retry_service_idle(timeout_seconds=60)
        usb_balloon.unlink(missing_ok=True)
        _trigger_product_retry_and_wait_tx(
            paths,
            tx_c3_id,
            lambda d: d.get("status") == "ACTIVE"
            and d.get("phase") == "U4_READY_TO_INSTALL"
            and d.get("failure_code") is None,
            timeout_seconds=900,
            poll_interval=5.0,
        )
        c3_target_stat_after = (
            c3_target.lstat().st_ino,
            c3_target.lstat().st_mtime_ns,
            c3_target.lstat().st_size,
        )
        if c3_target_stat_after != c3_target_stat_before or not c3_pred.is_file():
            raise GateError("tx_c3_target_rewritten_or_pred_missing")
        print("TX_C3_SAME_TX_U4_REUSED_TARGET_PASS=true", flush=True)

        # ---- Part G: Tx C3 post-stop internal '/' shortage in U7 + auto-restore ----
        print("PHASE=TX_C3_POST_STOP_INTERNAL_ROOT_SHORTAGE_AUTO_RESTORE", flush=True)
        _wait_retry_service_idle(timeout_seconds=60)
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
        _issue_install_authority(paths, tx_c3_id, "tx-c3-poststop-root")
        run_cmd(("systemctl", "start", "--no-block", RETRY_SERVICE), timeout=60)

        injected_root = False
        deadline = time.monotonic() + 900
        last_summary = ""
        try:
            while time.monotonic() < deadline:
                doc = _read_tx(paths)
                if doc.get("transaction_id_sha256") != tx_c3_id:
                    raise GateError("tx_c3_id_drift_during_poststop")
                phase = doc.get("phase")
                status = doc.get("status")
                svc_state = _systemd_state(RETRY_SERVICE)
                summary = f"svc:{svc_state}|status:{status}|phase:{phase}|fail:{doc.get('failure_code')}|rec:{doc.get('recovery_required')}|injected:{injected_root}"
                if summary != last_summary:
                    print(f"OBSERVE_C3={summary}", flush=True)
                    last_summary = summary
                if not injected_root and phase == "U7_HA_QUIESCED_DATA_BACKUP_PREPARING":
                    rb_post = _set_root_balloon(paths.root_balloon, ROOT_BALLOON_ALLOC_BYTES)
                    injected_root = True
                    print(f"TX_C3_POST_STOP_ROOT_BALLOON={json.dumps(rb_post, sort_keys=True)}", flush=True)
                if (
                    injected_root
                    and svc_state in {"inactive", "failed"}
                    and status == "ROLLED_BACK"
                    and doc.get("recovery_required") is False
                ):
                    break
                if status in {"COMMITTED", "ROLLED_BACK"} and not injected_root:
                    raise GateError(f"tx_c3_ended_before_root_injection:{status}:{phase}")
                time.sleep(0.5 if not injected_root else 3.0)
            else:
                raise GateError(f"tx_c3_poststop_timeout:{last_summary}")
        finally:
            paths.root_balloon.unlink(missing_ok=True)

        c3_sha, c3_term = _validate_tx_doc(paths)
        c3_events = c3_term.get("usb_capacity_events") or []
        c3_ops = [(e["operation"], e["capacity_pass"], e["actual_written_bytes"] is not None) for e in c3_events]
        if (
            c3_term.get("status") != "ROLLED_BACK"
            or c3_term.get("phase") != "U7_HA_QUIESCED_DATA_BACKUP_PREPARING"
            or c3_term.get("failure_code") != "ha_usb_capacity_not_verified"
            or c3_term.get("pre_cutover_predecessor_restored") is not True
            or c3_term.get("recovery_required") is not False
            or c3_term.get("authorization_claimed") is not False
            or c3_term.get("authorization_consumed") is not False
            or c3_term.get("authorization_id_sha256") is not None
            or ("target_archive", True, True) not in c3_ops
            or ("predecessor_archive", False, False) not in c3_ops
            or ("predecessor_archive", True, True) not in c3_ops
            or ("protected_data_backup", True, True) not in c3_ops
        ):
            raise GateError(f"tx_c3_terminal_invariants_drift:{c3_term.get('failure_code')}:{c3_ops}")
    finally:
        paths.root_balloon.unlink(missing_ok=True)
        shutil.rmtree(usb_balloon_dir, ignore_errors=True)
        shutil.rmtree(paths.stage_dir, ignore_errors=True)

    print("PHASE=FINAL_VERIFY", flush=True)
    final_probe = _probe_runtime(paths)
    for hist_id in (
        EXPECTED_TX_A_ID,
        EXPECTED_TX_B1_ID,
        EXPECTED_TX_B2_ID,
        EXPECTED_TX_C1_ID,
        tx_c2_id,
        tx_c3_id,
    ):
        if not (usb_mount / "N3W-OTA" / hist_id).is_dir():
            raise GateError(f"final_usb_dir_missing:{hist_id}")
    if (usb_mount / "N3W-OTA" / tx_c2_id / "target.tar").exists():
        raise GateError("tx_c2_unexpected_target_tar")

    guard = run_cmd(
        ("/usr/bin/python3", "-I", str(paths.live_pyz), "--check-application-start"),
        check=False,
        timeout=60,
    )
    if guard.returncode != 0:
        raise GateError(f"boot_guard_failed:{guard.returncode}")

    print(f"TX_C1_ID={EXPECTED_TX_C1_ID}")
    print(f"TX_C1_TERMINAL_FILE_SHA256={c1_sha}")
    print(f"TX_C2_ID={tx_c2_id}")
    print(f"TX_C3_ID={tx_c3_id}")
    print(f"TX_C3_TERMINAL_FILE_SHA256={c3_sha}")
    print(f"TX_C3_CAPACITY_EVENTS={json.dumps(c3_events, sort_keys=True)}")
    print(f"FINAL_LAUNCH_SHA256={final_probe['launch_sha256']}")
    print(f"FINAL_SELF_TEST_SHA256={final_probe['self_test_sha256']}")
    print(f"USB_AVAILABLE_BYTES_AFTER={final_probe['usb_available_bytes']}")
    print(f"ROOT_AVAILABLE_BYTES_AFTER={final_probe['root_available_bytes']}")
    print("BOOT_GUARD_CHECK=PASS")
    print("BALLOONS_CLEANED=true")
    print("HISTORICAL_USB_DIRS_PRESERVED=true")
    print("KF_158_LIVE_VERIFIED=true")
    print("RESULT=R8V13_10_FULL_DYNAMIC_CAPACITY_FAULT_INJECTION_PASS")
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

    with tempfile.TemporaryDirectory(prefix="n3w-r8v13-10-full-") as raw_tmp:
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
        description="R8V13-10 complete non-destructive dynamic capacity fault injection"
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
            return run_remote_full(cfg["manifest_sha256"])
        return run_local_driver(args.repo)
    except GateError as error:
        print(f"GATE_STOP={error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
