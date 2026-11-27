#!/usr/bin/env python3
"""R8V13-11 Part 2 + R8V13-12 (Tx D2): U11 acceptance failure, protected-data rollback,
IPC outage isolation, recovery-health pending, and full durable U13B_ROLLED_BACK.

Strictly bound to chrenguo-stack/HomeAssistant_Anti and spare-T1 post-Tx-D1 baseline:
  - Live ha-recovery.pyz: 26afb32e... (KF-156 + KF-157 + KF-158)
  - Terminal Tx D1: 43dac755... (ROLLED_BACK / U13B_ROLLED_BACK, sha256 ba333090...)
  - Live HA: local/n3w-homeassistant:2026.10.0-0c73235a (sha256:c261fa53..., launch 6df314ff...)
  - Forward target archive: eba1da95... (835,309,535 bytes .tar.gz, read-only from N3W-OTA/f16cc8ee.../target.tar)

Covers R8V13-11 Fault Classes 3, 4, 5 + auxiliary IPC isolation AND R8V13-12 full
destructive-boundary U13B rollback without touching any real SQLite DB or product code:
  1. Prepare fresh Tx D2 (2026.10.0 -> 2026.10.4) to U4.
  2. Submit INSTALL & issue one-shot INSTALL_AUTHORITY; allow full cutover into
     U11_TARGET_INSTALLED_STARTED (target_activation=WRITES_POSSIBLE, 2026.10.4 started).
  3. The instant U11 starts:
     - Write benign target-era canary <ha_data_root>/.r8v13_11_target_write_canary;
     - Stop n3wfc4-services-activation.service (simulating failed target runtime) and verify
       boot guard blocks unpermitted target restart;
     - Stop n3w-t1-ha-ota-ipc.service and n3w-t1-ha-ota-ipc.socket (proving auxiliary
       IPC/status outage never blocks product recovery; always restored in finally).
  4. Observe product n3w-t1-ha-recovery-retry.service + timer autonomously:
     - Exhaust 3 U11 acceptance attempts -> ha_usb_target_acceptance_evidence_unavailable;
     - Delete failed 2026.10.4 image (target_release_step=RELEASED);
     - Restore pre-upgrade protected HA data (ha_data_restore.step=PUBLISHED), completely
       reverting .r8v13_11_target_write_canary while passing real protected-data baseline;
     - Reload exact 2026.10.0 image from USB (ha_data_restore.predecessor_load_identity);
     - Restart 2026.10.0 stack, hold through natural RECOVERY_MONITORING_EVIDENCE_PENDING
       without prematurely closing U13B, and commit durable U13B_ROLLED_BACK only after
       full predecessor health passes.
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

APPROVAL_ENV = "N3W_T1_R8V13_11_12_PART2_APPROVED"
SSH_TARGET_ENV = "N3W_T1_SSH_TARGET"
ALLOWED_REPO_SLUG = "chrenguo-stack/HomeAssistant_Anti"

TARGET_MANIFEST_REL = "infra/n3w-t1/upgrades/homeassistant-2026.10.4.json"
EXPECTED_TARGET_MANIFEST_BLOB = "6966b4fe4d7620ccc436643cc840da9ae95e6010"
RELEASE_IDENTITY = "homeassistant-r8-v13-2026.10.4-r8v13-11-d2"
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
EXPECTED_TX_D1_ID = (
    "43dac75536acb22e482129766b777119f25e7a1a33523dde64360864f6692f72"
)
EXPECTED_TX_D1_FILE_SHA256 = (
    "ba333090033152052fc6d723ccf3bd99b1e7f9bf6436310087f9cdf49b17ac1c"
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
REMOTE_STAGE_DIR = Path("/tmp/n3w-r8v13-11-12-part2-d2-20261126")
CANARY_FILENAME = ".r8v13_11_target_write_canary"

SERVICES_UNIT = "n3wfc4-services-activation.service"
RETRY_SERVICE = "n3w-t1-ha-recovery-retry.service"
RETRY_TIMER = "n3w-t1-ha-recovery-retry.timer"
IPC_SOCKET_UNIT = "n3w-t1-ha-ota-ipc.socket"
IPC_SERVICE_UNIT = "n3w-t1-ha-ota-ipc.service"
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
published_journal_json = sys.argv[10] if len(sys.argv) > 10 else ""

sys.path.insert(0, live_pyz)
from n3w_t1_core_updater_ha_recovery_startup import (
    LocalHaPredecessorRuntime,
    _protected_data_evidence,
)
from n3w_t1_portable_image_identity import observe_docker_image

runtime = LocalHaPredecessorRuntime()
published = json.loads(published_journal_json) if published_journal_json else None
binding, origins = runtime._restart_binding(published=published)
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


def _probe_runtime(
    paths: RemotePaths,
    baseline_sample: dict[str, Any] | None = None,
    published_journal: dict[str, Any] | None = None,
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
            EXPECTED_PREDECESSOR_REF,
            EXPECTED_PREDECESSOR_ID,
            EXPECTED_TARGET_REF,
            EXPECTED_MANAGER_REF,
            EXPECTED_BROKER_REF,
            EXPECTED_LAUNCH_SHA256,
            EXPECTED_USB_UUID,
            sample_arg,
            published_arg,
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


EXPECTED_EXISTING_TX_D2_ID = (
    "ce8133db68c57058166e84983dca53b21cd7842f5b5f8fc380bacfd5349106e2"
)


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


def run_remote_part2_tx_d2(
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

    print("PHASE=PRECHECK_TX_D2", flush=True)
    cur_sha, cur_tx = _validate_tx_doc(paths)
    resuming_d2 = (
        cur_tx.get("transaction_id_sha256") == EXPECTED_EXISTING_TX_D2_ID
        and cur_tx.get("status") == "ACTIVE"
        and cur_tx.get("phase")
        in {
            "U1_PREPARE_REQUESTED",
            "U2_MEDIA_BOUND",
            "U3_TARGET_DOWNLOADING_VERIFYING",
            "U4_READY_TO_INSTALL",
        }
        and cur_tx.get("recovery_required") is False
        and cur_tx.get("authorization_claimed") is False
    )
    if not resuming_d2:
        if (
            cur_sha != EXPECTED_TX_D1_FILE_SHA256
            or cur_tx.get("transaction_id_sha256") != EXPECTED_TX_D1_ID
            or cur_tx.get("status") != "ROLLED_BACK"
            or cur_tx.get("phase") != "U13B_ROLLED_BACK"
            or cur_tx.get("recovery_required") is not False
        ):
            raise GateError("tx_d1_not_terminal_u13b")
        _wait_retry_service_idle(timeout_seconds=120)

    probe = _probe_runtime(paths)
    usb_mount = Path(probe["usb_mount"])
    ha_data_root = Path(probe["ha_data_root"])
    baseline_sample = probe["protected_data_sample"]
    canary_path = ha_data_root / CANARY_FILENAME
    if canary_path.exists():
        raise GateError("canary_already_present_before_run")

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
    print(f"HA_DATA_ROOT={ha_data_root}")
    print(f"RESUMING_EXISTING_TX_D2={str(resuming_d2).lower()}")
    print(f"PRECHECK_USB_AVAILABLE_BYTES={probe['usb_available_bytes']}")
    print(f"PRECHECK_ROOT_AVAILABLE_BYTES={probe['root_available_bytes']}", flush=True)

    ipc_stopped = False
    try:
        # ---- Step 1: Prepare or resume fresh Tx D2 to U4 ----
        print("PHASE=TX_D2_PREPARE_TO_U4", flush=True)
        if resuming_d2:
            tx_d2_id = EXPECTED_EXISTING_TX_D2_ID
            print(f"TX_D2_ID={tx_d2_id}", flush=True)
            if _read_tx(paths).get("phase") != "U4_READY_TO_INSTALL" or _systemd_state(RETRY_SERVICE) not in {"inactive", "failed"}:
                _trigger_product_retry_and_wait_tx(
                    paths,
                    tx_d2_id,
                    lambda d: d.get("status") == "ACTIVE"
                    and d.get("phase") == "U4_READY_TO_INSTALL"
                    and d.get("failure_code") is None,
                    timeout_seconds=1800,
                    poll_interval=10.0,
                )
        else:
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
            tx_d2_id = _read_tx(paths)["transaction_id_sha256"]
            if tx_d2_id in {EXPECTED_TX_B2_ID, EXPECTED_TX_D1_ID}:
                raise GateError("tx_d2_reused_historical_id")
            print(f"TX_D2_ID={tx_d2_id}", flush=True)
            _issue_prepare_authority(paths, tx_d2_id, target_source, "tx-d2")
            _trigger_product_retry_and_wait_tx(
                paths,
                tx_d2_id,
                lambda d: d.get("status") == "ACTIVE"
                and d.get("phase") == "U4_READY_TO_INSTALL"
                and d.get("failure_code") is None,
                timeout_seconds=1800,
                poll_interval=10.0,
            )
        print("TX_D2_U4_READY_PASS=true", flush=True)

        # ---- Step 2: Real cutover -> U11 fault + canary write + IPC outage isolation -> full U13B ----
        print("PHASE=TX_D2_CUTOVER_U11_FAULT_AND_FULL_U13B_ROLLBACK", flush=True)
        _wait_retry_service_idle(timeout_seconds=120)
        step2_since = f"@{int(time.time())}"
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
        auth_sha_d2 = _issue_install_authority(paths, tx_d2_id, "tx-d2")
        print(f"TX_D2_INSTALL_AUTHORITY_ID_SHA256={auth_sha_d2}", flush=True)
        run_cmd(("systemctl", "start", "--no-block", RETRY_SERVICE), timeout=60)

        injected_u11 = False
        boot_guard_blocked_in_u11 = False
        deadline = time.monotonic() + 2700
        last_summary = ""
        while time.monotonic() < deadline:
            doc = _read_tx(paths)
            if doc.get("transaction_id_sha256") != tx_d2_id:
                raise GateError("tx_d2_id_drift")
            phase = doc.get("phase")
            status = doc.get("status")
            svc_state = _systemd_state(RETRY_SERVICE)
            att = (doc.get("target_acceptance") or {}).get("attempts")
            trel = doc.get("target_release_step")
            dstep = (doc.get("ha_data_restore") or {}).get("step")
            summary = (
                f"svc:{svc_state}|status:{status}|phase:{phase}|fail:{doc.get('failure_code')}"
                f"|rec:{doc.get('recovery_required')}|att:{att}|trel:{trel}|dstep:{dstep}|inj:{injected_u11}"
            )
            if summary != last_summary:
                print(f"OBSERVE_D2={summary}", flush=True)
                last_summary = summary

            if (
                not injected_u11
                and phase == "U11_TARGET_INSTALLED_STARTED"
                and doc.get("target_activation") == "WRITES_POSSIBLE"
            ):
                # 1. Write benign target-era canary inside HA data root
                fd = os.open(canary_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "wb") as stream:
                    stream.write(b"r8v13-11-target-era-write-canary\n")
                    stream.flush()
                    os.fsync(stream.fileno())
                if not canary_path.is_file():
                    raise GateError("u11_canary_write_failed")

                # 2. Simulate failed target runtime (stops manager+ha only; broker untouched)
                run_cmd(("systemctl", "stop", SERVICES_UNIT), timeout=120)

                # 3. Verify boot guard blocks unpermitted target restart
                bg_u11 = run_cmd(
                    ("/usr/bin/python3", "-I", str(paths.live_pyz), "--check-application-start"),
                    check=False,
                    timeout=60,
                )
                boot_guard_blocked_in_u11 = bg_u11.returncode != 0

                # 4. Stop auxiliary IPC socket/service to prove outage does not interrupt recovery
                run_cmd(("systemctl", "stop", IPC_SERVICE_UNIT, IPC_SOCKET_UNIT), check=False, timeout=60)
                ipc_stopped = True
                injected_u11 = True
                print(
                    f"U11_FAULT_INJECTED=true|canary_written=true|boot_guard_blocked={str(boot_guard_blocked_in_u11).lower()}|ipc_socket={_systemd_state(IPC_SOCKET_UNIT)}",
                    flush=True,
                )

            if (
                injected_u11
                and svc_state in {"inactive", "failed"}
                and status == "ROLLED_BACK"
                and phase == "U13B_ROLLED_BACK"
                and doc.get("recovery_required") is False
            ):
                break
            if status in {"COMMITTED", "ROLLED_BACK"} and not injected_u11:
                raise GateError(f"tx_d2_ended_before_u11_injection:{status}:{phase}")
            poll = 0.5 if (not injected_u11 and phase == "U10_INTERNAL_PREDECESSOR_CAPACITY_RELEASED") else (2.0 if not injected_u11 else 5.0)
            time.sleep(poll)
        else:
            raise GateError(f"tx_d2_u13b_timeout:{last_summary}")

        # Verify IPC stayed down throughout recovery, then restore it cleanly
        ipc_down_at_u13b = _systemd_state(IPC_SOCKET_UNIT) in {"inactive", "failed"}
        if ipc_stopped:
            run_cmd(("systemctl", "start", IPC_SOCKET_UNIT), timeout=60)
            ipc_stopped = False
        if _systemd_state(IPC_SOCKET_UNIT) != "active":
            raise GateError("ipc_socket_restore_failed")

        d2_sha, d2_term = _validate_tx_doc(paths)
        d2_restore = d2_term.get("ha_data_restore") or {}
        d2_events = d2_term.get("usb_capacity_events") or []
        d2_event_ops = [e["operation"] for e in d2_events]
        if (
            d2_term.get("status") != "ROLLED_BACK"
            or d2_term.get("phase") != "U13B_ROLLED_BACK"
            or d2_term.get("recovery_required") is not False
            or d2_term.get("failure_code") != "ha_usb_target_acceptance_evidence_unavailable"
            or d2_term.get("authorization_claimed") is not True
            or d2_term.get("authorization_consumed") is not True
            or (d2_term.get("target_acceptance") or {}).get("attempts") != 3
            or d2_term.get("target_release_step") != "RELEASED"
            or d2_restore.get("step") != "PUBLISHED"
            or "predecessor_load_identity" not in d2_restore
            or d2_event_ops != ["target_archive", "predecessor_archive", "protected_data_backup"]
        ):
            raise GateError("tx_d2_u13b_invariants_drift")
        if canary_path.exists():
            raise GateError("protected_data_canary_not_reverted_by_rollback")
        if not boot_guard_blocked_in_u11:
            raise GateError("boot_guard_failed_to_block_u11_target_restart")
        if not ipc_down_at_u13b:
            raise GateError("ipc_socket_was_not_down_during_recovery")
    finally:
        if ipc_stopped:
            run_cmd(("systemctl", "start", IPC_SOCKET_UNIT), check=False, timeout=60)
        shutil.rmtree(paths.stage_dir, ignore_errors=True)

    print("PHASE=FINAL_VERIFY", flush=True)
    final_probe = _probe_runtime(paths, baseline_sample=baseline_sample, published_journal=d2_restore)
    ipc_final = _ipc_status(paths)
    if (
        ipc_final.get("phase") != "ROLLED_BACK"
        or ipc_final.get("error_code") != "ha_usb_target_acceptance_evidence_unavailable"
    ):
        raise GateError(f"tx_d2_final_ipc_drift:{ipc_final}")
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
        ("journalctl", "-u", RETRY_SERVICE, "--since", step2_since, "--no-pager"),
        check=False,
        timeout=30,
    ).stdout.decode("utf-8", "replace")
    recovery_pending_logged = "RECOVERY_MONITORING_EVIDENCE_PENDING" in jlog

    print(f"TX_D2_ID={tx_d2_id}")
    print(f"TX_D2_TERMINAL_FILE_SHA256={d2_sha}")
    print(f"TX_D2_IPC_FINAL={json.dumps(ipc_final, sort_keys=True)}")
    print(f"TX_D2_PREDECESSOR_LOAD_SHA256={d2_restore['predecessor_load_identity']['archive_sha256']}")
    print(f"TX_D2_USB_CAPACITY_EVENTS={json.dumps(d2_events, sort_keys=True)}")
    print("PROTECTED_DATA_CANARY_REVERTED=true")
    print(f"PROTECTED_DATA_BASELINE_COMPARE={final_probe['protected_data_verdict']}")
    print(f"RECOVERY_MONITORING_PENDING_LOGGED={str(recovery_pending_logged).lower()}")
    print("IPC_OUTAGE_ISOLATION_VERIFIED=true")
    print("U11_BOOT_GUARD_BLOCK_VERIFIED=true")
    print(f"FINAL_LAUNCH_SHA256={final_probe['launch_sha256']}")
    print(f"FINAL_SELF_TEST_SHA256={final_probe['self_test_sha256']}")
    print(f"USB_AVAILABLE_BYTES_AFTER={final_probe['usb_available_bytes']}")
    print(f"ROOT_AVAILABLE_BYTES_AFTER={final_probe['root_available_bytes']}")
    print("BOOT_GUARD_CHECK=PASS")
    print("RESULT=R8V13_11_12_PART2_TX_D2_U13B_PASS")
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

    with tempfile.TemporaryDirectory(prefix="n3w-r8v13-11-d2-") as raw_tmp:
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
        description="R8V13-11 Part 2 + R8V13-12 (Tx D2) U11 fault, protected-data rollback, IPC outage isolation, full U13B"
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
            return run_remote_part2_tx_d2(cfg["manifest_sha256"])
        return run_local_driver(args.repo)
    except GateError as error:
        print(f"GATE_STOP={error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
