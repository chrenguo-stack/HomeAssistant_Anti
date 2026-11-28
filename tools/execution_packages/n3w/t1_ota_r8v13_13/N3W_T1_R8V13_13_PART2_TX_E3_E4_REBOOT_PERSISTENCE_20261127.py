#!/usr/bin/env python3
"""R8V13-13 Part 2 (Tx E3 + Tx E4): 2 real host reboots (systemctl reboot) covering
Boundary 3 (pre-commit U11 power-loss / reboot + KF-155 boot takeover),
Boundary 4 (post-PUBLISHED / service-start secondary SIGKILL interruption), and
Boundary 5 (post-commit U13A_COMMITTED real reboot terminal respect & data preservation).

Mac-orchestrated 4-stage remote flow across 2 genuine kernel reboots:
  Stage 2.1 (e3-to-u11-and-reboot):
    - Prepare fresh Tx E3 (2026.10.0 -> 2026.10.4) -> INSTALL -> U11 (WRITES_POSSIBLE).
    - Write benign canary <ha_data_root>/.r8v13_13_precommit_canary (fsynced).
    - SIGKILL retry.service immediately at U11, sync, schedule real `systemctl reboot`.
  [Mac waits for TCP reconnect + new boot_id != pre_reboot_1_boot_id]
  Stage 2.2 (e3-post-reboot-and-published-sigkill):
    - Do NOT manually mount USB during rollback (proves product PrivateMounts recovery
      if host fstab does not mount USB).
    - Observe boot guard + startup.service/retry.service automatic rollback (KF-155).
    - Once ha_data_restore.step == PUBLISHED, predecessor_load_identity recorded, and
      SERVICES_UNIT is active/activating (before U13B commit), record published_inode and
      SIGKILL retry.service (Boundary 4 secondary interruption).
    - Observe natural retry.timer re-entry finish U13B_ROLLED_BACK with ZERO duplicate
      delete, ZERO duplicate data swap (final_inode == published_inode != pre_reboot_inode),
      canary removed, PROTECTED_DATA_COMPARE=PASS, exact 2026.10.0 healthy, SELF_TEST=PASS.
  Stage 2.3 (e4-to-u13a-and-reboot):
    - Prepare fresh Tx E4 (2026.10.0 -> 2026.10.4) -> full normal INSTALL -> U13A_COMMITTED.
    - Verify exact 2026.10.4 healthy, write benign post-commit keep marker
      <ha_data_root>/.r8v13_13_postcommit_keep (fsynced), sync, schedule 2nd `systemctl reboot`.
  [Mac waits for TCP reconnect + new boot_id != pre_reboot_2_boot_id]
  Stage 2.4 (e4-post-reboot-verify):
    - Wait for SERVICES_UNIT active + 1 full 30s retry.timer tick.
    - Assert transaction file SHA256 unchanged byte-for-byte, post-commit marker intact
      (cleaned after verification), exact 2026.10.4 healthy, 2026.10.0 NOT_FOUND,
      SELF_TEST=PASS, BOOT_GUARD_RC=0, IPC phase=COMMITTED error_code=None.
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

TARGET_MANIFEST_REL = "infra/n3w-t1/upgrades/homeassistant-2026.10.4.json"
EXPECTED_TARGET_MANIFEST_BLOB = "6966b4fe4d7620ccc436643cc840da9ae95e6010"
RELEASE_IDENTITY_E3 = "homeassistant-r8-v13-2026.10.4-r8v13-13-e3"
RELEASE_IDENTITY_E4 = "homeassistant-r8-v13-2026.10.4-r8v13-13-e4"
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
EXPECTED_TX_D2_ID = (
    "ce8133db68c57058166e84983dca53b21cd7842f5b5f8fc380bacfd5349106e2"
)
RESUMABLE_TX_E3_ID = (
    "0edccc61cec913b78c9e45d2009ef34eee4db9597b2f9451a8e500b062ecfffd"
)
EXPECTED_PREDECESSOR_REF = "local/n3w-homeassistant:2026.10.0-0c73235a"
EXPECTED_PREDECESSOR_ID = (
    "sha256:c261fa53f30508951833492ba2a19af6cfbb6aa8f2806b531d8f5c6599265306"
)
EXPECTED_TARGET_REF = "local/n3w-homeassistant:2026.10.4-5881590f"
EXPECTED_TARGET_ID = (
    "sha256:31bc185bfa185ed3dddce2f5bab867eb7d4ae96302bfd8b7f839fb0a9d5b7365"
)
EXPECTED_TARGET_ARCHIVE_SHA256 = (
    "eba1da958fc9c759c30d1cb34445c364e895bcd8d5e6c0d8392ab6849ece9973"
)
EXPECTED_TARGET_ARCHIVE_SIZE = 835309535
EXPECTED_MANAGER_REF = "local/greenhouse-manager:fresh-1cae18039eee"
EXPECTED_BROKER_REF = "local/n3w-mosquitto:2.1.2-3184566d"
EXPECTED_LAUNCH_SHA256_PRE_E3 = (
    "fd2122b06198ddefb4641b07fac7e06289a46bed9fc24f2aaf0419395ba6958c"
)
EXPECTED_USB_UUID = "b72ac2fc-79a0-4fb8-888e-f35b0114f959"
DEFAULT_USB_MOUNT = Path("/mnt/n3w-ha-r8-predecessor")

LIVE_PYZ = Path("/opt/n3w-t1-core-updater/ha-recovery.pyz")
UPDATER_STATE_ROOT = Path("/var/lib/n3w-t1-core-updater")
TX_FILE = UPDATER_STATE_ROOT / "homeassistant-usb-upgrade.json"
HOST_ED25519_PUB = Path("/etc/ssh/ssh_host_ed25519_key.pub")
REMOTE_STAGE_DIR = Path("/tmp/n3w-r8v13-13-part2-e3-e4-20261127")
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
published_journal_json = sys.argv[10] if len(sys.argv) > 10 else ""
require_usb_mounted = (sys.argv[11] if len(sys.argv) > 11 else "1") == "1"

sys.path.insert(0, live_pyz)
from n3w_t1_core_updater_ha_recovery_startup import (
    LocalHaPredecessorRuntime,
    _protected_data_evidence,
)
from n3w_t1_portable_image_identity import observe_docker_image

runtime = LocalHaPredecessorRuntime()
published = json.loads(published_journal_json) if published_journal_json else None
binding, origins = runtime._restart_binding(published=published)
raw_binding, _ = runtime._restart_binding(published=None)
if expected_launch_sha and binding["launch_sha256"] != expected_launch_sha:
    raise SystemExit(f"live_launch_sha_drift:{binding['launch_sha256']}")
for comp, ref in (
    ("homeassistant", expected_ha_ref),
    ("manager", expected_mgr_ref),
    ("broker", expected_broker_ref),
):
    if binding["images"][comp]["reference"] != ref:
        raise SystemExit(f"runtime_ref_drift:{comp}")
if binding["images"]["homeassistant"]["runtime_id"] != expected_ha_id:
    raise SystemExit("runtime_ha_id_drift")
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

usb_mount_str = None
usb_avail = None
try:
    mount = runtime._original_mountpoint(expected_usb_uuid)
    usb_mount_str = str(mount)
    usb_vfs = os.statvfs(mount)
    usb_avail = usb_vfs.f_bavail * usb_vfs.f_frsize
except Exception:
    if require_usb_mounted:
        raise

root_vfs = os.statvfs("/")
ha_root = runtime.ha_data_root.resolve(strict=True)

print(
    json.dumps(
        {
            "launch_sha256": binding["launch_sha256"],
            "raw_launch_sha256": raw_binding["launch_sha256"],
            "self_test_sha256": self_test.sha256,
            "ha_data_root": str(ha_root),
            "ha_data_inode": os.stat(ha_root).st_ino,
            "protected_data_verdict": compare_verdict,
            "protected_data_sample": captured_sample,
            "usb_mount": usb_mount_str,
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


def build_approved_manifest_bytes(repo: Path, release_identity: str) -> tuple[bytes, str]:
    _verify_local_repo_boundary(repo)
    target_path = repo / TARGET_MANIFEST_REL
    if not target_path.is_file() or target_path.is_symlink():
        raise GateError("target_manifest_missing")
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
        "release_identity": release_identity,
        "version": TARGET_VERSION,
        "target_archive_size_bytes": EXPECTED_TARGET_ARCHIVE_SIZE,
        "target": target,
    }
    encoded = (json.dumps(envelope, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    return encoded, sha256_bytes(encoded)


def _build_install_authorization_id(label: str) -> str:
    safe = "".join(ch if ch.isalnum() or ch in "_-" else "_" for ch in label.upper())
    return f"N3W_T1_CORE_UPDATER_R8V13_13_{safe}_{secrets.token_hex(8)}"


def extract_prefixed_json(output_text: str, prefix: str) -> dict[str, Any]:
    for line in reversed(output_text.splitlines()):
        if line.startswith(prefix):
            return json.loads(line[len(prefix) :])
    raise GateError(f"missing_handoff_marker:{prefix}")


def _boot_id() -> str:
    return Path("/proc/sys/kernel/random/boot_id").read_text(encoding="utf-8").strip()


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
    published_arg = json.dumps(published_journal, sort_keys=True) if published_journal is not None else ""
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
            published_arg,
            "1" if require_usb_mounted else "0",
        ),
        timeout=180,
    )
    return json.loads(res.stdout.decode("utf-8"))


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


def _write_private_json(path: Path, payload: dict[str, Any]) -> None:
    raw = (json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())


def _write_durable_marker(path: Path, content: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
    dir_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)


def _schedule_real_reboot(unit_suffix: str) -> None:
    os.sync()
    res = run_cmd(
        (
            "systemd-run",
            "--on-active=2s",
            f"--unit=n3w-r8v13-13-reboot-{unit_suffix}",
            "/bin/systemctl",
            "reboot",
        ),
        check=False,
        timeout=30,
    )
    if res.returncode != 0:
        subprocess.Popen(
            ("sh", "-c", "sleep 2 && sync && systemctl reboot"),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )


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
            ("/usr/bin/python3", "-I", "-c", REMOTE_INSTALL_BINDING_SCRIPT, str(paths.live_pyz), str(paths.tx_file)),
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


def _prepare_fresh_tx_to_u4(
    paths: RemotePaths,
    manifest_path: Path,
    manifest_sha256: str,
    release_identity: str,
    source_tar: Path,
    label: str,
    forbidden_ids: set[str],
) -> str:
    _wait_units_idle((STARTUP_SERVICE, RETRY_SERVICE), timeout_seconds=120)
    target_source = _materialize_candidate(
        paths, manifest_path, manifest_sha256, release_identity, source_tar
    )
    run_cmd(
        (
            "/usr/bin/python3",
            "-I",
            str(paths.live_pyz),
            "--maintenance-submit-approved-release",
            "PREPARE",
            "--release-identity",
            release_identity,
        ),
        timeout=120,
    )
    tx_id = _read_tx(paths)["transaction_id_sha256"]
    if tx_id in forbidden_ids:
        raise GateError(f"reused_historical_tx_id:{tx_id}")
    print(f"TX_{label.upper()}_ID={tx_id}", flush=True)
    _issue_prepare_authority(paths, tx_id, target_source, label)
    _trigger_product_retry_and_wait_tx(
        paths,
        tx_id,
        lambda d: d.get("status") == "ACTIVE"
        and d.get("phase") == "U4_READY_TO_INSTALL"
        and d.get("failure_code") is None,
        timeout_seconds=1800,
        poll_interval=10.0,
    )
    print(f"TX_{label.upper()}_U4_READY_PASS=true", flush=True)
    return tx_id


def _ensure_host_usb_mounted(mountpoint: Path) -> bool:
    check = run_cmd(
        ("findmnt", "--list", "--noheadings", "--source", f"UUID={EXPECTED_USB_UUID}"),
        check=False,
        timeout=30,
    )
    if check.returncode == 0 and check.stdout.strip():
        return False
    mountpoint.mkdir(parents=True, exist_ok=True)
    run_cmd(
        ("mount", "-t", "ext4", "-o", "rw,nodev,nosuid,noexec", f"UUID={EXPECTED_USB_UUID}", str(mountpoint)),
        timeout=30,
    )
    return True


def _stage_e3_to_u11_and_reboot(cfg: dict[str, Any], paths: RemotePaths) -> int:
    if os.geteuid() != 0:
        raise GateError("root_required")
    fingerprint = _verify_host_fingerprint(paths)
    if sha256_file(paths.live_pyz) != EXPECTED_LIVE_PYZ_SHA256:
        raise GateError("live_pyz_digest_drift")
    if _systemd_state(RETRY_TIMER) != "active" or _systemd_state(IPC_SOCKET_UNIT) != "active":
        raise GateError("updater_control_plane_not_active")

    manifest_e3 = paths.stage_dir / "approved-manifest-e3.json"
    if not manifest_e3.is_file() or sha256_file(manifest_e3) != cfg["manifest_e3_sha256"]:
        raise GateError("staged_manifest_e3_drift")

    print("PHASE=STAGE_2_1_TX_E3_TO_U11_AND_REBOOT", flush=True)
    _, cur_tx = _validate_tx_doc(paths)
    prev_id = cur_tx.get("transaction_id_sha256")
    is_terminal_e2 = (
        prev_id not in {EXPECTED_TX_B2_ID, EXPECTED_TX_D2_ID}
        and cur_tx.get("status") == "ROLLED_BACK"
        and cur_tx.get("phase") == "U13B_ROLLED_BACK"
        and cur_tx.get("recovery_required") is False
        and "predecessor_reload_identity" in cur_tx
    )
    is_resumable_e3 = (
        prev_id == RESUMABLE_TX_E3_ID
        and cur_tx.get("status") == "ACTIVE"
        and cur_tx.get("phase") in {
            "U1_PREPARE_REQUESTED",
            "U2_MEDIA_BOUND",
            "U3_TARGET_DOWNLOADING_VERIFYING",
            "U4_READY_TO_INSTALL",
        }
        and cur_tx.get("failure_code") is None
        and cur_tx.get("recovery_required") is False
        and (cur_tx.get("target_manifest_identity") or {}).get("release_identity") == RELEASE_IDENTITY_E3
    )
    if not (is_terminal_e2 or is_resumable_e3):
        raise GateError(
            f"part1_tx_e2_or_resumable_e3_required:{prev_id}:{cur_tx.get('status')}:{cur_tx.get('phase')}:{cur_tx.get('failure_code')}"
        )

    if is_terminal_e2:
        _wait_units_idle((STARTUP_SERVICE, RETRY_SERVICE), timeout_seconds=120)

    probe = _probe_runtime(
        paths,
        expected_ha_ref=EXPECTED_PREDECESSOR_REF,
        expected_ha_id=EXPECTED_PREDECESSOR_ID,
        absent_ha_ref=EXPECTED_TARGET_REF,
        expected_launch_sha=EXPECTED_LAUNCH_SHA256_PRE_E3,
    )
    usb_mount = Path(probe["usb_mount"])
    ha_data_root = Path(probe["ha_data_root"])
    canary_path = ha_data_root / PRECOMMIT_CANARY
    if canary_path.exists():
        raise GateError("precommit_canary_already_present")

    source_tar = usb_mount / "N3W-OTA" / EXPECTED_TX_B2_ID / "target.tar"
    if (
        not source_tar.is_file()
        or source_tar.lstat().st_size != EXPECTED_TARGET_ARCHIVE_SIZE
        or sha256_file(source_tar) != EXPECTED_TARGET_ARCHIVE_SHA256
    ):
        raise GateError("tx_b2_target_tar_missing_or_drift")
    min_usb_free = 5 * 1024**3 if is_resumable_e3 else 8 * 1024**3
    if probe["usb_available_bytes"] < min_usb_free:
        raise GateError(f"usb_free_too_low:{probe['usb_available_bytes']}")

    pre_boot_id = _boot_id()
    print(f"HOST_ED25519_FINGERPRINT={fingerprint}")
    print(f"PRE_REBOOT_1_BOOT_ID={pre_boot_id}")
    print(f"PRE_E3_LAUNCH_SHA256={probe['launch_sha256']}")
    print(f"PRE_E3_HA_DATA_INODE={probe['ha_data_inode']}")
    print(f"PRE_E3_USB_AVAILABLE_BYTES={probe['usb_available_bytes']}", flush=True)

    if is_resumable_e3:
        tx_e3_id = RESUMABLE_TX_E3_ID
        print(f"TX_E3_ID={tx_e3_id}", flush=True)
        if (
            cur_tx.get("phase") != "U4_READY_TO_INSTALL"
            or _systemd_state(RETRY_SERVICE) not in {"inactive", "failed"}
        ):
            _trigger_product_retry_and_wait_tx(
                paths,
                tx_e3_id,
                lambda d: d.get("status") == "ACTIVE"
                and d.get("phase") == "U4_READY_TO_INSTALL"
                and d.get("failure_code") is None,
                timeout_seconds=1800,
                poll_interval=10.0,
            )
        print("TX_E3_RESUMED_AT_U4=true")
        print("TX_E3_U4_READY_PASS=true", flush=True)
    else:
        tx_e3_id = _prepare_fresh_tx_to_u4(
            paths,
            manifest_e3,
            cfg["manifest_e3_sha256"],
            RELEASE_IDENTITY_E3,
            source_tar,
            "e3",
            {EXPECTED_TX_B2_ID, EXPECTED_TX_D2_ID, str(prev_id)},
        )

    _wait_units_idle((STARTUP_SERVICE, RETRY_SERVICE), timeout_seconds=120)
    run_cmd(
        (
            "/usr/bin/python3",
            "-I",
            str(paths.live_pyz),
            "--maintenance-submit-approved-release",
            "INSTALL",
            "--release-identity",
            RELEASE_IDENTITY_E3,
        ),
        timeout=120,
    )
    auth_sha_e3 = _issue_install_authority(paths, tx_e3_id, "tx-e3")
    print(f"TX_E3_INSTALL_AUTHORITY_ID_SHA256={auth_sha_e3}", flush=True)
    if _systemd_state(RETRY_SERVICE) in {"inactive", "failed"}:
        run_cmd(("systemctl", "start", "--no-block", RETRY_SERVICE), timeout=60)

    started_e3 = time.monotonic()
    deadline = started_e3 + 1800
    last_summary = ""
    last_emit_e3 = started_e3
    while time.monotonic() < deadline:
        doc = _read_tx(paths)
        if doc.get("transaction_id_sha256") != tx_e3_id:
            raise GateError("tx_e3_id_drift")
        phase = doc.get("phase")
        status = doc.get("status")
        tact = doc.get("target_activation")
        summary = f"status:{status}|phase:{phase}|tact:{tact}|rec:{doc.get('recovery_required')}"
        now = time.monotonic()
        if summary != last_summary:
            print(f"OBSERVE_E3_PRE_REBOOT={summary}", flush=True)
            last_summary = summary
            last_emit_e3 = now
        elif now - last_emit_e3 >= 60.0:
            print(f"HEARTBEAT_E3_PRE_REBOOT=elapsed={int(now - started_e3)}s|{summary}", flush=True)
            last_emit_e3 = now
        if phase == "U11_TARGET_INSTALLED_STARTED" and tact == "WRITES_POSSIBLE":
            _write_durable_marker(canary_path, b"r8v13-13-precommit-u11-canary\n")
            # Stop retry.timer (still enabled across reboot) and SIGKILL retry.service so shutdown cannot advance to U12/U13A
            run_cmd(("systemctl", "stop", RETRY_TIMER), timeout=30)
            try:
                run_cmd(("systemctl", "kill", "--signal=SIGKILL", RETRY_SERVICE), check=False, timeout=30)
                _wait_units_idle((RETRY_SERVICE,), timeout_seconds=30)
                snap = _read_tx(paths)
                if snap.get("status") != "ACTIVE" or snap.get("phase") != "U11_TARGET_INSTALLED_STARTED":
                    raise GateError(f"tx_e3_not_active_u11_before_reboot:{snap.get('status')}:{snap.get('phase')}")
                handoff = {
                    "auth_sha_e3": auth_sha_e3,
                    "baseline_sample": probe["protected_data_sample"],
                    "ha_data_root": str(ha_data_root),
                    "pre_reboot_boot_id": pre_boot_id,
                    "pre_reboot_data_inode": probe["ha_data_inode"],
                    "tx_e3_id": tx_e3_id,
                    "usb_mount": str(usb_mount),
                }
                print("E3_REBOOT_HANDOFF_JSON=" + json.dumps(handoff, sort_keys=True), flush=True)
                _schedule_real_reboot("e3")
            except BaseException:
                run_cmd(("systemctl", "start", RETRY_TIMER), check=False, timeout=30)
                raise
            return 0
        if status in {"COMMITTED", "ROLLED_BACK"}:
            raise GateError(f"tx_e3_ended_before_u11:{status}:{phase}")
        poll = 0.5 if phase == "U10_INTERNAL_PREDECESSOR_CAPACITY_RELEASED" else 2.0
        time.sleep(poll)
    raise GateError(f"tx_e3_u11_timeout:{last_summary}")


def _stage_e3_post_reboot_and_published_sigkill(cfg: dict[str, Any], paths: RemotePaths) -> int:
    if os.geteuid() != 0:
        raise GateError("root_required")
    _verify_host_fingerprint(paths)
    if sha256_file(paths.live_pyz) != EXPECTED_LIVE_PYZ_SHA256:
        raise GateError("live_pyz_digest_drift")

    post_boot_id = _boot_id()
    if post_boot_id == cfg["pre_reboot_boot_id"]:
        raise GateError("reboot_1_boot_id_did_not_change")

    host_usb_mounted = (
        run_cmd(
            ("findmnt", "--list", "--noheadings", "--source", f"UUID={EXPECTED_USB_UUID}"),
            check=False,
            timeout=30,
        ).returncode
        == 0
    )
    print("PHASE=STAGE_2_2_TX_E3_POST_REBOOT_AND_PUBLISHED_SIGKILL")
    print(f"POST_REBOOT_1_BOOT_ID={post_boot_id}")
    print(f"POST_REBOOT_1_HOST_USB_MOUNTED={str(host_usb_mounted).lower()}", flush=True)

    tx_e3_id = cfg["tx_e3_id"]
    ha_data_root = Path(cfg["ha_data_root"])
    canary_path = ha_data_root / PRECOMMIT_CANARY

    killed_published = False
    published_inode: int | None = None
    started_rec = time.monotonic()
    deadline = started_rec + 2400
    last_summary = ""
    last_emit_rec = started_rec
    while time.monotonic() < deadline:
        doc = _read_tx(paths)
        if doc.get("transaction_id_sha256") != tx_e3_id:
            raise GateError("tx_e3_id_drift_post_reboot")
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
            print(f"OBSERVE_E3_POST_REBOOT={summary}", flush=True)
            last_summary = summary
            last_emit_rec = now
        elif now - last_emit_rec >= 60.0:
            print(f"HEARTBEAT_E3_POST_REBOOT=elapsed={int(now - started_rec)}s|{summary}", flush=True)
            last_emit_rec = now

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
                    raise GateError(f"tx_e3_published_sigkill_state_drift:{snap_pub.get('status')}")
            if _systemd_state(RETRY_TIMER) != "active":
                raise GateError("retry_timer_not_rearmed_after_e3_published_sigkill")
            killed_published = True
            print(f"TX_E3_PUBLISHED_SIGKILL_CAPTURED=true|published_inode={published_inode}", flush=True)

        if (
            st_state in {"inactive", "failed"}
            and rt_state in {"inactive", "failed"}
            and status == "ROLLED_BACK"
            and phase == "U13B_ROLLED_BACK"
            and rec is False
        ):
            break
        if status == "COMMITTED":
            raise GateError("tx_e3_unexpectedly_committed_after_precommit_reboot")
        time.sleep(1.0 if not killed_published else 5.0)
    else:
        raise GateError(f"tx_e3_post_reboot_rollback_timeout:{last_summary}")

    if not killed_published or published_inode is None:
        raise GateError("tx_e3_missed_published_secondary_sigkill")

    e3_sha, e3_term = _validate_tx_doc(paths)
    e3_restore = e3_term.get("ha_data_restore") or {}
    final_e3_inode = os.stat(ha_data_root).st_ino
    if (
        e3_term.get("status") != "ROLLED_BACK"
        or e3_term.get("phase") != "U13B_ROLLED_BACK"
        or e3_term.get("recovery_required") is not False
        or e3_term.get("authorization_claimed") is not True
        or e3_term.get("authorization_consumed") is not True
        or e3_term.get("authorization_id_sha256") != cfg["auth_sha_e3"]
        or e3_term.get("target_release_step") != "RELEASED"
        or e3_restore.get("step") != "PUBLISHED"
        or "predecessor_load_identity" not in e3_restore
    ):
        raise GateError("tx_e3_u13b_invariants_drift")
    if canary_path.exists():
        raise GateError("tx_e3_precommit_canary_not_reverted")
    if final_e3_inode != published_inode:
        raise GateError(f"tx_e3_duplicate_data_swap_detected:pub={published_inode}:final={final_e3_inode}")
    if final_e3_inode == cfg["pre_reboot_data_inode"]:
        raise GateError("tx_e3_expected_single_inode_exchange_not_observed")

    remounted = _ensure_host_usb_mounted(Path(cfg["usb_mount"]))
    print(f"HOST_USB_REMOUNTED_AFTER_E3={str(remounted).lower()}", flush=True)

    e3_probe = _probe_runtime(
        paths,
        expected_ha_ref=EXPECTED_PREDECESSOR_REF,
        expected_ha_id=EXPECTED_PREDECESSOR_ID,
        absent_ha_ref=EXPECTED_TARGET_REF,
        expected_launch_sha=EXPECTED_LAUNCH_SHA256_PRE_E3,
        baseline_sample=cfg["baseline_sample"],
        published_journal=e3_restore,
        require_usb_mounted=True,
    )
    e3_ipc = _ipc_status(paths)
    if e3_ipc.get("phase") != "ROLLED_BACK":
        raise GateError(f"tx_e3_ipc_drift:{e3_ipc}")
    guard = run_cmd(
        ("/usr/bin/python3", "-I", str(paths.live_pyz), "--check-application-start"),
        check=False,
        timeout=60,
    )
    if guard.returncode != 0:
        raise GateError(f"tx_e3_boot_guard_failed:{guard.returncode}")

    done = {
        "baseline_sample": e3_probe["protected_data_sample"],
        "ha_data_root": str(ha_data_root),
        "new_live_launch_after_e3": e3_probe["raw_launch_sha256"],
        "post_reboot_1_boot_id": post_boot_id,
        "post_reboot_1_host_usb_mounted": host_usb_mounted,
        "published_inode": published_inode,
        "tx_e3_id": tx_e3_id,
        "tx_e3_terminal_file_sha256": e3_sha,
        "usb_mount": e3_probe["usb_mount"],
    }
    print(f"TX_E3_TERMINAL_FILE_SHA256={e3_sha}")
    print(f"TX_E3_INODE_CHAIN=pre:{cfg['pre_reboot_data_inode']}|pub:{published_inode}|final:{final_e3_inode}")
    print(f"TX_E3_NORMALIZED_LAUNCH_SHA256={e3_probe['launch_sha256']}")
    print(f"TX_E3_NEW_LIVE_LAUNCH_SHA256={e3_probe['raw_launch_sha256']}")
    print(f"TX_E3_SELF_TEST_SHA256={e3_probe['self_test_sha256']}")
    print(f"TX_E3_IPC_FINAL={json.dumps(e3_ipc, sort_keys=True)}")
    print("TX_E3_REBOOT_AND_PUBLISHED_SIGKILL_PASS=true")
    print("E3_DONE_JSON=" + json.dumps(done, sort_keys=True), flush=True)
    return 0


def _stage_e4_to_u13a_and_reboot(cfg: dict[str, Any], paths: RemotePaths) -> int:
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

    print("PHASE=STAGE_2_3_TX_E4_TO_U13A_AND_REBOOT", flush=True)
    _wait_units_idle((STARTUP_SERVICE, RETRY_SERVICE), timeout_seconds=120)
    usb_mount = Path(cfg["usb_mount"])
    source_tar = usb_mount / "N3W-OTA" / EXPECTED_TX_B2_ID / "target.tar"
    if (
        not source_tar.is_file()
        or source_tar.lstat().st_size != EXPECTED_TARGET_ARCHIVE_SIZE
        or sha256_file(source_tar) != EXPECTED_TARGET_ARCHIVE_SHA256
    ):
        raise GateError("tx_b2_target_tar_missing_or_drift")

    tx_e4_id = _prepare_fresh_tx_to_u4(
        paths,
        manifest_e4,
        cfg["manifest_e4_sha256"],
        RELEASE_IDENTITY_E4,
        source_tar,
        "e4",
        {EXPECTED_TX_B2_ID, EXPECTED_TX_D2_ID, cfg["tx_e3_id"]},
    )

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
    _trigger_product_retry_and_wait_tx(
        paths,
        tx_e4_id,
        lambda d: d.get("status") in {"COMMITTED", "ROLLED_BACK"} and d.get("recovery_required") is False,
        timeout_seconds=2700,
        poll_interval=10.0,
    )

    e4_sha, e4_term = _validate_tx_doc(paths)
    if (
        e4_term.get("status") != "COMMITTED"
        or e4_term.get("phase") != "U13A_COMMITTED"
        or e4_term.get("recovery_required") is not False
        or e4_term.get("failure_code") is not None
        or e4_term.get("authorization_claimed") is not True
        or e4_term.get("authorization_consumed") is not True
        or e4_term.get("authorization_id_sha256") != auth_sha_e4
    ):
        raise GateError(f"tx_e4_not_u13a_committed:{e4_term.get('status')}:{e4_term.get('phase')}")

    e4_probe = _probe_runtime(
        paths,
        expected_ha_ref=EXPECTED_TARGET_REF,
        expected_ha_id=EXPECTED_TARGET_ID,
        absent_ha_ref=EXPECTED_PREDECESSOR_REF,
        expected_launch_sha="",
        baseline_sample=cfg["baseline_sample"],
        require_usb_mounted=True,
    )
    e4_ipc = _ipc_status(paths)
    if e4_ipc.get("phase") != "COMMITTED" or e4_ipc.get("error_code") is not None:
        raise GateError(f"tx_e4_pre_reboot_ipc_drift:{e4_ipc}")

    ha_data_root = Path(e4_probe["ha_data_root"])
    keep_marker = ha_data_root / POSTCOMMIT_KEEP
    _write_durable_marker(keep_marker, POSTCOMMIT_KEEP_BYTES)
    pre_boot_2_id = _boot_id()

    handoff = {
        "auth_sha_e4": auth_sha_e4,
        "baseline_sample": e4_probe["protected_data_sample"],
        "e4_pre_reboot_inode": e4_probe["ha_data_inode"],
        "e4_pre_reboot_launch_sha256": e4_probe["raw_launch_sha256"],
        "ha_data_root": str(ha_data_root),
        "pre_reboot_2_boot_id": pre_boot_2_id,
        "tx_e4_id": tx_e4_id,
        "tx_e4_pre_reboot_file_sha256": e4_sha,
    }
    print(f"TX_E4_PRE_REBOOT_FILE_SHA256={e4_sha}")
    print(f"TX_E4_PRE_REBOOT_LAUNCH_SHA256={e4_probe['raw_launch_sha256']}")
    print(f"PRE_REBOOT_2_BOOT_ID={pre_boot_2_id}")
    print("E4_REBOOT_HANDOFF_JSON=" + json.dumps(handoff, sort_keys=True), flush=True)
    _schedule_real_reboot("e4")
    return 0


def _stage_e4_post_reboot_verify(cfg: dict[str, Any], paths: RemotePaths) -> int:
    if os.geteuid() != 0:
        raise GateError("root_required")
    _verify_host_fingerprint(paths)
    if sha256_file(paths.live_pyz) != EXPECTED_LIVE_PYZ_SHA256:
        raise GateError("live_pyz_digest_drift")

    post_boot_2_id = _boot_id()
    if post_boot_2_id == cfg["pre_reboot_2_boot_id"]:
        raise GateError("reboot_2_boot_id_did_not_change")

    print("PHASE=STAGE_2_4_TX_E4_POST_REBOOT_VERIFY")
    print(f"POST_REBOOT_2_BOOT_ID={post_boot_2_id}", flush=True)

    # Wait for services to come up automatically on boot + 1 full 30s retry.timer cycle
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
        raise GateError("e4_post_reboot_services_not_active_timeout")

    time.sleep(35.0)
    _wait_units_idle((STARTUP_SERVICE, RETRY_SERVICE), timeout_seconds=120)

    e4_post_sha, e4_post_tx = _validate_tx_doc(paths)
    if e4_post_sha != cfg["tx_e4_pre_reboot_file_sha256"]:
        raise GateError(f"tx_e4_file_mutated_after_commit_reboot:{e4_post_sha}")
    if (
        e4_post_tx.get("transaction_id_sha256") != cfg["tx_e4_id"]
        or e4_post_tx.get("status") != "COMMITTED"
        or e4_post_tx.get("phase") != "U13A_COMMITTED"
        or e4_post_tx.get("recovery_required") is not False
        or e4_post_tx.get("failure_code") is not None
    ):
        raise GateError("tx_e4_post_reboot_state_drift")

    keep_marker = Path(cfg["ha_data_root"]) / POSTCOMMIT_KEEP
    if not keep_marker.is_file() or keep_marker.read_bytes() != POSTCOMMIT_KEEP_BYTES:
        raise GateError("tx_e4_postcommit_data_marker_lost_or_overwritten")
    keep_marker.unlink()

    post_probe = _probe_runtime(
        paths,
        expected_ha_ref=EXPECTED_TARGET_REF,
        expected_ha_id=EXPECTED_TARGET_ID,
        absent_ha_ref=EXPECTED_PREDECESSOR_REF,
        expected_launch_sha=cfg["e4_pre_reboot_launch_sha256"],
        baseline_sample=cfg["baseline_sample"],
        require_usb_mounted=False,
    )
    if post_probe["ha_data_inode"] != cfg["e4_pre_reboot_inode"]:
        raise GateError("tx_e4_inode_changed_after_commit_reboot")

    ipc_final = _ipc_status(paths)
    if ipc_final.get("phase") != "COMMITTED" or ipc_final.get("error_code") is not None:
        raise GateError(f"tx_e4_post_reboot_ipc_drift:{ipc_final}")
    guard = run_cmd(
        ("/usr/bin/python3", "-I", str(paths.live_pyz), "--check-application-start"),
        check=False,
        timeout=60,
    )
    if guard.returncode != 0:
        raise GateError(f"tx_e4_post_reboot_boot_guard_failed:{guard.returncode}")

    shutil.rmtree(paths.stage_dir, ignore_errors=True)

    print(f"TX_E4_ID={cfg['tx_e4_id']}")
    print(f"TX_E4_POST_REBOOT_FILE_SHA256={e4_post_sha}")
    print("TX_E4_FILE_SHA256_UNCHANGED=true")
    print("TX_E4_POSTCOMMIT_DATA_PRESERVED=true")
    print(f"TX_E4_IPC_FINAL={json.dumps(ipc_final, sort_keys=True)}")
    print(f"FINAL_HA_REF={EXPECTED_TARGET_REF}")
    print(f"FINAL_LAUNCH_SHA256={post_probe['raw_launch_sha256']}")
    print(f"FINAL_HA_DATA_INODE={post_probe['ha_data_inode']}")
    print(f"FINAL_PROTECTED_DATA_COMPARE={post_probe['protected_data_verdict']}")
    print(f"FINAL_SELF_TEST_SHA256={post_probe['self_test_sha256']}")
    print(f"USB_AVAILABLE_BYTES_AFTER={post_probe['usb_available_bytes']}")
    print(f"ROOT_AVAILABLE_BYTES_AFTER={post_probe['root_available_bytes']}")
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


def _open_control_master(ctl_path: str, ssh_target: str) -> tuple[str, ...]:
    master = subprocess.run(
        ("ssh", *SSH_OPTIONS, "-MNf", "-S", ctl_path, ssh_target),
        check=False,
        timeout=120,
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
    deadline = time.monotonic() + 360
    while time.monotonic() < deadline:
        _wait_tcp_reachable(host, port, timeout_seconds=max(30, int(deadline - time.monotonic())))
        time.sleep(5.0)
        try:
            ssh_opts = _open_control_master(ctl_path, ssh_target)
        except GateError:
            time.sleep(5.0)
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


def run_local_driver(repo: Path) -> int:
    if os.environ.get(APPROVAL_ENV) != "YES":
        raise GateError(f"explicit_approval_required:{APPROVAL_ENV}=YES")
    ssh_target = os.environ.get(SSH_TARGET_ENV, "").strip()
    if not ssh_target:
        raise GateError(f"ssh_target_required:{SSH_TARGET_ENV}")

    m3_bytes, m3_sha = build_approved_manifest_bytes(repo, RELEASE_IDENTITY_E3)
    m4_bytes, m4_sha = build_approved_manifest_bytes(repo, RELEASE_IDENTITY_E4)
    print(f"LOCAL_MANIFEST_E3_SHA256={m3_sha}")
    print(f"LOCAL_MANIFEST_E4_SHA256={m4_sha}", flush=True)

    host, port = _resolve_ssh_host_port(ssh_target)
    script_bytes = Path(__file__).read_bytes()

    with tempfile.TemporaryDirectory(prefix="n3w-r8v13-13-p2-") as raw_tmp:
        ctl_path = str(Path(raw_tmp) / "ssh.ctl")
        ssh_opts: tuple[str, ...] | None = None
        try:
            # ---- Stage 2.1: Tx E3 -> U11 -> Reboot #1 ----
            ssh_opts = _open_control_master(ctl_path, ssh_target)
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
            _ssh_stream_bytes(ssh_target, ssh_opts, m3_bytes, REMOTE_STAGE_DIR / "approved-manifest-e3.json")
            out_2_1 = _run_remote_stage(
                ssh_target, ssh_opts, script_bytes, "e3-to-u11-and-reboot", {"manifest_e3_sha256": m3_sha}
            )
            e3_handoff = extract_prefixed_json(out_2_1, "E3_REBOOT_HANDOFF_JSON=")

            # ---- Reboot #1 Wait ----
            ssh_opts = _wait_reboot_and_reopen_master(
                ctl_path, ssh_target, host, port, e3_handoff["pre_reboot_boot_id"], "1_E3_U11"
            )

            # ---- Stage 2.2: Tx E3 post-reboot boot-takeover + PUBLISHED SIGKILL -> U13B ----
            out_2_2 = _run_remote_stage(
                ssh_target, ssh_opts, script_bytes, "e3-post-reboot-and-published-sigkill", e3_handoff
            )
            e3_done = extract_prefixed_json(out_2_2, "E3_DONE_JSON=")

            # ---- Stage 2.3: Tx E4 -> U13A_COMMITTED -> Reboot #2 ----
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
            e4_cfg = {**e3_done, "manifest_e4_sha256": m4_sha}
            out_2_3 = _run_remote_stage(
                ssh_target, ssh_opts, script_bytes, "e4-to-u13a-and-reboot", e4_cfg
            )
            e4_handoff = extract_prefixed_json(out_2_3, "E4_REBOOT_HANDOFF_JSON=")

            # ---- Reboot #2 Wait ----
            ssh_opts = _wait_reboot_and_reopen_master(
                ctl_path, ssh_target, host, port, e4_handoff["pre_reboot_2_boot_id"], "2_E4_U13A"
            )

            # ---- Stage 2.4: Tx E4 post-commit reboot verify ----
            _run_remote_stage(
                ssh_target, ssh_opts, script_bytes, "e4-post-reboot-verify", e4_handoff, timeout=900
            )
            return 0
        finally:
            if ssh_opts is not None:
                _close_control_master(ctl_path, ssh_target)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="R8V13-13 Part 2 (Tx E3 + Tx E4): 2 real host reboots + post-PUBLISHED SIGKILL"
    )
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path(__file__).resolve().parents[4]
        if len(Path(__file__).resolve().parents) >= 5
        else Path.cwd(),
    )
    parser.add_argument(
        "--remote-stage",
        choices=(
            "e3-to-u11-and-reboot",
            "e3-post-reboot-and-published-sigkill",
            "e4-to-u13a-and-reboot",
            "e4-post-reboot-verify",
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
            if args.remote_stage == "e3-to-u11-and-reboot":
                return _stage_e3_to_u11_and_reboot(cfg, paths)
            if args.remote_stage == "e3-post-reboot-and-published-sigkill":
                return _stage_e3_post_reboot_and_published_sigkill(cfg, paths)
            if args.remote_stage == "e4-to-u13a-and-reboot":
                return _stage_e4_to_u13a_and_reboot(cfg, paths)
            if args.remote_stage == "e4-post-reboot-verify":
                return _stage_e4_post_reboot_verify(cfg, paths)
            raise GateError(f"unknown_remote_stage:{args.remote_stage}")
        return run_local_driver(args.repo)
    except GateError as error:
        print(f"GATE_STOP={error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
