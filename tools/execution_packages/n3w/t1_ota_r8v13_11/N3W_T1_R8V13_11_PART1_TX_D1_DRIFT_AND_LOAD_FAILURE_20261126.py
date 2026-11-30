#!/usr/bin/env python3
"""R8V13-11 Part 1 (Tx D1): Archive/identity drift & post-release target-load failure recovery.

Strictly bound to chrenguo-stack/HomeAssistant_Anti and spare-T1 post-R8V13-10 baseline:
  - Live ha-recovery.pyz: 26afb32e... (KF-156 + KF-157 + KF-158)
  - Terminal Tx C4: e32c73ef... (ROLLED_BACK, sha256 49bad2b2...)
  - Live HA: local/n3w-homeassistant:2026.10.0-0c73235a (sha256:c261fa53..., launch 6df314ff...)
  - Forward target archive: eba1da95... (835,309,535 bytes .tar.gz, read-only from N3W-OTA/f16cc8ee.../target.tar)

Covers R8V13-11 Fault Classes 1 & 2 on fresh Tx D1 without modifying product code/config
or corrupting any historical archive or user data:
  - Sub-case 1a (pre-stop archive drift):
      At U4, flip 1 byte at tail of N3W-OTA/<Tx D1>/target.tar -> submit INSTALL & issue
      one-shot INSTALL_AUTHORITY -> verify U5 fails closed back to U4
      (ha_usb_install_revalidation_failed) without stopping HA or claiming authorization ->
      restore the exact 1 byte and verify exact SHA256 eba1da95...
  - Sub-case 1b (post-release archive drift & target load failure):
      Submit INSTALL (U4 -> U5) reusing the unconsumed INSTALL_AUTHORITY -> wait for
      U9/U10 (predecessor 2026.10.0 image release boundary) -> flip 1 byte at tail of
      N3W-OTA/<Tx D1>/target.tar -> product rejects corrupted target before docker load
      and automatically executes _reconcile_predecessor_release() -> reloads exact
      2026.10.0 predecessor image from USB, restarts services, verifies resident
      predecessor health, and closes durable U13B_ROLLED_BACK.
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

APPROVAL_ENV = "N3W_T1_R8V13_11_PART1_APPROVED"
SSH_TARGET_ENV = "N3W_T1_SSH_TARGET"
ALLOWED_REPO_SLUG = "chrenguo-stack/HomeAssistant_Anti"

TARGET_MANIFEST_REL = "infra/n3w-t1/upgrades/homeassistant-2026.10.4.json"
EXPECTED_TARGET_MANIFEST_BLOB = "6966b4fe4d7620ccc436643cc840da9ae95e6010"
RELEASE_IDENTITY = "homeassistant-r8-v13-2026.10.4-r8v13-11-d1"
TARGET_VERSION = "2026.10.4"

EXPECTED_HOST_ED25519_FINGERPRINT = (
    "SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE"
)
EXPECTED_LIVE_PYZ_SHA256 = (
    "26afb32ebc02d929818f2263d7b624f294c892692913f2de8cf732980911d3dd"
)
EXPECTED_TX_B2_ID = (
    "f16cc8ee83c01671b95a7e8b8a6d15de2b24a804a103ed0a9d2d04f476c6805d"
)
EXPECTED_TX_C4_ID = (
    "e32c73efe2d8cba2f4339b552eedbfa1a3d0592a0eb21a8e1a4565b139598a86"
)
EXPECTED_TX_C4_FILE_SHA256 = (
    "49bad2b25fea9368feb47ced862156916adb326d401de37ddbe5cc644f4c855d"
)
EXPECTED_PREDECESSOR_REF = "local/n3w-homeassistant:2026.10.0-0c73235a"
EXPECTED_PREDECESSOR_ID = (
    "sha256:c261fa53f30508951833492ba2a19af6cfbb6aa8f2806b531d8f5c6599265306"
)
EXPECTED_TARGET_REF = "local/n3w-homeassistant:2026.10.4-5881590f"
EXPECTED_TARGET_ARCHIVE_SHA256 = (
    "eba1da958fc9c759c30d1cb34445c364e895bcd8d5e6c0d8392ab6849ece9973"
)
EXPECTED_TARGET_ARCHIVE_SIZE = 835309535
EXPECTED_MANAGER_REF = "local/greenhouse-manager:fresh-1cae18039eee"
EXPECTED_BROKER_REF = "local/n3w-mosquitto:2.1.2-3184566d"
EXPECTED_LAUNCH_SHA256 = (
    "6df314ff886a9960c1ee9c52928391d4d36cc288242425bccb16ad1c00c8209d"
)
EXPECTED_USB_UUID = "b72ac2fc-79a0-4fb8-888e-f35b0114f959"

LIVE_PYZ = Path("/opt/n3w-t1-core-updater/ha-recovery.pyz")
UPDATER_STATE_ROOT = Path("/var/lib/n3w-t1-core-updater")
TX_FILE = UPDATER_STATE_ROOT / "homeassistant-usb-upgrade.json"
HOST_ED25519_PUB = Path("/etc/ssh/ssh_host_ed25519_key.pub")
REMOTE_STAGE_DIR = Path("/tmp/n3w-r8v13-11-part1-d1-20261126")

RETRY_SERVICE = "n3w-t1-ha-recovery-retry.service"
RETRY_TIMER = "n3w-t1-ha-recovery-retry.timer"
IPC_SOCKET_UNIT = "n3w-t1-ha-ota-ipc.socket"
AUTHORITY_TTL_SECONDS = 14400  # 4 hours
TAIL_FLIP_BACK_OFFSET = 4096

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
    raise SystemExit("target_2026_10_4_unexpectedly_present")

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

REMOTE_INSTALL_BINDING_SCRIPT = r"""
import json
import sys

