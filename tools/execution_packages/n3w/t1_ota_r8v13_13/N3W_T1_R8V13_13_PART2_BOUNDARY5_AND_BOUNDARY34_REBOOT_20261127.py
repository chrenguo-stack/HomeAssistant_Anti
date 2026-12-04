#!/usr/bin/env python3
"""R8V13-13 Part 2 (Swapped Order — Boundary 5 on Tx E3 + Boundaries 3 & 4 on Tx E4):
2 real host reboots (`systemctl reboot`) + post-PUBLISHED secondary SIGKILL.

Strictly bound to chrenguo-stack/HomeAssistant_Anti and spare-T1 post-Tx-E3-U13A baseline:
  - Live ha-recovery.pyz: 26afb32e... (zero product code changes)
  - Terminal Tx E3: 0edccc61... (COMMITTED / U13A_COMMITTED, sha256 c7554758...)
  - Live HA: local/n3w-homeassistant:2026.10.4-5881590f (sha256:31bc185b..., launch f2e9a8c0..., inode 92)
  - Preserved 2026.10.0 target archive: e52d1277... (2,448,553,472 bytes at N3W-OTA/f6eb053e.../target.tar)

Acceptance sequence (2 real reboots):
  1. Stage A + Reboot #1 + Stage B1 (Boundary 5 — Post-Commit U13A_COMMITTED Real Reboot on Tx E3):
     - Verify Tx E3 (0edccc61..., c7554758...) is terminal U13A_COMMITTED on exact 2026.10.4-5881590f.
     - Write benign durable marker `.r8v13_13_postcommit_keep` under HA data root, sync, execute real
       `systemctl reboot` #1.
     - Confirm kernel boot_id changed; wait for SERVICES_UNIT active + 1 full 30s retry.timer cycle;
       verify Tx E3 file SHA256 unchanged byte-for-byte (c7554758...), post-commit marker intact
       (cleaned before Tx E4 baseline capture), exact 2026.10.4-5881590f healthy, 2026.10.0 NOT_FOUND,
       SELF_TEST=PASS, BOOT_GUARD_RC=0, IPC=COMMITTED.
  2. Stage B2 + Reboot #2 + Stage C (Boundary 3 — Pre-Commit U11 Real Reboot + KF-155 Boot Takeover,
     AND Boundary 4 — Post-PUBLISHED / Service-Start Secondary SIGKILL -> U13B_ROLLED_BACK on Tx E4):
     - Prepare fresh Tx E4 (2026.10.4 -> 2026.10.0) to U4; submit INSTALL + INSTALL_AUTHORITY.
     - On entering U11 (WRITES_POSSIBLE), write benign canary `.r8v13_13_precommit_canary`, stop
       retry.timer (remains enabled across reboot), SIGKILL retry.service, sync, execute real
       `systemctl reboot` #2.
     - Confirm kernel boot_id changed; do NOT manually mount USB during rollback (proves PrivateMounts=yes
       autonomous recovery when fstab absent).
     - Observe startup.service / retry.service autonomous rollback; right after ha_data_restore.step ==
       PUBLISHED, predecessor_load_identity recorded, and SERVICES_UNIT active/activating (before U13B),
       pause retry.timer, record published_inode, SIGKILL active recovery worker, verify ACTIVE/PUBLISHED,
       and re-arm retry.timer.
     - Observe natural retry.timer finish U13B_ROLLED_BACK with zero duplicate delete, zero duplicate
       data swap (final_inode == published_inode != pre_reboot_inode), canary absent,
       PROTECTED_DATA_COMPARE=PASS, exact 2026.10.4-5881590f healthy, 2026.10.0 NOT_FOUND,
       SELF_TEST=PASS, BOOT_GUARD_RC=0, IPC=ROLLED_BACK.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

APPROVAL_ENV = "N3W_T1_R8V13_13_PART2_APPROVED"
SSH_TARGET_ENV = "N3W_T1_SSH_TARGET"
ALLOWED_REPO_SLUG = "chrenguo-stack/HomeAssistant_Anti"

TARGET_MANIFEST_REL = "infra/n3w-t1/upgrades/homeassistant-2026.10.0-r8-predecessor-preparation.json"
EXPECTED_TARGET_MANIFEST_BLOB = "e5adcd18867330f82381c96ee5fe1084bf2b64ba"
RELEASE_IDENTITY_E4 = "homeassistant-r8-v13-2026.10.0-r8v13-13-e4"
TARGET_VERSION_E4 = "2026.10.0"

EXPECTED_HOST_ED25519_FINGERPRINT = (
    "SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE"
)
EXPECTED_LIVE_PYZ_SHA256 = (
    "26afb32ebc02d929818f2263d7b624f294c892692913f2de8cf732980911d3dd"
)
EXPECTED_TX_B2_ID = (
    "f16cc8ee83c01671b95a7e8b8a6d15de2b24a804a103ed0a9d2d04f476c6805d"
)
EXPECTED_TX_D2_ID = (
    "ce8133db68c57058166e84983dca53b21cd7842f5b5f8fc380bacfd5349106e2"
)
EXPECTED_TX_E1_ID = (
    "dd1e8b3683da96ed6b8394f96160a09e9738c48152e81a43bcc8fe2c03242ac7"
)
EXPECTED_TX_E2_ID = (
    "4f7f9b7e91a35fd93a68add0dc09463b5854bae1333e866d003a74ea61f4dafa"
)
EXPECTED_TX_E3_ID = (
    "0edccc61cec913b78c9e45d2009ef34eee4db9597b2f9451a8e500b062ecfffd"
)
EXPECTED_TX_E3_FILE_SHA256 = (
    "c7554758f11088e39c0d019faaf36eb5c263e0226d324d6b35836daacfb31fa1"
)
EXPECTED_TX_E3_AUTH_SHA256 = (
    "4769e9dc8c063ea2cd072d3f7b7044f47d39606fba87f9b8e606ace8d4b5fe8b"
)
EXPECTED_SOURCE_10_0_TX_DIR = (
    "f6eb053e9eb21b034e98f7651e179194b0b3eed61ce561df978c4743c796467a"
)

EXPECTED_10_4_REF = "local/n3w-homeassistant:2026.10.4-5881590f"
EXPECTED_10_4_ID = (
    "sha256:31bc185bfa185ed3dddce2f5bab867eb7d4ae96302bfd8b7f839fb0a9d5b7365"
)
EXPECTED_10_0_REF = "local/n3w-homeassistant:2026.10.0-0c73235a"
EXPECTED_10_0_ARCHIVE_SHA256 = (
    "e52d12779f7562d3f37a265d622fbaf31e758deba5998e40cafb5a33a118b663"
)
EXPECTED_10_0_ARCHIVE_SIZE = 2448553472
EXPECTED_MANAGER_REF = "local/greenhouse-manager:fresh-1cae18039eee"
EXPECTED_BROKER_REF = "local/n3w-mosquitto:2.1.2-3184566d"
EXPECTED_LAUNCH_SHA256_PRE_E4 = (
    "f2e9a8c07afe2887ebfd31ef176a74040251ed592ea866ef083708b63e4e20a1"
)
EXPECTED_USB_UUID = "b72ac2fc-79a0-4fb8-888e-f35b0114f959"
DEFAULT_USB_MOUNT = Path("/mnt/n3w-ha-r8-predecessor")

LIVE_PYZ = Path("/opt/n3w-t1-core-updater/ha-recovery.pyz")
UPDATER_STATE_ROOT = Path("/var/lib/n3w-t1-core-updater")
TX_FILE = UPDATER_STATE_ROOT / "homeassistant-usb-upgrade.json"
HOST_ED25519_PUB = Path("/etc/ssh/ssh_host_ed25519_key.pub")
REMOTE_STAGE_DIR = Path("/tmp/n3w-r8v13-13-part2-swapped-20261127")
PRECOMMIT_CANARY = ".r8v13_13_precommit_canary"
POSTCOMMIT_KEEP = ".r8v13_13_postcommit_keep"
POSTCOMMIT_KEEP_BYTES = b"r8v13-13-post-commit-data-must-persist\n"

SERVICES_UNIT = "n3wfc4-services-activation.service"
STARTUP_SERVICE = "n3w-t1-ha-recovery-startup.service"
RETRY_SERVICE = "n3w-t1-ha-recovery-retry.service"
RETRY_TIMER = "n3w-t1-ha-recovery-retry.timer"
IPC_SOCKET_UNIT = "n3w-t1-ha-ota-ipc.socket"
AUTHORITY_TTL_SECONDS = 14400  # 4 hours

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
require_usb = sys.argv[11] == "1"

sys.path.insert(0, live_pyz)
from n3w_t1_core_updater_ha_recovery_startup import (
    LocalHaPredecessorRuntime,
    _protected_data_evidence,
)
from n3w_t1_portable_image_identity import observe_docker_image

runtime = LocalHaPredecessorRuntime()
published = json.loads(published_json) if published_json else None
binding, origins = runtime._restart_binding(published=published)
raw_binding, _ = runtime._restart_binding()

if expected_launch_sha and binding["launch_sha256"] != expected_launch_sha:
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
if baseline_sample_json:
    baseline_sample = json.loads(baseline_sample_json)
    compare_verdict = data_ev.compare(baseline_sample)
    if compare_verdict != "PASS":
        raise SystemExit(f"protected_data_compare_failed:{compare_verdict}")
    captured_sample = data_ev.capture()
else:
    compare_verdict = "CAPTURED"
    captured_sample = data_ev.capture()

usb_mount = ""
usb_avail = -1
try:
    mount = runtime._original_mountpoint(expected_usb_uuid)
    usb_mount = str(mount)
    usb_vfs = os.statvfs(mount)
    usb_avail = usb_vfs.f_bavail * usb_vfs.f_frsize
except Exception:
    if require_usb:
        raise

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
            "protected_data_sample": captured_sample,
            "usb_mount": usb_mount,
            "usb_available_bytes": usb_avail,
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
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def run_cmd(
    argv: tuple[str, ...], *, check: bool = True, timeout: int = 120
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


def _verify_local_repo_boundary(repo: Path) -> None:
    remote = (
        run_cmd(("git", "-C", str(repo), "remote", "get-url", "origin"), timeout=30)
        .stdout.decode("utf-8", "replace")
        .strip()
    )
    if ALLOWED_REPO_SLUG not in remote:
        raise GateError(f"repo_origin_not_allowed:{remote}")
    blob = (
        run_cmd(
            ("git", "-C", str(repo), "hash-object", str(repo / TARGET_MANIFEST_REL)),
            timeout=30,
        )
        .stdout.decode("utf-8", "replace")
        .strip()
    )
    if blob != EXPECTED_TARGET_MANIFEST_BLOB:
        raise GateError(f"target_manifest_blob_drift:{blob}")


def build_approved_manifest_bytes(repo: Path, release_identity: str = RELEASE_IDENTITY_E4) -> tuple[bytes, str]:
    _verify_local_repo_boundary(repo)
    target_path = repo / TARGET_MANIFEST_REL
    if not target_path.is_file() or target_path.is_symlink():
        raise GateError("target_manifest_missing")
    target = json.loads(target_path.read_text(encoding="utf-8"))
    if (
        target.get("component") != "homeassistant"
        or target.get("target_image_ref") != EXPECTED_10_0_REF
        or target.get("expected_predecessor_image_ref") != EXPECTED_10_4_REF
        or target.get("target_archive_sha256") != EXPECTED_10_0_ARCHIVE_SHA256
        or target.get("target_platform") != "linux/arm64"
    ):
        raise GateError("target_manifest_content_drift")
    envelope = {
        "schema": "gh.n3w-t1-ota-approved-manifest/1",
        "approval_status": "APPROVED",
        "signature_status": "VERIFIED",
        "validity_status": "VALID",
        "verification_status": "PASS",
        "release_identity": release_identity,
        "version": TARGET_VERSION_E4,
        "target_archive_size_bytes": EXPECTED_10_0_ARCHIVE_SIZE,
        "target": target,
    }
    encoded = (json.dumps(envelope, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    return encoded, sha256_bytes(encoded)


def _build_install_authorization_id(label: str) -> str:
    safe = "".join(ch if ch.isalnum() or ch in "_-" else "_" for ch in label.upper())
    return f"N3W_T1_CORE_UPDATER_R8V13_13_{safe}_{secrets.token_hex(8)}"


def extract_prefixed_json(output: str, prefix: str) -> dict[str, Any]:
    for line in reversed(output.splitlines()):
        if line.startswith(prefix):
            return json.loads(line[len(prefix) :])
    raise GateError(f"missing_handoff_marker:{prefix}")


def _systemd_state(unit: str) -> str:
    return (
        run_cmd(("systemctl", "is-active", unit), check=False, timeout=30)
        .stdout.decode("utf-8", "replace")
        .strip()
    )


def _wait_units_idle(units: tuple[str, ...], timeout_seconds: int = 300) -> None:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if all(_systemd_state(u) in {"inactive", "failed"} for u in units):
            return
        time.sleep(1.0)
    states = {u: _systemd_state(u) for u in units}
    raise GateError(f"units_not_idle_timeout:{states}")


@contextmanager
def _pause_retry_timer_for_sigkill() -> Iterator[None]:
    """Pause retry.timer only across the SIGKILL + post-kill snapshot window so a 30s tick cannot race."""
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


def _boot_id() -> str:
    return Path("/proc/sys/kernel/random/boot_id").read_text(encoding="utf-8").strip()


def _probe_runtime(
    paths: RemotePaths,
    *,
    expected_ha_ref: str,
    expected_ha_id: str,
    absent_ha_ref: str,
    expected_launch_sha: str,
    baseline_sample: dict[str, Any] | None = None,
    published_journal: dict[str, Any] | None = None,
    require_usb_mounted: bool = True,
) -> dict[str, Any]:
    sample_arg = json.dumps(baseline_sample, sort_keys=True) if baseline_sample is not None else ""
    pub_arg = json.dumps(published_journal, sort_keys=True) if published_journal is not None else ""
    res = run_cmd(
        (
            "/usr/bin/python3",
            "-I",
            "-c",
            REMOTE_RUNTIME_PROBE_SCRIPT,
            str(paths.live_pyz),
            expected_ha_ref,
            expected_ha_id,
            absent_ha_ref,
            EXPECTED_MANAGER_REF,
            EXPECTED_BROKER_REF,
            expected_launch_sha,
            EXPECTED_USB_UUID,
            sample_arg,
            pub_arg,
            "1" if require_usb_mounted else "0",
        ),
        timeout=240,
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


def _write_durable_marker(path: Path, payload: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    with os.fdopen(fd, "wb") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    dir_fd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)


def _unlink_durable(path: Path) -> None:
    path.unlink()
    dir_fd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)


def _schedule_real_reboot(label: str) -> None:
    run_cmd(("sync",), timeout=60)
    print(f"REAL_REBOOT_TRIGGERED={label}", flush=True)
    subprocess.Popen(
        ("nohup", "sh", "-c", "sleep 2 && systemctl reboot"),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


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
    run_cmd(
        ("mount", "-t", "ext4", f"UUID={EXPECTED_USB_UUID}", str(mountpoint)),
        timeout=30,
    )
    return True


def _materialize_candidate(
    paths: RemotePaths,
    staged_manifest: Path,
    manifest_sha256: str,
    expected_release: str,
    source_tar: Path,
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
        or doc.get("release_identity") != expected_release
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
    poll_interval: float = 10.0,
) -> dict[str, Any]:
    if _systemd_state(RETRY_SERVICE) in {"inactive", "failed"}:
        run_cmd(("systemctl", "start", "--no-block", RETRY_SERVICE), timeout=60)
    started = time.monotonic()
    deadline = started + timeout_seconds
    last_summary = ""
    last_emit = started
    while time.monotonic() < deadline:
        doc = _read_tx(paths)
        if doc.get("transaction_id_sha256") != tx_id:
            raise GateError(f"tx_id_drift:{doc.get('transaction_id_sha256')}")
        svc_state = _systemd_state(RETRY_SERVICE)
        summary = f"svc:{svc_state}|status:{doc.get('status')}|phase:{doc.get('phase')}|fail:{doc.get('failure_code')}|rec:{doc.get('recovery_required')}"
        now = time.monotonic()
        if summary != last_summary:
            print(f"OBSERVE={summary}", flush=True)
            last_summary = summary
            last_emit = now
        elif now - last_emit >= 60.0:
            print(f"HEARTBEAT=elapsed={int(now - started)}s|{summary}", flush=True)
            last_emit = now
        if svc_state in {"inactive", "failed"} and predicate(doc):
            return doc
        time.sleep(poll_interval)
    raise GateError(f"wait_tx_timeout:{last_summary}")


def _stage_e3_postcommit_prepare_and_reboot(cfg: dict[str, Any], paths: RemotePaths) -> int:
    if os.geteuid() != 0:
        raise GateError("root_required")
    fingerprint = _verify_host_fingerprint(paths)
    if sha256_file(paths.live_pyz) != EXPECTED_LIVE_PYZ_SHA256:
        raise GateError("live_pyz_digest_drift")
    if _systemd_state(RETRY_TIMER) != "active" or _systemd_state(IPC_SOCKET_UNIT) != "active":
        raise GateError("updater_control_plane_not_active")

    print("PHASE=STAGE_A_TX_E3_POSTCOMMIT_REBOOT_PREPARE", flush=True)
    _wait_units_idle((STARTUP_SERVICE, RETRY_SERVICE), timeout_seconds=120)
    e3_sha, e3_tx = _validate_tx_doc(paths)
    if (
        e3_sha != EXPECTED_TX_E3_FILE_SHA256
        or e3_tx.get("transaction_id_sha256") != EXPECTED_TX_E3_ID
        or e3_tx.get("status") != "COMMITTED"
        or e3_tx.get("phase") != "U13A_COMMITTED"
        or e3_tx.get("recovery_required") is not False
        or e3_tx.get("failure_code") is not None
        or e3_tx.get("authorization_claimed") is not True
        or e3_tx.get("authorization_consumed") is not True
        or e3_tx.get("authorization_id_sha256") != EXPECTED_TX_E3_AUTH_SHA256
    ):
        raise GateError(f"tx_e3_not_expected_u13a_committed:{e3_sha}:{e3_tx.get('status')}:{e3_tx.get('phase')}")

    e3_ipc = _ipc_status(paths)
    if e3_ipc.get("phase") != "COMMITTED" or e3_ipc.get("error_code") is not None:
        raise GateError(f"tx_e3_pre_reboot_ipc_drift:{e3_ipc}")
    guard = run_cmd(
        ("/usr/bin/python3", "-I", str(paths.live_pyz), "--check-application-start"),
        check=False,
        timeout=60,
    )
    if guard.returncode != 0:
        raise GateError(f"tx_e3_pre_reboot_boot_guard_failed:{guard.returncode}")

    probe = _probe_runtime(
        paths,
        expected_ha_ref=EXPECTED_10_4_REF,
        expected_ha_id=EXPECTED_10_4_ID,
        absent_ha_ref=EXPECTED_10_0_REF,
        expected_launch_sha=EXPECTED_LAUNCH_SHA256_PRE_E4,
        require_usb_mounted=True,
    )
    if probe["usb_available_bytes"] < 6 * 1024**3:
        raise GateError(f"usb_free_too_low_for_e4:{probe['usb_available_bytes']}")

    ha_data_root = Path(probe["ha_data_root"])
    keep_marker = ha_data_root / POSTCOMMIT_KEEP
    _write_durable_marker(keep_marker, POSTCOMMIT_KEEP_BYTES)
    pre_boot_1_id = _boot_id()

    handoff = {
        "baseline_sample_e3": probe["protected_data_sample"],
        "e3_pre_reboot_file_sha256": e3_sha,
        "e3_pre_reboot_inode": probe["ha_data_inode"],
        "e3_pre_reboot_launch_sha256": probe["raw_launch_sha256"],
        "ha_data_root": str(ha_data_root),
        "pre_reboot_1_boot_id": pre_boot_1_id,
        "tx_e3_id": EXPECTED_TX_E3_ID,
        "usb_mount": probe["usb_mount"],
    }
    print(f"HOST_ED25519_FINGERPRINT={fingerprint}")
    print(f"LIVE_RECOVERY_PYZ_SHA256={EXPECTED_LIVE_PYZ_SHA256}")
    print(f"TX_E3_ID={EXPECTED_TX_E3_ID}")
    print(f"TX_E3_PRE_REBOOT_FILE_SHA256={e3_sha}")
    print(f"TX_E3_PRE_REBOOT_LAUNCH_SHA256={probe['raw_launch_sha256']}")
    print(f"TX_E3_PRE_REBOOT_SELF_TEST_SHA256={probe['self_test_sha256']}")
    print(f"PRE_REBOOT_1_BOOT_ID={pre_boot_1_id}")
    print(f"PRE_REBOOT_1_USB_AVAILABLE_BYTES={probe['usb_available_bytes']}")
    print("E3_POSTCOMMIT_HANDOFF_JSON=" + json.dumps(handoff, sort_keys=True), flush=True)
    _schedule_real_reboot("e3-postcommit")
    return 0


def _stage_e3_verify_and_e4_to_u11_reboot(cfg: dict[str, Any], paths: RemotePaths) -> int:
    if os.geteuid() != 0:
        raise GateError("root_required")
    _verify_host_fingerprint(paths)
    if sha256_file(paths.live_pyz) != EXPECTED_LIVE_PYZ_SHA256:
        raise GateError("live_pyz_digest_drift")
    if _systemd_state(RETRY_TIMER) != "active" or _systemd_state(IPC_SOCKET_UNIT) != "active":
        raise GateError("updater_control_plane_not_active")

    manifest_e4 = paths.stage_dir / "approved-manifest-e4.json"
    if not manifest_e4.is_file() or sha256_file(manifest_e4) != cfg["manifest_e4_sha256"]:
        raise GateError("staged_manifest_e4_drift")

    post_boot_1_id = _boot_id()
    if post_boot_1_id == cfg["pre_reboot_1_boot_id"]:
        raise GateError("reboot_1_boot_id_did_not_change")

    print("PHASE=STAGE_B1_TX_E3_POSTCOMMIT_REBOOT_VERIFY")
    print(f"POST_REBOOT_1_BOOT_ID={post_boot_1_id}", flush=True)

    # Wait for services active on boot + 1 full 30s retry.timer cycle
    deadline = time.monotonic() + 240
    while time.monotonic() < deadline:
        if (
            _systemd_state(SERVICES_UNIT) == "active"
            and _systemd_state(STARTUP_SERVICE) in {"inactive", "failed"}
            and _systemd_state(RETRY_SERVICE) in {"inactive", "failed"}
        ):
            break
        time.sleep(3.0)
    else:
        raise GateError("e3_post_reboot_services_not_active_timeout")

    time.sleep(35.0)
    _wait_units_idle((STARTUP_SERVICE, RETRY_SERVICE), timeout_seconds=120)

    e3_post_sha, e3_post_tx = _validate_tx_doc(paths)
    if e3_post_sha != cfg["e3_pre_reboot_file_sha256"]:
        raise GateError(f"tx_e3_file_mutated_after_commit_reboot:{e3_post_sha}")
    if (
        e3_post_tx.get("transaction_id_sha256") != cfg["tx_e3_id"]
        or e3_post_tx.get("status") != "COMMITTED"
        or e3_post_tx.get("phase") != "U13A_COMMITTED"
        or e3_post_tx.get("recovery_required") is not False
        or e3_post_tx.get("failure_code") is not None
    ):
        raise GateError("tx_e3_post_reboot_state_drift")

    ha_data_root = Path(cfg["ha_data_root"])
    keep_marker = ha_data_root / POSTCOMMIT_KEEP
    if not keep_marker.is_file() or keep_marker.read_bytes() != POSTCOMMIT_KEEP_BYTES:
        raise GateError("tx_e3_postcommit_data_marker_lost_or_overwritten")
    _unlink_durable(keep_marker)

    usb_mount = Path(cfg["usb_mount"] or str(DEFAULT_USB_MOUNT))
    remounted = _ensure_host_usb_mounted(usb_mount)
    print(f"HOST_USB_REMOUNTED_AFTER_REBOOT_1={str(remounted).lower()}", flush=True)

    e3_post_probe = _probe_runtime(
        paths,
        expected_ha_ref=EXPECTED_10_4_REF,
        expected_ha_id=EXPECTED_10_4_ID,
        absent_ha_ref=EXPECTED_10_0_REF,
        expected_launch_sha=cfg["e3_pre_reboot_launch_sha256"],
        baseline_sample=cfg["baseline_sample_e3"],
        require_usb_mounted=True,
    )
    if e3_post_probe["ha_data_inode"] != cfg["e3_pre_reboot_inode"]:
        raise GateError("tx_e3_inode_changed_after_commit_reboot")
    e3_post_ipc = _ipc_status(paths)
    if e3_post_ipc.get("phase") != "COMMITTED" or e3_post_ipc.get("error_code") is not None:
        raise GateError(f"tx_e3_post_reboot_ipc_drift:{e3_post_ipc}")
    guard1 = run_cmd(
        ("/usr/bin/python3", "-I", str(paths.live_pyz), "--check-application-start"),
        check=False,
        timeout=60,
    )
    if guard1.returncode != 0:
        raise GateError(f"tx_e3_post_reboot_boot_guard_failed:{guard1.returncode}")

    print(f"TX_E3_POST_REBOOT_FILE_SHA256={e3_post_sha}")
    print("TX_E3_FILE_SHA256_UNCHANGED=true")
    print("TX_E3_POSTCOMMIT_DATA_PRESERVED=true")
    print(f"TX_E3_POST_REBOOT_SELF_TEST_SHA256={e3_post_probe['self_test_sha256']}")
    print(f"TX_E3_POST_REBOOT_IPC={json.dumps(e3_post_ipc, sort_keys=True)}")
    print("TX_E3_POSTCOMMIT_REBOOT_PASS=true", flush=True)

    # ---- Stage B2: Tx E4 (2026.10.4 -> 2026.10.0) to U11 + Canary + SIGKILL + Reboot #2 ----
    print("PHASE=STAGE_B2_TX_E4_TO_U11_AND_REBOOT_2", flush=True)
    canary_path = ha_data_root / PRECOMMIT_CANARY
    if canary_path.exists():
        raise GateError("precommit_canary_already_present")

    source_tar = Path(e3_post_probe["usb_mount"]) / "N3W-OTA" / EXPECTED_SOURCE_10_0_TX_DIR / "target.tar"
    if (
        not source_tar.is_file()
        or source_tar.is_symlink()
        or source_tar.lstat().st_size != EXPECTED_10_0_ARCHIVE_SIZE
        or sha256_file(source_tar) != EXPECTED_10_0_ARCHIVE_SHA256
    ):
        raise GateError("preserved_10_0_target_tar_missing_or_drift")
    if e3_post_probe["usb_available_bytes"] < 6 * 1024**3:
        raise GateError(f"usb_free_too_low_for_e4:{e3_post_probe['usb_available_bytes']}")

    forbidden_ids = {
        EXPECTED_TX_B2_ID,
        EXPECTED_TX_D2_ID,
        EXPECTED_TX_E1_ID,
        EXPECTED_TX_E2_ID,
        EXPECTED_TX_E3_ID,
    }
    _wait_units_idle((STARTUP_SERVICE, RETRY_SERVICE), timeout_seconds=120)
    target_source = _materialize_candidate(
        paths, manifest_e4, cfg["manifest_e4_sha256"], RELEASE_IDENTITY_E4, source_tar
    )
    run_cmd(
        (
            "/usr/bin/python3",
            "-I",
            str(paths.live_pyz),
            "--maintenance-submit-approved-release",
            "PREPARE",
            "--release-identity",
            RELEASE_IDENTITY_E4,
        ),
        timeout=120,
    )
    tx_e4_id = _read_tx(paths)["transaction_id_sha256"]
    if tx_e4_id in forbidden_ids:
        raise GateError(f"reused_historical_tx_id:{tx_e4_id}")
    print(f"TX_E4_ID={tx_e4_id}", flush=True)
    _issue_prepare_authority(paths, tx_e4_id, target_source, "e4")
    _trigger_product_retry_and_wait_tx(
        paths,
        tx_e4_id,
        lambda d: d.get("status") == "ACTIVE"
        and d.get("phase") == "U4_READY_TO_INSTALL"
        and d.get("failure_code") is None,
        timeout_seconds=1800,
        poll_interval=10.0,
    )
    print("TX_E4_U4_READY_PASS=true", flush=True)

    _wait_units_idle((STARTUP_SERVICE, RETRY_SERVICE), timeout_seconds=120)
    run_cmd(
        (
            "/usr/bin/python3",
            "-I",
            str(paths.live_pyz),
            "--maintenance-submit-approved-release",
            "INSTALL",
            "--release-identity",
            RELEASE_IDENTITY_E4,
        ),
        timeout=120,
    )
    auth_sha_e4 = _issue_install_authority(paths, tx_e4_id, "tx-e4")
    print(f"TX_E4_INSTALL_AUTHORITY_ID_SHA256={auth_sha_e4}", flush=True)
    if _systemd_state(RETRY_SERVICE) in {"inactive", "failed"}:
        run_cmd(("systemctl", "start", "--no-block", RETRY_SERVICE), timeout=60)

    started_e4 = time.monotonic()
    deadline = started_e4 + 1800
    last_summary = ""
    last_emit = started_e4
    while time.monotonic() < deadline:
        doc = _read_tx(paths)
        if doc.get("transaction_id_sha256") != tx_e4_id:
            raise GateError("tx_e4_id_drift")
        phase = doc.get("phase")
        status = doc.get("status")
        tact = doc.get("target_activation")
        summary = f"status:{status}|phase:{phase}|tact:{tact}|rec:{doc.get('recovery_required')}"
        now = time.monotonic()
        if summary != last_summary:
            print(f"OBSERVE_E4_PRE_REBOOT={summary}", flush=True)
            last_summary = summary
            last_emit = now
        elif now - last_emit >= 60.0:
            print(f"HEARTBEAT_E4_PRE_REBOOT=elapsed={int(now - started_e4)}s|{summary}", flush=True)
            last_emit = now
        if phase == "U11_TARGET_INSTALLED_STARTED" and tact == "WRITES_POSSIBLE":
            _write_durable_marker(canary_path, b"r8v13-13-precommit-u11-canary\n")
            run_cmd(("systemctl", "stop", RETRY_TIMER), timeout=30)
            try:
                run_cmd(("systemctl", "kill", "--signal=SIGKILL", RETRY_SERVICE), check=False, timeout=30)
                _wait_units_idle((RETRY_SERVICE,), timeout_seconds=30)
                snap = _read_tx(paths)
                if snap.get("status") != "ACTIVE" or snap.get("phase") != "U11_TARGET_INSTALLED_STARTED":
                    raise GateError(f"tx_e4_not_active_u11_before_reboot:{snap.get('status')}:{snap.get('phase')}")
                handoff2 = {
                    "auth_sha_e4": auth_sha_e4,
                    "baseline_sample_e4": e3_post_probe["protected_data_sample"],
                    "ha_data_root": str(ha_data_root),
                    "pre_reboot_2_boot_id": post_boot_1_id,
                    "pre_reboot_data_inode": e3_post_probe["ha_data_inode"],
                    "pre_reboot_launch_sha256": e3_post_probe["raw_launch_sha256"],
                    "tx_e3_id": cfg["tx_e3_id"],
                    "tx_e3_post_reboot_file_sha256": e3_post_sha,
                    "tx_e4_id": tx_e4_id,
                    "usb_mount": e3_post_probe["usb_mount"],
                }
                print("E4_U11_REBOOT_HANDOFF_JSON=" + json.dumps(handoff2, sort_keys=True), flush=True)
                _schedule_real_reboot("e4-u11")
            except BaseException:
                run_cmd(("systemctl", "start", RETRY_TIMER), check=False, timeout=30)
                raise
            return 0
        if status in {"COMMITTED", "ROLLED_BACK"}:
            raise GateError(f"tx_e4_ended_before_u11:{status}:{phase}")
        poll = 0.5 if phase == "U10_INTERNAL_PREDECESSOR_CAPACITY_RELEASED" else 2.0
        time.sleep(poll)
    raise GateError(f"tx_e4_u11_timeout:{last_summary}")


def _stage_e4_post_reboot_and_published_sigkill(cfg: dict[str, Any], paths: RemotePaths) -> int:
    if os.geteuid() != 0:
        raise GateError("root_required")
    _verify_host_fingerprint(paths)
    if sha256_file(paths.live_pyz) != EXPECTED_LIVE_PYZ_SHA256:
        raise GateError("live_pyz_digest_drift")

    post_boot_2_id = _boot_id()
    if post_boot_2_id == cfg["pre_reboot_2_boot_id"]:
        raise GateError("reboot_2_boot_id_did_not_change")

    host_usb_mounted = (
        run_cmd(
            ("findmnt", "--list", "--noheadings", "--source", f"UUID={EXPECTED_USB_UUID}"),
            check=False,
            timeout=30,
        ).returncode
        == 0
    )
    print("PHASE=STAGE_C_TX_E4_POST_REBOOT_AND_PUBLISHED_SIGKILL")
    print(f"POST_REBOOT_2_BOOT_ID={post_boot_2_id}")
    print(f"POST_REBOOT_2_HOST_USB_MOUNTED={str(host_usb_mounted).lower()}", flush=True)

    tx_e4_id = cfg["tx_e4_id"]
    ha_data_root = Path(cfg["ha_data_root"])
    canary_path = ha_data_root / PRECOMMIT_CANARY

    killed_published = False
    published_inode: int | None = None
    started_rec = time.monotonic()
    deadline = started_rec + 2400
    last_summary = ""
    last_emit = started_rec
    try:
        while time.monotonic() < deadline:
            doc = _read_tx(paths)
            if doc.get("transaction_id_sha256") != tx_e4_id:
                raise GateError("tx_e4_id_drift_post_reboot")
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

            # Boundary 4: secondary SIGKILL right after PUBLISHED + predecessor load + service start
            if (
                not killed_published
                and status == "ACTIVE"
                and dstep == "PUBLISHED"
                and preload
                and svc_state in {"active", "activating"}
            ):
                with _pause_retry_timer_for_sigkill():
                    published_inode = os.stat(ha_data_root).st_ino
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
    final_e4_inode = os.stat(ha_data_root).st_ino
    if (
        e4_term.get("status") != "ROLLED_BACK"
        or e4_term.get("phase") != "U13B_ROLLED_BACK"
        or e4_term.get("recovery_required") is not False
        or e4_term.get("authorization_claimed") is not True
        or e4_term.get("authorization_consumed") is not True
        or e4_term.get("authorization_id_sha256") != cfg["auth_sha_e4"]
        or e4_term.get("target_release_step") != "RELEASED"
        or e4_restore.get("step") != "PUBLISHED"
        or "predecessor_load_identity" not in e4_restore
    ):
        raise GateError("tx_e4_u13b_invariants_drift")
    if canary_path.exists():
        raise GateError("tx_e4_precommit_canary_not_reverted")
    if final_e4_inode != published_inode:
        raise GateError(f"tx_e4_duplicate_data_swap_detected:pub={published_inode}:final={final_e4_inode}")
    if final_e4_inode == cfg["pre_reboot_data_inode"]:
        raise GateError("tx_e4_expected_single_inode_exchange_not_observed")

    remounted = _ensure_host_usb_mounted(Path(cfg["usb_mount"] or str(DEFAULT_USB_MOUNT)))
    print(f"HOST_USB_REMOUNTED_AFTER_REBOOT_2={str(remounted).lower()}", flush=True)

    final_probe = _probe_runtime(
        paths,
        expected_ha_ref=EXPECTED_10_4_REF,
        expected_ha_id=EXPECTED_10_4_ID,
        absent_ha_ref=EXPECTED_10_0_REF,
        expected_launch_sha=cfg["pre_reboot_launch_sha256"],
        baseline_sample=cfg["baseline_sample_e4"],
        published_journal=e4_restore,
        require_usb_mounted=True,
    )
    e4_ipc = _ipc_status(paths)
    if e4_ipc.get("phase") != "ROLLED_BACK":
        raise GateError(f"tx_e4_ipc_drift:{e4_ipc}")
    guard = run_cmd(
        ("/usr/bin/python3", "-I", str(paths.live_pyz), "--check-application-start"),
        check=False,
        timeout=60,
    )
    if guard.returncode != 0:
        raise GateError(f"tx_e4_boot_guard_failed:{guard.returncode}")

    shutil.rmtree(paths.stage_dir, ignore_errors=True)

    print(f"TX_E3_ID={cfg['tx_e3_id']}")
    print(f"TX_E3_POST_REBOOT_FILE_SHA256={cfg['tx_e3_post_reboot_file_sha256']}")
    print(f"TX_E4_ID={tx_e4_id}")
    print(f"TX_E4_TERMINAL_FILE_SHA256={e4_sha}")
    print(f"TX_E4_PREDECESSOR_LOAD_SHA256={e4_restore['predecessor_load_identity']['archive_sha256']}")
    print(f"TX_E4_INODE_CHAIN=pre:{cfg['pre_reboot_data_inode']}|pub:{published_inode}|final:{final_e4_inode}")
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
    print("RESULT=R8V13_13_PART2_TX_E3_E4_REBOOT_PASS")
    return 0


def _resolve_ssh_host_port(ssh_target: str) -> tuple[str, int]:
    res = subprocess.run(
        ("ssh", "-G", ssh_target),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
        timeout=15,
    )
    host = ssh_target.split("@")[-1]
    port = 22
    if res.returncode == 0:
        for line in res.stdout.decode("utf-8", "replace").splitlines():
            parts = line.strip().split(None, 1)
            if len(parts) == 2:
                if parts[0] == "hostname":
                    host = parts[1].strip()
                elif parts[0] == "port" and parts[1].strip().isdigit():
                    port = int(parts[1].strip())
    return host, port


def _wait_tcp_reachable(host: str, port: int, timeout_seconds: int = 300) -> None:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=5):
                return
        except OSError:
            time.sleep(3.0)
    raise GateError(f"reboot_tcp_reconnect_timeout:{host}:{port}")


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


COMPLETED_STAGE_A_HANDOFF: dict[str, Any] = {
    "baseline_sample_e3": {
        "history": {
            "at": 1795833782.7579794,
            "entity": "sun.sun",
            "sha256": "3839976793dcbc87121985741bdfb178086b4fddfc9c82020ce247a9d6126c45",
        },
        "pairing": {
            "node": "node_3c10dbcc1b71929fb50bd4d7acd3bb2d",
            "sha256": "740e3d4401b80f8e9b4ab548c37b9c185c613cdc7557245d241b38611e9b9f6e",
        },
    },
    "e3_pre_reboot_file_sha256": EXPECTED_TX_E3_FILE_SHA256,
    "e3_pre_reboot_inode": 92,
    "e3_pre_reboot_launch_sha256": EXPECTED_LAUNCH_SHA256_PRE_E4,
    "ha_data_root": "/var/lib/n3wfc4-homeassistant",
    "pre_reboot_1_boot_id": "11e64568-9969-454a-b755-eaedec3848f9",
    "tx_e3_id": EXPECTED_TX_E3_ID,
    "usb_mount": "/mnt/n3w-ha-r8-predecessor",
}


def _open_control_master(
    ctl_path: str, ssh_target: str, *, prompt_notice: str = ""
) -> tuple[str, ...]:
    if prompt_notice:
        print(f"\a{prompt_notice}", flush=True)
    master = subprocess.run(
        ("ssh", *SSH_OPTIONS, "-MNf", "-S", ctl_path, ssh_target),
        check=False,
        timeout=None,
    )
    if master.returncode != 0:
        raise GateError(f"ssh_control_master_failed:{master.returncode}")
    return _ssh_opts_with_control(ctl_path)


def _close_control_master(ctl_path: str, ssh_target: str) -> None:
    subprocess.run(
        ("ssh", "-S", ctl_path, "-O", "exit", ssh_target),
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=30,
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


def _run_remote_stage(
    ssh_target: str,
    ssh_opts: tuple[str, ...],
    script_bytes: bytes,
    stage: str,
    cfg: dict[str, Any],
    *,
    timeout: int = 3600,
) -> str:
    payload_b64 = base64.urlsafe_b64encode(
        json.dumps(cfg, sort_keys=True).encode("utf-8")
    ).decode("ascii")
    remote_cmd = f"/usr/bin/python3 - --remote-stage {stage} --config-b64 {payload_b64}"
    proc = subprocess.Popen(
        ("ssh", *ssh_opts, ssh_target, remote_cmd),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=sys.stderr,
    )
    assert proc.stdin is not None and proc.stdout is not None
    proc.stdin.write(script_bytes)
    proc.stdin.close()
    captured: list[str] = []
    deadline = time.monotonic() + timeout
    for raw_line in proc.stdout:
        line = raw_line.decode("utf-8", "replace")
        sys.stdout.write(line)
        sys.stdout.flush()
        captured.append(line)
        if time.monotonic() > deadline:
            proc.kill()
            raise GateError(f"remote_stage_timeout:{stage}")
    rc = proc.wait(timeout=60)
    if rc != 0:
        raise GateError(f"remote_stage_failed:{stage}:rc={rc}")
    return "".join(captured)


def _wait_reboot_and_reopen_master(
    ctl_path: str, ssh_target: str, host: str, port: int, old_boot_id: str, label: str
) -> tuple[str, ...]:
    print(f"LOCAL_WAIT_REBOOT_{label}=waiting_for_host_reboot", flush=True)
    _close_control_master(ctl_path, ssh_target)
    time.sleep(20.0)
    deadline = time.monotonic() + 3600
    while time.monotonic() < deadline:
        _wait_tcp_reachable(host, port, timeout_seconds=max(30, int(deadline - time.monotonic())))
        time.sleep(5.0)
        try:
            ssh_opts = _open_control_master(
                ctl_path,
                ssh_target,
                prompt_notice=f">>> T1 已重启上线 ({label})，请输入 SSH 密码继续 <<<",
            )
        except GateError:
            time.sleep(3.0)
            continue
        res = subprocess.run(
            ("ssh", *ssh_opts, ssh_target, "cat /proc/sys/kernel/random/boot_id"),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            timeout=30,
        )
        new_boot_id = res.stdout.decode("utf-8", "replace").strip()
        if res.returncode == 0 and new_boot_id and new_boot_id != old_boot_id:
            print(f"LOCAL_REBOOT_{label}_CONFIRMED=true|new_boot_id={new_boot_id}", flush=True)
            return ssh_opts
        _close_control_master(ctl_path, ssh_target)
        time.sleep(10.0)
    raise GateError(f"reboot_confirm_timeout:{label}")


def run_local_driver(repo: Path, *, resume_after_reboot1: bool = False) -> int:
    if os.environ.get(APPROVAL_ENV) != "YES":
        raise GateError(f"explicit_approval_required:{APPROVAL_ENV}=YES")
    ssh_target = os.environ.get(SSH_TARGET_ENV, "").strip()
    if not ssh_target:
        raise GateError(f"ssh_target_required:{SSH_TARGET_ENV}")

    m4_bytes, m4_sha = build_approved_manifest_bytes(repo, RELEASE_IDENTITY_E4)
    print(f"LOCAL_MANIFEST_E4_SHA256={m4_sha}", flush=True)

    host, port = _resolve_ssh_host_port(ssh_target)
    script_bytes = Path(__file__).read_bytes()

    with tempfile.TemporaryDirectory(prefix="n3w-r8v13-13-p2s-") as raw_tmp:
        ctl_path = str(Path(raw_tmp) / "ssh.ctl")
        ssh_opts: tuple[str, ...] | None = None
        try:
            if resume_after_reboot1:
                print("LOCAL_RESUME_AFTER_REBOOT_1=true", flush=True)
                e3_handoff = dict(COMPLETED_STAGE_A_HANDOFF)
                ssh_opts = _open_control_master(
                    ctl_path,
                    ssh_target,
                    prompt_notice=">>> 请输入 SSH 密码以验证重启 #1 并继续 Tx E4 <<<",
                )
            else:
                # ---- Stage A: Boundary 5 — Tx E3 U13A_COMMITTED post-commit marker + Reboot #1 ----
                ssh_opts = _open_control_master(ctl_path, ssh_target)
                out_a = _run_remote_stage(
                    ssh_target, ssh_opts, script_bytes, "e3-postcommit-prepare-and-reboot", {}
                )
                e3_handoff = extract_prefixed_json(out_a, "E3_POSTCOMMIT_HANDOFF_JSON=")

                # ---- Reboot #1 Wait ----
                ssh_opts = _wait_reboot_and_reopen_master(
                    ctl_path, ssh_target, host, port, e3_handoff["pre_reboot_1_boot_id"], "1_E3_U13A"
                )

            # ---- Stage B: Verify Boundary 5 + Run Tx E4 (2026.10.4 -> 2026.10.0) to U11 + Reboot #2 ----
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
            _ssh_stream_bytes(ssh_target, ssh_opts, m4_bytes, REMOTE_STAGE_DIR / "approved-manifest-e4.json")
            b_cfg = {**e3_handoff, "manifest_e4_sha256": m4_sha}
            out_b = _run_remote_stage(
                ssh_target, ssh_opts, script_bytes, "e3-verify-and-e4-to-u11-reboot", b_cfg
            )
            e4_handoff = extract_prefixed_json(out_b, "E4_U11_REBOOT_HANDOFF_JSON=")

            # ---- Reboot #2 Wait ----
            ssh_opts = _wait_reboot_and_reopen_master(
                ctl_path, ssh_target, host, port, e4_handoff["pre_reboot_2_boot_id"], "2_E4_U11"
            )

            # ---- Stage C: Boundary 3 Boot Takeover + Boundary 4 Post-PUBLISHED SIGKILL -> U13B ----
            _run_remote_stage(
                ssh_target, ssh_opts, script_bytes, "e4-post-reboot-and-published-sigkill", e4_handoff
            )
            return 0
        finally:
            if ssh_opts is not None:
                _close_control_master(ctl_path, ssh_target)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="R8V13-13 Part 2 (Swapped): Boundary 5 on Tx E3 U13A + Boundaries 3/4 on Tx E4 U11->U13B"
    )
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path(__file__).resolve().parents[4]
        if len(Path(__file__).resolve().parents) >= 5
        else Path.cwd(),
    )
    parser.add_argument("--resume-after-reboot1", action="store_true")
    parser.add_argument(
        "--remote-stage",
        choices=(
            "e3-postcommit-prepare-and-reboot",
            "e3-verify-and-e4-to-u11-reboot",
            "e4-post-reboot-and-published-sigkill",
        ),
        default="",
    )
    parser.add_argument("--config-b64", default="")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.remote_stage:
            cfg = json.loads(base64.urlsafe_b64decode(args.config_b64.encode("ascii")))
            paths = RemotePaths()
            if args.remote_stage == "e3-postcommit-prepare-and-reboot":
                return _stage_e3_postcommit_prepare_and_reboot(cfg, paths)
            if args.remote_stage == "e3-verify-and-e4-to-u11-reboot":
                return _stage_e3_verify_and_e4_to_u11_reboot(cfg, paths)
            if args.remote_stage == "e4-post-reboot-and-published-sigkill":
                return _stage_e4_post_reboot_and_published_sigkill(cfg, paths)
            raise GateError(f"unknown_remote_stage:{args.remote_stage}")
        return run_local_driver(args.repo, resume_after_reboot1=args.resume_after_reboot1)
    except GateError as error:
        print(f"GATE_STOP={error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
