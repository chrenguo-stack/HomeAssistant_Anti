#!/usr/bin/env python3
"""R8V13-13 Part 1 (Tx E1 + Tx E2): Sudden SIGKILL interruption & boot-recovery takeover
at Boundary 1 (U7 first stop / pre-cutover) and Boundary 2 (U10 post-predecessor-release).

Strictly bound to chrenguo-stack/HomeAssistant_Anti and spare-T1 post-Tx-D2 baseline:
  - Live ha-recovery.pyz: 26afb32e... (zero product code changes)
  - Terminal Tx D2: ce8133db... (ROLLED_BACK / U13B_ROLLED_BACK, sha256 f78fdb0c...)
  - Live HA: local/n3w-homeassistant:2026.10.0-0c73235a (sha256:c261fa53..., launch fd2122b0...)
  - Forward target archive: eba1da95... (835,309,535 bytes .tar.gz from N3W-OTA/f16cc8ee.../target.tar)

Acceptance sequence (no host reboot):
  1. Tx E1 (Boundary 1 — first stop / U7 interruption):
     - Prepare fresh Tx E1 (2026.10.0 -> 2026.10.4) to U4.
     - Submit INSTALL + issue INSTALL_AUTHORITY; when phase reaches
       U7_HA_QUIESCED_DATA_BACKUP_PREPARING (predecessor_start persisted, HA quiesced,
       authorization_claimed=False), immediately SIGKILL n3w-t1-ha-recovery-retry.service.
     - Trigger real boot-recovery entrypoint n3w-t1-ha-recovery-startup.service and let
       natural retry.timer finish health verification -> ROLLED_BACK
       (pre_cutover_predecessor_restored=True, failure_code=ha_usb_pre_cutover_interrupted,
       authorization_claimed=False, authorization_consumed=False).
  2. Tx E2 (Boundary 2 — post-predecessor-release / U10 interruption):
     - Prepare fresh Tx E2 (2026.10.0 -> 2026.10.4) to U4.
     - Submit INSTALL + issue INSTALL_AUTHORITY; on first observation of
       U10_INTERNAL_PREDECESSOR_CAPACITY_RELEASED (authorization_consumed=True,
       predecessor_release_observed=True, 2026.10.0 deleted, before target_activation),
       immediately SIGKILL n3w-t1-ha-recovery-retry.service.
     - Verify boot guard blocks start (rc != 0) and 2026.10.0 image is absent locally.
     - Trigger real boot-recovery entrypoint n3w-t1-ha-recovery-startup.service + natural
       retry.timer -> _reconcile_predecessor_release() reconciles actual image state without
       replaying consumed authorization or repeating deletes, reloads exact 2026.10.0 from
       USB (predecessor_reload_identity), restarts services, passes health, commits durable
       U13B_ROLLED_BACK.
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
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

APPROVAL_ENV = "N3W_T1_R8V13_13_PART1_APPROVED"
SSH_TARGET_ENV = "N3W_T1_SSH_TARGET"
ALLOWED_REPO_SLUG = "chrenguo-stack/HomeAssistant_Anti"

TARGET_MANIFEST_REL = "infra/n3w-t1/upgrades/homeassistant-2026.10.4.json"
EXPECTED_TARGET_MANIFEST_BLOB = "6966b4fe4d7620ccc436643cc840da9ae95e6010"
RELEASE_IDENTITY_E1 = "homeassistant-r8-v13-2026.10.4-r8v13-13-e1"
RELEASE_IDENTITY_E2 = "homeassistant-r8-v13-2026.10.4-r8v13-13-e2"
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
EXPECTED_TX_D2_FILE_SHA256 = (
    "f78fdb0c59b019657ce7c54fd4f6cdfb03a76ec63e3e789f9ae0a7b7e3c96ec2"
)
COMPLETED_TX_E1_ID = (
    "dd1e8b3683da96ed6b8394f96160a09e9738c48152e81a43bcc8fe2c03242ac7"
)
COMPLETED_TX_E1_FILE_SHA256 = (
    "a08806386e09687c7d81fb3130d84b0221aae63f3e347a52878ae772beffe046"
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
    "fd2122b06198ddefb4641b07fac7e06289a46bed9fc24f2aaf0419395ba6958c"
)
EXPECTED_USB_UUID = "b72ac2fc-79a0-4fb8-888e-f35b0114f959"

LIVE_PYZ = Path("/opt/n3w-t1-core-updater/ha-recovery.pyz")
UPDATER_STATE_ROOT = Path("/var/lib/n3w-t1-core-updater")
TX_FILE = UPDATER_STATE_ROOT / "homeassistant-usb-upgrade.json"
HOST_ED25519_PUB = Path("/etc/ssh/ssh_host_ed25519_key.pub")
REMOTE_STAGE_DIR = Path("/tmp/n3w-r8v13-13-part1-e1-e2-20261127")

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
baseline_sample_json = sys.argv[9]

sys.path.insert(0, live_pyz)
from n3w_t1_core_updater_ha_recovery_startup import (
    LocalHaPredecessorRuntime,
    _protected_data_evidence,
)
from n3w_t1_portable_image_identity import observe_docker_image

runtime = LocalHaPredecessorRuntime()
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
    raise SystemExit("target_2026_10_4_unexpectedly_present")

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

mount = runtime._original_mountpoint(expected_usb_uuid)
usb_vfs = os.statvfs(mount)
root_vfs = os.statvfs("/")

print(
    json.dumps(
        {
            "launch_sha256": binding["launch_sha256"],
            "self_test_sha256": self_test.sha256,
            "ha_data_root": str(runtime.ha_data_root.resolve(strict=True)),
            "ha_data_inode": os.stat(runtime.ha_data_root.resolve(strict=True)).st_ino,
            "protected_data_verdict": compare_verdict,
            "protected_data_sample": captured_sample,
            "usb_mount": str(mount),
            "usb_available_bytes": usb_vfs.f_bavail * usb_vfs.f_frsize,
            "root_available_bytes": root_vfs.f_bavail * root_vfs.f_frsize,
        },
        sort_keys=True,
    )
)
"""