sys.path.insert(0, sys.argv[1])
from n3w_t1_core_updater_ha_recovery_startup import requested_install_binding_sha256

with open(sys.argv[2], encoding="utf-8") as fh:
    doc = json.load(fh)
print(requested_install_binding_sha256(doc))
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
        while True:
            chunk = stream.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def flip_byte_in_place(path: Path, offset: int) -> tuple[int, int]:
    """XOR 0x01 at an exact byte offset without changing inode or file size."""
    if not path.is_file() or path.is_symlink():
        raise GateError(f"flip_target_invalid:{path}")
    size = path.lstat().st_size
    if offset < 0 or offset >= size:
        raise GateError(f"flip_offset_out_of_range:{offset}:{size}")
    with path.open("r+b") as fh:
        fh.seek(offset)
        orig = fh.read(1)
        if len(orig) != 1:
            raise GateError("flip_read_short")
        flipped = bytes([orig[0] ^ 0x01])
        fh.seek(offset)
        fh.write(flipped)
        fh.flush()
        os.fsync(fh.fileno())
    return orig[0], flipped[0]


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


def _build_install_authorization_id(label: str) -> str:
    safe = "".join(ch if ch.isalnum() or ch in "_-" else "_" for ch in label.upper())
    return f"N3W_T1_CORE_UPDATER_R8V13_11_{safe}_{secrets.token_hex(8)}"


def _systemd_state(unit: str) -> str:
    return (
        run_cmd(("systemctl", "is-active", unit), check=False, timeout=30)
        .stdout.decode("utf-8", "replace")
        .strip()
    )


def _wait_retry_service_idle(timeout_seconds: int = 600) -> str:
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


def _write_private_json(path: Path, payload: dict[str, Any]) -> None:
    raw = (json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())


def _materialize_candidate(
    paths: RemotePaths, staged_manifest: Path, manifest_sha256: str, source_tar: Path
) -> str:
    expires_at = int(time.time()) + AUTHORITY_TTL_SECONDS
    res = run_cmd(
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
    doc = json.loads(res.stdout.decode("utf-8"))
    target_source = doc.get("target_source")
    if (
        doc.get("status") != "CANDIDATE_MATERIALIZED"
        or doc.get("release_identity") != RELEASE_IDENTITY
        or not isinstance(target_source, str)
    ):
        raise GateError("materialize_candidate_invalid")
    return target_source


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
    binding_sha = (
        run_cmd(
            (
                "/usr/bin/python3",
                "-I",
                "-c",
                REMOTE_INSTALL_BINDING_SCRIPT,
                str(paths.live_pyz),
                str(paths.tx_file),
            ),
            timeout=60,
        )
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
    timeout_seconds: int = 1800,
    poll_interval: float = 5.0,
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


def run_remote_part1_tx_d1(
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
    if sha256_file(paths.tx_file) != EXPECTED_TX_C4_FILE_SHA256:
        raise GateError("prior_tx_c4_file_sha256_drift")
    if _systemd_state(RETRY_TIMER) != "active" or _systemd_state(IPC_SOCKET_UNIT) != "active":
        raise GateError("updater_control_plane_not_active")
    _wait_retry_service_idle(timeout_seconds=120)

    staged_manifest = paths.stage_dir / "approved-manifest.json"
    if not staged_manifest.is_file() or sha256_file(staged_manifest) != manifest_sha256:
        raise GateError("staged_manifest_drift")

    print("PHASE=PRECHECK_TX_D1", flush=True)
    _, tx_c4 = _validate_tx_doc(paths)
    if (
        tx_c4.get("transaction_id_sha256") != EXPECTED_TX_C4_ID
        or tx_c4.get("status") != "ROLLED_BACK"
        or tx_c4.get("recovery_required") is not False
    ):
        raise GateError("tx_c4_not_terminal")

    probe = _probe_runtime(paths)
    usb_mount = Path(probe["usb_mount"])
    source_tar = usb_mount / "N3W-OTA" / EXPECTED_TX_B2_ID / "target.tar"
    if (
        not source_tar.is_file()
        or source_tar.is_symlink()
        or source_tar.lstat().st_size != EXPECTED_TARGET_ARCHIVE_SIZE
        or sha256_file(source_tar) != EXPECTED_TARGET_ARCHIVE_SHA256
    ):
        raise GateError("tx_b2_target_tar_missing_or_drift")
    if probe["usb_available_bytes"] < 10 * 1024**3:
        raise GateError(f"usb_free_too_low:{probe['usb_available_bytes']}")

    print(f"HOST_ED25519_FINGERPRINT={fingerprint}")
    print(f"LIVE_RECOVERY_PYZ_SHA256={EXPECTED_LIVE_PYZ_SHA256}")
    print(f"PRECHECK_USB_AVAILABLE_BYTES={probe['usb_available_bytes']}")
    print(f"PRECHECK_ROOT_AVAILABLE_BYTES={probe['root_available_bytes']}", flush=True)

    try:
        # ---- Step 1: Prepare fresh Tx D1 to U4 ----
        print("PHASE=TX_D1_PREPARE_TO_U4", flush=True)
        target_source = _materialize_candidate(paths, staged_manifest, manifest_sha256, source_tar)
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
        tx_d1_id = _read_tx(paths)["transaction_id_sha256"]
        if tx_d1_id in {EXPECTED_TX_B2_ID, EXPECTED_TX_C4_ID}:
            raise GateError("tx_d1_reused_historical_id")
        print(f"TX_D1_ID={tx_d1_id}", flush=True)
        _issue_prepare_authority(paths, tx_d1_id, target_source, "tx-d1")
        _trigger_product_retry_and_wait_tx(
            paths,
            tx_d1_id,
            lambda d: d.get("status") == "ACTIVE"
            and d.get("phase") == "U4_READY_TO_INSTALL"
            and d.get("failure_code") is None,
            timeout_seconds=1800,
            poll_interval=10.0,
        )
        d1_target = usb_mount / "N3W-OTA" / tx_d1_id / "target.tar"
        if not d1_target.is_file() or d1_target.lstat().st_size != EXPECTED_TARGET_ARCHIVE_SIZE:
            raise GateError("tx_d1_target_tar_missing")
        flip_offset = EXPECTED_TARGET_ARCHIVE_SIZE - TAIL_FLIP_BACK_OFFSET
        print("TX_D1_U4_READY_PASS=true", flush=True)

        # ---- Step 2: Sub-case 1a — Pre-stop archive drift (U4 -> U5 -> U4, HA untouched) ----
        print("PHASE=SUBCASE_1A_PRESTOP_ARCHIVE_DRIFT", flush=True)
        ha_started_before = _ha_container_started_at()
        orig_1a, flipped_1a = flip_byte_in_place(d1_target, flip_offset)
        print(f"SUBCASE_1A_FLIPPED_OFFSET={flip_offset}|orig={orig_1a}|flipped={flipped_1a}", flush=True)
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
            auth_sha_d1 = _issue_install_authority(paths, tx_d1_id, "tx-d1")
            print(f"TX_D1_INSTALL_AUTHORITY_ID_SHA256={auth_sha_d1}", flush=True)
            tx_d1_1a = _trigger_product_retry_and_wait_tx(
                paths,
                tx_d1_id,
                lambda d: d.get("status") == "ACTIVE"
                and d.get("phase") == "U4_READY_TO_INSTALL"
                and d.get("failure_code") == "ha_usb_install_revalidation_failed",
                timeout_seconds=600,
                poll_interval=5.0,
            )
            if (
                "predecessor_start" in tx_d1_1a
                or tx_d1_1a.get("authorization_claimed") is not False
                or tx_d1_1a.get("authorization_consumed") is not False
                or _ha_container_started_at() != ha_started_before
            ):
                raise GateError("subcase_1a_unexpected_ha_stop_or_claim")
        finally:
            # Always restore the 1 flipped byte in Sub-case 1a
            flip_byte_in_place(d1_target, flip_offset)
        if sha256_file(d1_target) != EXPECTED_TARGET_ARCHIVE_SHA256:
            raise GateError("subcase_1a_restore_sha_drift")
        print("SUBCASE_1A_PRESTOP_ARCHIVE_DRIFT_PASS=true", flush=True)

        # ---- Step 3: Sub-case 1b — Post-U9/U10 archive drift -> target load failure -> U13B_ROLLED_BACK ----
        print("PHASE=SUBCASE_1B_POST_RELEASE_TARGET_LOAD_FAILURE_TO_U13B", flush=True)
        _wait_retry_service_idle(timeout_seconds=120)
        step3_since = f"@{int(time.time())}"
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
        # Note: reuse existing unconsumed INSTALL_AUTHORITY from Sub-case 1a!
        run_cmd(("systemctl", "start", "--no-block", RETRY_SERVICE), timeout=60)

        flipped_1b = False
        deadline = time.monotonic() + 2400
        last_summary = ""
        while time.monotonic() < deadline:
            doc = _read_tx(paths)
            if doc.get("transaction_id_sha256") != tx_d1_id:
                raise GateError("tx_d1_id_drift_during_1b")
            phase = doc.get("phase")
            status = doc.get("status")
            svc_state = _systemd_state(RETRY_SERVICE)
            summary = (
                f"svc:{svc_state}|status:{status}|phase:{phase}|fail:{doc.get('failure_code')}"
                f"|rec:{doc.get('recovery_required')}|rel:{doc.get('predecessor_release_observed')}"
                f"|tload:{'target_loaded_image_id' in doc}|preload:{'predecessor_reload_identity' in doc}"
                f"|flipped:{flipped_1b}"
            )
            if summary != last_summary:
                print(f"OBSERVE_D1={summary}", flush=True)
                last_summary = summary
            if not flipped_1b and phase in {
                "U9_LIVE_AUTHORIZATION_CLAIMED",
                "U10_INTERNAL_PREDECESSOR_CAPACITY_RELEASED",
            }:
                if "target_loaded_image_id" in doc:
                    raise GateError("subcase_1b_missed_target_load_window")
                o2, f2 = flip_byte_in_place(d1_target, flip_offset)
                flipped_1b = True
                print(f"SUBCASE_1B_FLIPPED_AT={phase}|offset={flip_offset}|orig={o2}|flipped={f2}", flush=True)
            if (
                flipped_1b
                and svc_state in {"inactive", "failed"}
                and status == "ROLLED_BACK"
                and phase == "U13B_ROLLED_BACK"
                and doc.get("recovery_required") is False
            ):
                break
            if status in {"COMMITTED", "ROLLED_BACK"} and not flipped_1b:
                raise GateError(f"subcase_1b_ended_before_flip:{status}:{phase}")
            time.sleep(0.25 if not flipped_1b else 5.0)
        else:
            raise GateError(f"subcase_1b_timeout:{last_summary}")

        d1_sha, d1_term = _validate_tx_doc(paths)
        if (
            d1_term.get("status") != "ROLLED_BACK"
            or d1_term.get("phase") != "U13B_ROLLED_BACK"
            or d1_term.get("recovery_required") is not False
            or d1_term.get("authorization_claimed") is not True
            or d1_term.get("authorization_consumed") is not True
            or d1_term.get("predecessor_release_observed") is not True
            or "predecessor_reload_identity" not in d1_term
            or "target_loaded_image_id" in d1_term
        ):
            raise GateError("tx_d1_u13b_invariants_drift")
    finally:
        shutil.rmtree(paths.stage_dir, ignore_errors=True)

    print("PHASE=FINAL_VERIFY", flush=True)
    final_probe = _probe_runtime(paths)
    ipc_final = _ipc_status(paths)
    if ipc_final.get("phase") != "ROLLED_BACK":
        raise GateError(f"tx_d1_final_ipc_phase_drift:{ipc_final}")
    if sha256_file(source_tar) != EXPECTED_TARGET_ARCHIVE_SHA256:
        raise GateError("source_tx_b2_target_tar_corrupted")
    guard = run_cmd(
        ("/usr/bin/python3", "-I", str(paths.live_pyz), "--check-application-start"),
        check=False,
        timeout=60,
    )
    if guard.returncode != 0:
        raise GateError(f"boot_guard_failed:{guard.returncode}")

    jlog = run_cmd(
        ("journalctl", "-u", RETRY_SERVICE, "--since", step3_since, "--no-pager"),
        check=False,
        timeout=30,
    ).stdout.decode("utf-8", "replace")
    digest_err_logged = (
        "ha_usb_recovery_archive_digest_mismatch" in jlog
        or "ha_usb_recovery_archive_changed" in jlog
    )

    print(f"TX_D1_ID={tx_d1_id}")
    print(f"TX_D1_TERMINAL_FILE_SHA256={d1_sha}")
    print(f"TX_D1_IPC_FINAL={json.dumps(ipc_final, sort_keys=True)}")
    print(f"TX_D1_ARCHIVE_DRIFT_LOGGED={str(digest_err_logged).lower()}")
    print(f"TX_D1_PREDECESSOR_RELOAD_SHA256={d1_term['predecessor_reload_identity']['archive_sha256']}")
    print(f"FINAL_LAUNCH_SHA256={final_probe['launch_sha256']}")
    print(f"FINAL_SELF_TEST_SHA256={final_probe['self_test_sha256']}")
    print(f"USB_AVAILABLE_BYTES_AFTER={final_probe['usb_available_bytes']}")
    print(f"ROOT_AVAILABLE_BYTES_AFTER={final_probe['root_available_bytes']}")
    print("SOURCE_TX_B2_TARGET_UNTOUCHED=true")
    print("BOOT_GUARD_CHECK=PASS")
    print("RESULT=R8V13_11_PART1_TX_D1_PASS")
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

    with tempfile.TemporaryDirectory(prefix="n3w-r8v13-11-d1-") as raw_tmp:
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
                timeout=5400,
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
        description="R8V13-11 Part 1 (Tx D1) archive drift & post-release target load failure recovery"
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
            return run_remote_part1_tx_d1(cfg["manifest_sha256"])
        return run_local_driver(args.repo)
    except GateError as error:
        print(f"GATE_STOP={error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