REMOTE_IMAGE_STATUS_SCRIPT = r"""
import sys

live_pyz = sys.argv[1]
image_ref = sys.argv[2]
sys.path.insert(0, live_pyz)
from n3w_t1_core_updater_ha_recovery_startup import LocalHaPredecessorRuntime
from n3w_t1_portable_image_identity import observe_docker_image

rt = LocalHaPredecessorRuntime()
obs = observe_docker_image(
    image_ref,
    runner=lambda argv, **kw: rt._run(argv, timeout=kw["timeout"], check=False),
)
print(obs.status)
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


def _probe_runtime(paths: RemotePaths, baseline_sample: dict[str, Any] | None = None) -> dict[str, Any]:
    sample_arg = json.dumps(baseline_sample, sort_keys=True) if baseline_sample is not None else ""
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
            sample_arg,
        ),
        timeout=180,
    )
    return json.loads(res.stdout.decode("utf-8"))


def _image_status(paths: RemotePaths, image_ref: str) -> str:
    return (
        run_cmd(
            ("/usr/bin/python3", "-I", "-c", REMOTE_IMAGE_STATUS_SCRIPT, str(paths.live_pyz), image_ref),
            timeout=60,
        )
        .stdout.decode("utf-8", "replace")
        .strip()
    )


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


def run_remote_part1_tx_e1_e2(
    manifest_e1_sha256: str,
    manifest_e2_sha256: str,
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

    manifest_e1 = paths.stage_dir / "approved-manifest-e1.json"
    manifest_e2 = paths.stage_dir / "approved-manifest-e2.json"
    if not manifest_e1.is_file() or sha256_file(manifest_e1) != manifest_e1_sha256:
        raise GateError("staged_manifest_e1_drift")
    if not manifest_e2.is_file() or sha256_file(manifest_e2) != manifest_e2_sha256:
        raise GateError("staged_manifest_e2_drift")

    print("PHASE=PRECHECK_PART1_E1_E2", flush=True)
    _wait_units_idle((STARTUP_SERVICE, RETRY_SERVICE), timeout_seconds=120)
    cur_sha, cur_tx = _validate_tx_doc(paths)
    is_terminal_d2 = (
        cur_sha == EXPECTED_TX_D2_FILE_SHA256
        and cur_tx.get("transaction_id_sha256") == EXPECTED_TX_D2_ID
        and cur_tx.get("status") == "ROLLED_BACK"
        and cur_tx.get("phase") == "U13B_ROLLED_BACK"
        and cur_tx.get("recovery_required") is False
    )
    is_completed_e1 = (
        cur_sha == COMPLETED_TX_E1_FILE_SHA256
        and cur_tx.get("transaction_id_sha256") == COMPLETED_TX_E1_ID
        and cur_tx.get("status") == "ROLLED_BACK"
        and cur_tx.get("phase") == "U7_HA_QUIESCED_DATA_BACKUP_PREPARING"
        and cur_tx.get("recovery_required") is False
        and cur_tx.get("pre_cutover_predecessor_restored") is True
        and cur_tx.get("failure_code") == "ha_usb_pre_cutover_interrupted"
        and cur_tx.get("authorization_claimed") is False
        and cur_tx.get("authorization_consumed") is False
        and cur_tx.get("authorization_id_sha256") is None
        and "predecessor_start" in cur_tx
        and "ha_data_backup" not in cur_tx
    )
    if not (is_terminal_d2 or is_completed_e1):
        raise GateError(
            f"tx_d2_or_completed_e1_required:{cur_tx.get('transaction_id_sha256')}:{cur_tx.get('status')}:{cur_tx.get('phase')}"
        )

    probe = _probe_runtime(paths)
    usb_mount = Path(probe["usb_mount"])
    baseline_sample = probe["protected_data_sample"]
    source_tar = usb_mount / "N3W-OTA" / EXPECTED_TX_B2_ID / "target.tar"
    if (
        not source_tar.is_file()
        or source_tar.is_symlink()
        or source_tar.lstat().st_size != EXPECTED_TARGET_ARCHIVE_SIZE
        or sha256_file(source_tar) != EXPECTED_TARGET_ARCHIVE_SHA256
    ):
        raise GateError("tx_b2_target_tar_missing_or_drift")
    if probe["usb_available_bytes"] < 8 * 1024**3:
        raise GateError(f"usb_free_too_low:{probe['usb_available_bytes']}")

    print(f"HOST_ED25519_FINGERPRINT={fingerprint}")
    print(f"LIVE_RECOVERY_PYZ_SHA256={EXPECTED_LIVE_PYZ_SHA256}")
    print(f"PRECHECK_LAUNCH_SHA256={probe['launch_sha256']}")
    print(f"PRECHECK_HA_DATA_INODE={probe['ha_data_inode']}")
    print(f"PRECHECK_USB_AVAILABLE_BYTES={probe['usb_available_bytes']}")
    print(f"PRECHECK_ROOT_AVAILABLE_BYTES={probe['root_available_bytes']}", flush=True)

    forbidden_ids = {EXPECTED_TX_B2_ID, EXPECTED_TX_D2_ID}

    try:
        # ---- Case 1: Tx E1 — First-Stop (U7) SIGKILL interruption ----
        if is_completed_e1:
            print("PHASE=TX_E1_VERIFY_ALREADY_TERMINAL_U7_RECOVERY", flush=True)
            tx_e1_id = COMPLETED_TX_E1_ID
            e1_sha = cur_sha
            forbidden_ids.add(tx_e1_id)
            e1_ipc = _ipc_status(paths)
            if (
                e1_ipc.get("phase") != "ROLLED_BACK"
                or e1_ipc.get("error_code") != "ha_usb_pre_cutover_interrupted"
            ):
                raise GateError(f"tx_e1_ipc_drift:{e1_ipc}")
            print("TX_E1_ALREADY_TERMINAL_VERIFIED=true")
            print(f"TX_E1_ID={tx_e1_id}")
            print(f"TX_E1_TERMINAL_FILE_SHA256={e1_sha}")
            print(f"TX_E1_IPC_FINAL={json.dumps(e1_ipc, sort_keys=True)}")
            print(f"TX_E1_SELF_TEST_SHA256={probe['self_test_sha256']}")
            print("TX_E1_U7_SIGKILL_RECOVERY_PASS=true", flush=True)
        else:
            print("PHASE=TX_E1_PREPARE_AND_U7_SIGKILL", flush=True)
            tx_e1_id = _prepare_fresh_tx_to_u4(
                paths,
                manifest_e1,
                manifest_e1_sha256,
                RELEASE_IDENTITY_E1,
                source_tar,
                "e1",
                forbidden_ids,
            )
            forbidden_ids.add(tx_e1_id)

            _wait_units_idle((STARTUP_SERVICE, RETRY_SERVICE), timeout_seconds=120)
            run_cmd(
                (
                    "/usr/bin/python3",
                    "-I",
                    str(paths.live_pyz),
                    "--maintenance-submit-approved-release",
                    "INSTALL",
                    "--release-identity",
                    RELEASE_IDENTITY_E1,
                ),
                timeout=120,
            )
            auth_sha_e1 = _issue_install_authority(paths, tx_e1_id, "tx-e1")
            print(f"TX_E1_INSTALL_AUTHORITY_ID_SHA256={auth_sha_e1}", flush=True)
            if _systemd_state(RETRY_SERVICE) in {"inactive", "failed"}:
                run_cmd(("systemctl", "start", "--no-block", RETRY_SERVICE), timeout=60)

            deadline = time.monotonic() + 600
            last_summary = ""
            killed_e1 = False
            while time.monotonic() < deadline:
                doc = _read_tx(paths)
                if doc.get("transaction_id_sha256") != tx_e1_id:
                    raise GateError("tx_e1_id_drift")
                phase = doc.get("phase")
                status = doc.get("status")
                svc_state = _systemd_state(RETRY_SERVICE)
                summary = f"svc:{svc_state}|status:{status}|phase:{phase}|pstart:{'predecessor_start' in doc}|claimed:{doc.get('authorization_claimed')}"
                if summary != last_summary:
                    print(f"OBSERVE_E1={summary}", flush=True)
                    last_summary = summary
                if (
                    phase == "U7_HA_QUIESCED_DATA_BACKUP_PREPARING"
                    and "predecessor_start" in doc
                    and doc.get("authorization_claimed") is False
                ):
                    with _pause_retry_timer_for_sigkill():
                        run_cmd(("systemctl", "kill", "--signal=SIGKILL", RETRY_SERVICE), check=False, timeout=30)
                        _wait_units_idle((RETRY_SERVICE,), timeout_seconds=30)
                        snap_e1 = _read_tx(paths)
                        svc_after_kill_e1 = _systemd_state(SERVICES_UNIT)
                        if (
                            snap_e1.get("status") != "ACTIVE"
                            or snap_e1.get("phase") != "U7_HA_QUIESCED_DATA_BACKUP_PREPARING"
                            or "predecessor_start" not in snap_e1
                            or snap_e1.get("authorization_claimed") is not False
                            or snap_e1.get("authorization_consumed") is not False
                            or svc_after_kill_e1 not in {"inactive", "failed"}
                        ):
                            raise GateError(f"tx_e1_post_sigkill_state_drift:{snap_e1.get('phase')}:{svc_after_kill_e1}")
                    killed_e1 = True
                    break
                if phase in {"U9_LIVE_AUTHORIZATION_CLAIMED", "U10_INTERNAL_PREDECESSOR_CAPACITY_RELEASED"} or status in {"COMMITTED", "ROLLED_BACK"}:
                    raise GateError(f"tx_e1_missed_u7_window:{status}:{phase}")
                time.sleep(0.25)
            if not killed_e1:
                raise GateError(f"tx_e1_u7_sigkill_timeout:{last_summary}")

            if _systemd_state(RETRY_TIMER) != "active":
                raise GateError("retry_timer_not_rearmed_after_e1_sigkill")
            print(f"TX_E1_SIGKILL_U7_CAPTURED=true|services_state={svc_after_kill_e1}", flush=True)

            # Trigger real boot-recovery startup entrypoint, then let natural retry.timer close health
            run_cmd(("systemctl", "start", STARTUP_SERVICE), timeout=300)
            print("TX_E1_STARTUP_SERVICE_EXECUTED=true", flush=True)
            deadline = time.monotonic() + 600
            last_summary = ""
            while time.monotonic() < deadline:
                doc = _read_tx(paths)
                svc_state = _systemd_state(RETRY_SERVICE)
                summary = f"svc:{svc_state}|status:{doc.get('status')}|phase:{doc.get('phase')}|fail:{doc.get('failure_code')}|rec:{doc.get('recovery_required')}|restored:{doc.get('pre_cutover_predecessor_restored')}"
                if summary != last_summary:
                    print(f"OBSERVE_E1_REC={summary}", flush=True)
                    last_summary = summary
                if (
                    svc_state in {"inactive", "failed"}
                    and doc.get("status") == "ROLLED_BACK"
                    and doc.get("recovery_required") is False
                ):
                    break
                time.sleep(5.0)
            else:
                raise GateError(f"tx_e1_recovery_timeout:{last_summary}")

            e1_sha, e1_term = _validate_tx_doc(paths)
            if (
                e1_term.get("status") != "ROLLED_BACK"
                or e1_term.get("phase") != "U7_HA_QUIESCED_DATA_BACKUP_PREPARING"
                or e1_term.get("recovery_required") is not False
                or e1_term.get("pre_cutover_predecessor_restored") is not True
                or e1_term.get("failure_code") != "ha_usb_pre_cutover_interrupted"
                or e1_term.get("authorization_claimed") is not False
                or e1_term.get("authorization_consumed") is not False
                or e1_term.get("authorization_id_sha256") is not None
            ):
                raise GateError("tx_e1_terminal_invariants_drift")
            e1_ipc = _ipc_status(paths)
            if (
                e1_ipc.get("phase") != "ROLLED_BACK"
                or e1_ipc.get("error_code") != "ha_usb_pre_cutover_interrupted"
            ):
                raise GateError(f"tx_e1_ipc_drift:{e1_ipc}")
            e1_probe = _probe_runtime(paths, baseline_sample=baseline_sample)
            print(f"TX_E1_TERMINAL_FILE_SHA256={e1_sha}")
            print(f"TX_E1_IPC_FINAL={json.dumps(e1_ipc, sort_keys=True)}")
            print(f"TX_E1_SELF_TEST_SHA256={e1_probe['self_test_sha256']}")
            print("TX_E1_U7_SIGKILL_RECOVERY_PASS=true", flush=True)

        # ---- Case 2: Tx E2 — Post-Predecessor-Release (U10) SIGKILL interruption ----
        print("PHASE=TX_E2_PREPARE_AND_U10_SIGKILL", flush=True)
        tx_e2_id = _prepare_fresh_tx_to_u4(
            paths,
            manifest_e2,
            manifest_e2_sha256,
            RELEASE_IDENTITY_E2,
            source_tar,
            "e2",
            forbidden_ids,
        )
        forbidden_ids.add(tx_e2_id)

        _wait_units_idle((STARTUP_SERVICE, RETRY_SERVICE), timeout_seconds=120)
        run_cmd(
            (
                "/usr/bin/python3",
                "-I",
                str(paths.live_pyz),
                "--maintenance-submit-approved-release",
                "INSTALL",
                "--release-identity",
                RELEASE_IDENTITY_E2,
            ),
            timeout=120,
        )
        auth_sha_e2 = _issue_install_authority(paths, tx_e2_id, "tx-e2")
        print(f"TX_E2_INSTALL_AUTHORITY_ID_SHA256={auth_sha_e2}", flush=True)
        if _systemd_state(RETRY_SERVICE) in {"inactive", "failed"}:
            run_cmd(("systemctl", "start", "--no-block", RETRY_SERVICE), timeout=60)

        deadline = time.monotonic() + 900
        last_summary = ""
        killed_e2 = False
        snap_e2: dict[str, Any] = {}
        pred_img_status = ""
        while time.monotonic() < deadline:
            doc = _read_tx(paths)
            if doc.get("transaction_id_sha256") != tx_e2_id:
                raise GateError("tx_e2_id_drift")
            phase = doc.get("phase")
            status = doc.get("status")
            svc_state = _systemd_state(RETRY_SERVICE)
            rel_obs = doc.get("predecessor_release_observed")
            tact = doc.get("target_activation")
            summary = f"svc:{svc_state}|status:{status}|phase:{phase}|rel:{rel_obs}|tload:{'target_load_identity' in doc}|tact:{tact}"
            if summary != last_summary:
                print(f"OBSERVE_E2={summary}", flush=True)
                last_summary = summary
            if (
                phase == "U10_INTERNAL_PREDECESSOR_CAPACITY_RELEASED"
                and rel_obs is True
                and tact is None
            ):
                with _pause_retry_timer_for_sigkill():
                    run_cmd(("systemctl", "kill", "--signal=SIGKILL", RETRY_SERVICE), check=False, timeout=30)
                    _wait_units_idle((RETRY_SERVICE,), timeout_seconds=30)
                    snap_e2 = _read_tx(paths)
                    bg_u10 = run_cmd(
                        ("/usr/bin/python3", "-I", str(paths.live_pyz), "--check-application-start"),
                        check=False,
                        timeout=60,
                    )
                    pred_img_status = _image_status(paths, EXPECTED_PREDECESSOR_REF)
                    if (
                        snap_e2.get("status") != "ACTIVE"
                        or snap_e2.get("phase") != "U10_INTERNAL_PREDECESSOR_CAPACITY_RELEASED"
                        or snap_e2.get("authorization_claimed") is not True
                        or snap_e2.get("authorization_consumed") is not True
                        or snap_e2.get("predecessor_release_observed") is not True
                        or bg_u10.returncode == 0
                        or pred_img_status != "NOT_FOUND"
                    ):
                        raise GateError(
                            f"tx_e2_post_sigkill_state_drift:{snap_e2.get('phase')}:bg={bg_u10.returncode}:pred={pred_img_status}"
                        )
                killed_e2 = True
                break
            if tact is not None or phase == "U11_TARGET_INSTALLED_STARTED" or status in {"COMMITTED", "ROLLED_BACK"}:
                raise GateError(f"tx_e2_missed_u10_window:{status}:{phase}:{tact}")
            time.sleep(0.25)
        if not killed_e2:
            raise GateError(f"tx_e2_u10_sigkill_timeout:{last_summary}")

        if _systemd_state(RETRY_TIMER) != "active":
            raise GateError("retry_timer_not_rearmed_after_e2_sigkill")
        print(
            f"TX_E2_SIGKILL_U10_CAPTURED=true|boot_guard_blocked=true|pred_image={pred_img_status}|target_load_identity_present={'target_load_identity' in snap_e2}",
            flush=True,
        )

        # Trigger real boot-recovery startup entrypoint (non-blocking) + let natural retry.timer complete health
        run_cmd(("systemctl", "start", "--no-block", STARTUP_SERVICE), timeout=60)
        deadline = time.monotonic() + 1800
        last_summary = ""
        while time.monotonic() < deadline:
            doc = _read_tx(paths)
            st_state = _systemd_state(STARTUP_SERVICE)
            rt_state = _systemd_state(RETRY_SERVICE)
            summary = (
                f"startup:{st_state}|retry:{rt_state}|status:{doc.get('status')}|phase:{doc.get('phase')}"
                f"|rec:{doc.get('recovery_required')}|trel:{doc.get('target_release_step')}"
                f"|preload:{'predecessor_reload_identity' in doc}"
            )
            if summary != last_summary:
                print(f"OBSERVE_E2_REC={summary}", flush=True)
                last_summary = summary
            if (
                st_state in {"inactive", "failed"}
                and rt_state in {"inactive", "failed"}
                and doc.get("status") == "ROLLED_BACK"
                and doc.get("phase") == "U13B_ROLLED_BACK"
                and doc.get("recovery_required") is False
            ):
                break
            time.sleep(5.0)
        else:
            raise GateError(f"tx_e2_recovery_timeout:{last_summary}")

        e2_sha, e2_term = _validate_tx_doc(paths)
        if (
            e2_term.get("status") != "ROLLED_BACK"
            or e2_term.get("phase") != "U13B_ROLLED_BACK"
            or e2_term.get("recovery_required") is not False
            or e2_term.get("authorization_claimed") is not True
            or e2_term.get("authorization_consumed") is not True
            or e2_term.get("authorization_id_sha256") != auth_sha_e2
            or e2_term.get("target_release_step") != "RELEASED"
            or "predecessor_reload_identity" not in e2_term
            or "ha_data_restore" in e2_term
        ):
            raise GateError("tx_e2_terminal_invariants_drift")
        e2_ipc = _ipc_status(paths)
        if e2_ipc.get("phase") != "ROLLED_BACK":
            raise GateError(f"tx_e2_ipc_drift:{e2_ipc}")
    finally:
        run_cmd(("systemctl", "start", RETRY_TIMER), check=False, timeout=30)
        shutil.rmtree(paths.stage_dir, ignore_errors=True)

    print("PHASE=FINAL_VERIFY_PART1", flush=True)
    final_probe = _probe_runtime(paths, baseline_sample=baseline_sample)
    if sha256_file(source_tar) != EXPECTED_TARGET_ARCHIVE_SHA256:
        raise GateError("source_tx_b2_target_tar_corrupted")
    guard = run_cmd(
        ("/usr/bin/python3", "-I", str(paths.live_pyz), "--check-application-start"),
        check=False,
        timeout=60,
    )
    if guard.returncode != 0:
        raise GateError(f"boot_guard_failed:{guard.returncode}")

    print(f"TX_E1_ID={tx_e1_id}")
    print(f"TX_E1_TERMINAL_FILE_SHA256={e1_sha}")
    print(f"TX_E2_ID={tx_e2_id}")
    print(f"TX_E2_TERMINAL_FILE_SHA256={e2_sha}")
    print(f"TX_E2_PREDECESSOR_RELOAD_SHA256={e2_term['predecessor_reload_identity']['archive_sha256']}")
    print(f"TX_E2_IPC_FINAL={json.dumps(e2_ipc, sort_keys=True)}")
    print(f"FINAL_LAUNCH_SHA256={final_probe['launch_sha256']}")
    print(f"FINAL_HA_DATA_INODE={final_probe['ha_data_inode']}")
    print(f"FINAL_PROTECTED_DATA_COMPARE={final_probe['protected_data_verdict']}")
    print(f"FINAL_SELF_TEST_SHA256={final_probe['self_test_sha256']}")
    print(f"USB_AVAILABLE_BYTES_AFTER={final_probe['usb_available_bytes']}")
    print(f"ROOT_AVAILABLE_BYTES_AFTER={final_probe['root_available_bytes']}")
    print("BOOT_GUARD_CHECK=PASS")
    print("RESULT=R8V13_13_PART1_TX_E1_E2_PASS")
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

    m1_bytes, m1_sha = build_approved_manifest_bytes(repo, RELEASE_IDENTITY_E1)
    m2_bytes, m2_sha = build_approved_manifest_bytes(repo, RELEASE_IDENTITY_E2)
    print(f"LOCAL_MANIFEST_E1_SHA256={m1_sha}")
    print(f"LOCAL_MANIFEST_E2_SHA256={m2_sha}", flush=True)

    with tempfile.TemporaryDirectory(prefix="n3w-r8v13-13-p1-") as raw_tmp:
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
            _ssh_stream_bytes(ssh_target, ssh_opts, m1_bytes, REMOTE_STAGE_DIR / "approved-manifest-e1.json")
            _ssh_stream_bytes(ssh_target, ssh_opts, m2_bytes, REMOTE_STAGE_DIR / "approved-manifest-e2.json")

            script_bytes = Path(__file__).read_bytes()
            payload_b64 = base64.urlsafe_b64encode(
                json.dumps(
                    {"manifest_e1_sha256": m1_sha, "manifest_e2_sha256": m2_sha},
                    sort_keys=True,
                ).encode("utf-8")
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
        description="R8V13-13 Part 1 (Tx E1 + Tx E2): U7 and U10 SIGKILL interruption & boot-recovery takeover"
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
            return run_remote_part1_tx_e1_e2(cfg["manifest_e1_sha256"], cfg["manifest_e2_sha256"])
        return run_local_driver(args.repo)
    except GateError as error:
        print(f"GATE_STOP={error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
