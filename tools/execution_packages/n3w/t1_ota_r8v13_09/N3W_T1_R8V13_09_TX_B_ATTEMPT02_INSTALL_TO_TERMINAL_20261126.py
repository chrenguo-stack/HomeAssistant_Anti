#!/usr/bin/env python3
"""Controlled R8V13-09 fresh transaction B Attempt 02 INSTALL-to-terminal executor (U4 -> U13A/U13B).

Strictly bound to chrenguo-stack/HomeAssistant_Anti and fresh transaction B Attempt 02
(f16cc8ee..., ACTIVE at U4_READY_TO_INSTALL, 2026.10.0 -> 2026.10.4) running on
KF-156 + KF-157 repaired ha-recovery.pyz (0357cdd2...).

Flow:
1. Pre-mutation rebind (host fingerprint, live pyz 0357cdd2..., exact U4 tx B2
   a33fe592..., exact approved manifest & unexpired release pin, exact 2026.10.0
   launch 6df314ff..., target 2026.10.4 absent, monitoring self-test PASS).
2. Submit INSTALL intent (U4 -> U5).
3. Issue one-shot INSTALL authority bound to transaction B2 install binding SHA256.
4. Trigger the product systemd recovery owner (`systemctl start --no-block
   n3w-t1-ha-recovery-retry.service`) — never running `--resume-pending` under a
   fragile foreground SSH timeout — then observe read-only with live phase updates
   and periodic heartbeats until terminal (`U13A_COMMITTED` or `U13B_ROLLED_BACK`).
   Never replays INSTALL intent or issues a second authority.
5. Perform complete post-terminal verification (including KF-157 3-event
   usb_capacity_events check and KF-156 elapsed time) and emit sanitized report.

Local Mac driver uses Python 3.9+ stdlib only.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

APPROVAL_ENV = "N3W_T1_R8V13_09_TX_B_ATTEMPT02_INSTALL_APPROVED"
SSH_TARGET_ENV = "N3W_T1_SSH_TARGET"
SSH_CONTROL_PATH_ENV = "N3W_T1_SSH_CONTROL_PATH"
ALLOWED_REPO_SLUG = "chrenguo-stack/HomeAssistant_Anti"

RELEASE_IDENTITY = "homeassistant-r8-v13-2026.10.4"
AUTHORIZATION_ID = "N3W_T1_CORE_UPDATER_R8V13_09_TX_B_ATTEMPT02_INSTALL_20261126_01"
AUTHORITY_TTL_SECONDS = 7200
MIN_PIN_REMAINING_SECONDS = 300
PRODUCT_RECOVERY_SERVICE = "n3w-t1-ha-recovery-retry.service"

EXPECTED_HOST_ED25519_FINGERPRINT = (
    "SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE"
)
EXPECTED_LIVE_PYZ_SHA256 = (
    "0357cdd27139aad8fbb768d59e69ae5b6ec45cacc2a0b7603ff0c7a3140c28c3"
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
EXPECTED_TX_B2_U4_FILE_SHA256 = (
    "a33fe5928ee0132251d3c5b85e022c71388abcbf6a1ccd92b1ffd7c0544a1142"
)
EXPECTED_TX_B2_INSTALL_BINDING_SHA256 = (
    "8d27222b12c48279a709ed41b590272f296675e03229c4ca6b517f73f94e53e5"
)
EXPECTED_APPROVED_MANIFEST_SHA256 = (
    "65fe59bdb6f5cf30aa889d6f6d6564419ff33a5ad912e554596cf8be6a47a3fb"
)
EXPECTED_PREDECESSOR_REF = "local/n3w-homeassistant:2026.10.0-0c73235a"
EXPECTED_PREDECESSOR_ID = (
    "sha256:c261fa53f30508951833492ba2a19af6cfbb6aa8f2806b531d8f5c6599265306"
)
EXPECTED_TARGET_REF = "local/n3w-homeassistant:2026.10.4-5881590f"
EXPECTED_TARGET_VERSION = "2026.10.4"
EXPECTED_MANAGER_REF = "local/greenhouse-manager:fresh-1cae18039eee"
EXPECTED_BROKER_REF = "local/n3w-mosquitto:2.1.2-3184566d"
EXPECTED_PREMUTATION_LAUNCH_SHA256 = (
    "6df314ff886a9960c1ee9c52928391d4d36cc288242425bccb16ad1c00c8209d"
)
EXPECTED_USB_UUID = "b72ac2fc-79a0-4fb8-888e-f35b0114f959"

LIVE_PYZ = Path("/opt/n3w-t1-core-updater/ha-recovery.pyz")
UPDATER_STATE_ROOT = Path("/var/lib/n3w-t1-core-updater")
TX_FILE = UPDATER_STATE_ROOT / "homeassistant-usb-upgrade.json"
RELEASE_PIN_FILE = UPDATER_STATE_ROOT / "ha-release-pin.json"
APPROVED_MANIFEST_FILE = Path("/run/n3w/t1-ota/approved-homeassistant.json")
HOST_ED25519_PUB = Path("/etc/ssh/ssh_host_ed25519_key.pub")

SSH_OPTIONS = (
    "-o",
    "StrictHostKeyChecking=yes",
    "-o",
    "ConnectTimeout=15",
    "-o",
    "ServerAliveInterval=30",
    "-o",
    "ServerAliveCountMax=120",
)

REMOTE_PREMUTATION_SCRIPT = r"""
import hashlib
import json
import sys
import time
from pathlib import Path

live_pyz = sys.argv[1]
tx_path = Path(sys.argv[2])
pin_path = Path(sys.argv[3])
manifest_path = Path(sys.argv[4])
expected_tx_b2_id = sys.argv[5]
expected_binding_sha = sys.argv[6]
expected_manifest_sha = sys.argv[7]
expected_launch_sha = sys.argv[8]
expected_pred_ref = sys.argv[9]
expected_target_ref = sys.argv[10]
release_id = sys.argv[11]
min_pin_remaining = int(sys.argv[12])

sys.path.insert(0, live_pyz)
from n3w_t1_core_updater_ha_ipc import LocalApprovedHaRelease, RELEASE_PIN_SCHEMA
from n3w_t1_core_updater_ha_recovery_startup import (
    LocalHaPredecessorRuntime,
    requested_install_binding_sha256,
)
from n3w_t1_core_updater_ha_usb_state import validate_transaction_document
from n3w_t1_portable_image_identity import observe_docker_image

tx = validate_transaction_document(json.loads(tx_path.read_text(encoding="utf-8")))
if (
    tx.get("transaction_id_sha256") != expected_tx_b2_id
    or tx.get("status") != "ACTIVE"
    or tx.get("phase") != "U4_READY_TO_INSTALL"
    or tx.get("recovery_required") is not False
    or tx.get("failure_code") is not None
    or tx.get("authorization_claimed") is not False
    or tx.get("authorization_consumed") is not False
    or tx.get("authorization_id_sha256") is not None
    or "predecessor_start" in tx
    or tx.get("current_image_ref") != expected_pred_ref
    or tx.get("target_image_ref") != expected_target_ref
):
    raise SystemExit("tx_b2_u4_prestate_drift")

binding_sha = requested_install_binding_sha256(tx)
if binding_sha != expected_binding_sha:
    raise SystemExit(f"tx_b2_install_binding_drift:{binding_sha}")

if hashlib.sha256(manifest_path.read_bytes()).hexdigest() != expected_manifest_sha:
    raise SystemExit("approved_manifest_sha256_drift")
pin = json.loads(pin_path.read_text(encoding="utf-8"))
now = int(time.time())
if (
    pin.get("schema") != RELEASE_PIN_SCHEMA
    or pin.get("manifest_sha256") != expected_manifest_sha
    or type(pin.get("expires_at_unix")) is not int
    or pin["expires_at_unix"] - now < min_pin_remaining
):
    raise SystemExit("release_pin_expired_or_drift")

runtime = LocalHaPredecessorRuntime()
runtime.require_recovery_install()
resolver = LocalApprovedHaRelease(
    pin_path, manifest_path, lambda: runtime._runtime("homeassistant")
)
admission = resolver.resolve_homeassistant_release(release_id)
if admission.release_identity != release_id:
    raise SystemExit("release_admission_drift")

start_binding = runtime.capture_start_binding(tx)
if start_binding["launch_sha256"] != expected_launch_sha:
    raise SystemExit("premutation_launch_sha_drift")

obs_target = observe_docker_image(
    expected_target_ref,
    runner=lambda argv, **kw: runtime._run(argv, timeout=kw["timeout"], check=False),
)
if obs_target.status != "NOT_FOUND":
    raise SystemExit("target_2026_10_4_already_present")

self_test = runtime.acceptance_observer().run_monitoring_self_test()
if self_test.verdict != "PASS" or not self_test.sha256:
    raise SystemExit("premutation_self_test_failed")

print(
    json.dumps(
        {
            "launch_sha256": start_binding["launch_sha256"],
            "pin_expires_at_unix": pin["expires_at_unix"],
            "self_test_sha256": self_test.sha256,
        },
        sort_keys=True,
    )
)
"""

REMOTE_POST_TERMINAL_SCRIPT = r"""
import hashlib
import json
import os
import re
import sys
from pathlib import Path

live_pyz = sys.argv[1]
tx_path = Path(sys.argv[2])
expected_tx_a_id = sys.argv[3]
expected_tx_b1_id = sys.argv[4]
expected_tx_b2_id = sys.argv[5]
expected_target_ref = sys.argv[6]
expected_target_version = sys.argv[7]
expected_old_ref = sys.argv[8]
expected_old_id = sys.argv[9]
expected_mgr_ref = sys.argv[10]
expected_broker_ref = sys.argv[11]
expected_usb_uuid = sys.argv[12]

sys.path.insert(0, live_pyz)
from n3w_t1_core_updater_common import canonical, sha256_bytes
from n3w_t1_core_updater_ha_recovery_startup import (
    LocalHaPredecessorRuntime,
    _exclusive_image_references,
    _protected_data_evidence,
)
from n3w_t1_core_updater_ha_usb_state import validate_transaction_document
from n3w_t1_core_updater_host import EXPECTED_LISTENERS
from n3w_t1_portable_image_identity import (
    identity_from_dict,
    observe_docker_image,
    verify_runtime_document,
)

tx_raw = tx_path.read_bytes()
tx = validate_transaction_document(json.loads(tx_raw.decode("utf-8")))
if tx.get("transaction_id_sha256") != expected_tx_b2_id:
    raise SystemExit("post_terminal_tx_id_drift")

acceptance = tx.get("target_acceptance") or {}
events = tx.get("usb_capacity_events") or []
summary = {
    "tx_b2_id": expected_tx_b2_id,
    "tx_b2_file_sha256": hashlib.sha256(tx_raw).hexdigest(),
    "status": tx.get("status"),
    "phase": tx.get("phase"),
    "failure_code": tx.get("failure_code"),
    "recovery_required": tx.get("recovery_required"),
    "authorization_claimed": tx.get("authorization_claimed"),
    "authorization_consumed": tx.get("authorization_consumed"),
    "authorization_id_sha256": tx.get("authorization_id_sha256"),
    "target_loaded_image_id": tx.get("target_loaded_image_id"),
    "acceptance_attempts": acceptance.get("attempts"),
    "acceptance_verdicts": acceptance.get("last_attempt_verdicts"),
    "acceptance_receipt_present": "receipt" in acceptance,
    "acceptance_retry_after_unix": acceptance.get("retry_after_unix"),
    "usb_capacity_events": events,
    "usb_capacity_event_operations": [e.get("operation") for e in events],
}

runtime = LocalHaPredecessorRuntime()
mount = runtime._original_mountpoint(expected_usb_uuid)
summary["tx_a_usb_preserved"] = (mount / "N3W-OTA" / expected_tx_a_id).is_dir()
summary["tx_b1_usb_preserved"] = (mount / "N3W-OTA" / expected_tx_b1_id).is_dir()
summary["tx_b2_usb_preserved"] = (mount / "N3W-OTA" / expected_tx_b2_id).is_dir()
usb_vfs = os.statvfs(mount)
root_vfs = os.statvfs("/")
summary["usb_available_bytes_after"] = usb_vfs.f_bavail * usb_vfs.f_frsize
summary["root_available_bytes_after"] = root_vfs.f_bavail * root_vfs.f_frsize

if tx.get("status") == "COMMITTED" and tx.get("phase") == "U13A_COMMITTED":
    runtime.require_recovery_install()
    compose = runtime.render_compose()
    bindings, modes = runtime._image_binding_authority_v2(compose)
    if bindings.get("homeassistant") != expected_target_ref or modes.get("homeassistant") != "dynamic":
        raise SystemExit("post_commit_compose_ha_binding_drift")
    if bindings.get("manager") != expected_mgr_ref or bindings.get("broker") != expected_broker_ref:
        raise SystemExit("post_commit_compose_peer_binding_drift")
    ota_ver = compose["services"]["manager"].get("environment", {}).get("GH_N3W_T1_OTA_INSTALLED_VERSION")
    if ota_ver != expected_target_version:
        raise SystemExit(f"post_commit_ota_version_drift:{ota_ver}")
    for comp in ("homeassistant", "manager", "broker"):
        if runtime.component_container_residue(comp):
            raise SystemExit(f"post_commit_residue:{comp}")
    rt = {comp: runtime._runtime(comp) for comp in ("homeassistant", "manager", "broker")}
    if (
        rt["homeassistant"]["image_ref"] != expected_target_ref
        or rt["homeassistant"]["image_id"] != tx.get("target_loaded_image_id")
        or rt["homeassistant"]["restart_count"] != 0
        or rt["homeassistant"]["platform"] != "linux/arm64"
        or rt["manager"]["image_ref"] != expected_mgr_ref
        or rt["broker"]["image_ref"] != expected_broker_ref
    ):
        raise SystemExit("post_commit_runtime_identity_drift")
    listeners = runtime._listener_snapshot()
    if listeners != EXPECTED_LISTENERS:
        raise SystemExit(f"post_commit_listener_drift:{listeners}")
    obs_ha = observe_docker_image(
        expected_target_ref,
        runner=lambda argv, **kw: runtime._run(argv, timeout=kw["timeout"], check=False),
    )
    if obs_ha.status != "AVAILABLE" or obs_ha.document is None:
        raise SystemExit("post_commit_ha_image_missing")
    if not _exclusive_image_references(obs_ha.document, expected_target_ref):
        raise SystemExit("post_commit_ha_exclusive_ref_failed")
    verdict = verify_runtime_document(identity_from_dict(tx["target_load_identity"]), obs_ha.document)
    if verdict.status != "VERIFIED" or verdict.runtime_image_id != tx.get("target_loaded_image_id"):
        raise SystemExit(f"post_commit_portable_identity_drift:{verdict.status}")
    obs_old_ref = observe_docker_image(
        expected_old_ref,
        runner=lambda argv, **kw: runtime._run(argv, timeout=kw["timeout"], check=False),
    )
    obs_old_id = observe_docker_image(
        expected_old_id,
        runner=lambda argv, **kw: runtime._run(argv, timeout=kw["timeout"], check=False),
    )
    if obs_old_ref.status != "NOT_FOUND" or obs_old_id.status != "NOT_FOUND":
        raise SystemExit("post_commit_old_2026_10_0_image_still_present")
    live_binding, origins = runtime._restart_binding()
    if runtime._check_running_predecessor(live_binding, origins) != {
        "broker": 1, "homeassistant": 1, "manager": 1
    }:
        raise SystemExit("post_commit_running_mounts_drift")
    pdata = _protected_data_evidence(origins)
    baseline_compare = pdata.compare(acceptance["data_sample"])
    if baseline_compare != "PASS":
        raise SystemExit(f"post_commit_protected_data_failed:{baseline_compare}")
    fresh_sample = pdata.capture()
    if fresh_sample.get("history") is None or fresh_sample.get("pairing") is None:
        raise SystemExit("post_commit_fresh_data_sample_incomplete")
    self_test = runtime.acceptance_observer().run_monitoring_self_test()
    if (
        self_test.verdict != "PASS"
        or not isinstance(self_test.sha256, str)
        or re.fullmatch(r"[0-9a-f]{64}", self_test.sha256) is None
    ):
        raise SystemExit("post_commit_self_test_failed")
    summary.update(
        {
            "post_commit_launch_sha256": live_binding["launch_sha256"],
            "ha_running_ref": rt["homeassistant"]["image_ref"],
            "ha_running_id": rt["homeassistant"]["image_id"],
            "ha_portable_identity_verdict": verdict.status,
            "ota_installed_version": ota_ver,
            "old_2026_10_0_image_present": False,
            "protected_data_baseline_compare": baseline_compare,
            "protected_data_fresh_sample_sha256": sha256_bytes(canonical(fresh_sample)),
            "monitoring_self_test": self_test.verdict,
            "monitoring_self_test_sha256": self_test.sha256,
            "listeners": listeners,
        }
    )

print(json.dumps(summary, sort_keys=True))
"""


class GateError(RuntimeError):
    """Fail-closed gate error."""


@dataclass(frozen=True)
class RemotePaths:
    live_pyz: Path = LIVE_PYZ
    state_root: Path = UPDATER_STATE_ROOT
    tx_file: Path = TX_FILE
    release_pin: Path = RELEASE_PIN_FILE
    approved_manifest: Path = APPROVED_MANIFEST_FILE
    host_ed25519_pub: Path = HOST_ED25519_PUB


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


def _observe_until_terminal(
    tx_file: Path,
    *,
    timeout_seconds: int = 3600,
    poll_interval: float = 10.0,
    heartbeat_seconds: float = 60.0,
) -> dict[str, Any]:
    started = time.monotonic()
    deadline = started + timeout_seconds
    last_marker = None
    last_heartbeat = started
    while time.monotonic() < deadline:
        doc = json.loads(tx_file.read_text(encoding="utf-8"))
        status = doc.get("status")
        phase = doc.get("phase")
        attempts = (doc.get("target_acceptance") or {}).get("attempts")
        loaded = bool(doc.get("target_loaded_image_id"))
        activation = doc.get("target_activation")
        marker = (status, phase, doc.get("recovery_required"), loaded, activation, attempts)
        now = time.monotonic()
        if marker != last_marker or (now - last_heartbeat) >= heartbeat_seconds:
            elapsed = int(now - started)
            print(
                f"OBSERVE_TX_B2=t+{elapsed}s|status:{status}|phase:{phase}"
                f"|recovery_required:{doc.get('recovery_required')}"
                f"|target_loaded:{loaded}|target_activation:{activation}|attempts:{attempts}",
                flush=True,
            )
            last_marker = marker
            last_heartbeat = now
        if status in {"COMMITTED", "ROLLED_BACK"}:
            return doc
        time.sleep(poll_interval)
    return json.loads(tx_file.read_text(encoding="utf-8"))


def run_remote_install(
    *,
    paths: RemotePaths = RemotePaths(),
    require_root: bool = True,
    poll_interval: float = 10.0,
    observe_timeout_seconds: int = 3600,
) -> int:
    if require_root and os.geteuid() != 0:
        raise GateError("root_required")
    fingerprint = _verify_host_fingerprint(paths)
    if sha256_file(paths.live_pyz) != EXPECTED_LIVE_PYZ_SHA256:
        raise GateError("live_pyz_digest_drift")
    if sha256_file(paths.tx_file) != EXPECTED_TX_B2_U4_FILE_SHA256:
        raise GateError("tx_b2_u4_file_sha256_drift")

    print("PHASE=PREMUTATION_REBIND", flush=True)
    pre = run_cmd(
        (
            "/usr/bin/python3",
            "-I",
            "-c",
            REMOTE_PREMUTATION_SCRIPT,
            str(paths.live_pyz),
            str(paths.tx_file),
            str(paths.release_pin),
            str(paths.approved_manifest),
            EXPECTED_TX_B2_ID,
            EXPECTED_TX_B2_INSTALL_BINDING_SHA256,
            EXPECTED_APPROVED_MANIFEST_SHA256,
            EXPECTED_PREMUTATION_LAUNCH_SHA256,
            EXPECTED_PREDECESSOR_REF,
            EXPECTED_TARGET_REF,
            RELEASE_IDENTITY,
            str(MIN_PIN_REMAINING_SECONDS),
        ),
        check=False,
        timeout=180,
    )
    if pre.returncode != 0:
        detail = (pre.stderr or pre.stdout).decode("utf-8", "replace").strip()
        raise GateError(f"premutation_rebind_failed:{detail[:240]}")
    pre_info = json.loads(pre.stdout.decode("utf-8"))
    print(f"HOST_ED25519_FINGERPRINT={fingerprint}")
    print(f"LIVE_RECOVERY_PYZ_SHA256={EXPECTED_LIVE_PYZ_SHA256}")
    print(f"PREMUTATION_LAUNCH_SHA256={pre_info['launch_sha256']}")
    print(f"PREMUTATION_SELF_TEST_SHA256={pre_info['self_test_sha256']}")
    print("PREMUTATION_REBIND=PASS", flush=True)

    print("PHASE=SUBMIT_INSTALL_INTENT", flush=True)
    sub = run_cmd(
        (
            "/usr/bin/python3",
            "-I",
            str(paths.live_pyz),
            "--maintenance-submit-approved-release",
            "INSTALL",
            "--release-identity",
            RELEASE_IDENTITY,
        ),
        check=False,
        timeout=120,
    )
    if sub.returncode != 0:
        detail = (sub.stderr or sub.stdout).decode("utf-8", "replace").strip()
        raise GateError(f"submit_install_intent_failed:{detail[:240]}")

    tx_u5 = json.loads(paths.tx_file.read_text(encoding="utf-8"))
    if (
        tx_u5.get("transaction_id_sha256") != EXPECTED_TX_B2_ID
        or tx_u5.get("status") != "ACTIVE"
        or tx_u5.get("phase") != "U5_INSTALL_REQUESTED_REVALIDATING"
    ):
        raise GateError("tx_b2_u5_state_invalid")
    print("INSTALL_INTENT_SUBMITTED=PASS", flush=True)

    print("PHASE=ISSUE_ONE_SHOT_INSTALL_AUTHORITY", flush=True)
    req_path = paths.state_root / f".tx-b2-install-req-{os.getpid()}.json"
    req_payload = (
        json.dumps(
            {
                "authorization_id": AUTHORIZATION_ID,
                "binding_sha256": EXPECTED_TX_B2_INSTALL_BINDING_SHA256,
                "expires_at_unix": int(time.time()) + AUTHORITY_TTL_SECONDS,
                "transaction_id_sha256": EXPECTED_TX_B2_ID,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        + "\n"
    ).encode("utf-8")
    try:
        fd = os.open(req_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(req_payload)
            stream.flush()
            os.fsync(stream.fileno())
        auth = run_cmd(
            (
                "/usr/bin/python3",
                "-I",
                str(paths.live_pyz),
                "--issue-install-authority",
                str(req_path),
            ),
            check=False,
            timeout=120,
        )
    finally:
        req_path.unlink(missing_ok=True)
    if auth.returncode != 0:
        detail = (auth.stderr or auth.stdout).decode("utf-8", "replace").strip()
        raise GateError(f"issue_install_authority_failed:{detail[:240]}")
    print("INSTALL_AUTHORITY_ISSUED=PASS", flush=True)

    print("PHASE=DISPATCH_PRODUCT_RECOVERY_SERVICE", flush=True)
    install_started = time.monotonic()
    dispatch = run_cmd(
        ("systemctl", "start", "--no-block", PRODUCT_RECOVERY_SERVICE),
        check=False,
        timeout=60,
    )
    print(f"PRODUCT_RECOVERY_OWNER={PRODUCT_RECOVERY_SERVICE}+timer")
    print(f"PRODUCT_RECOVERY_DISPATCH_RC={dispatch.returncode}", flush=True)
    if dispatch.returncode != 0:
        detail = (dispatch.stderr or dispatch.stdout).decode("utf-8", "replace").strip()
        raise GateError(f"product_recovery_dispatch_failed:{detail[:240]}")

    print("PHASE=OBSERVE_TO_TERMINAL", flush=True)
    terminal_doc = _observe_until_terminal(
        paths.tx_file,
        timeout_seconds=observe_timeout_seconds,
        poll_interval=poll_interval,
    )
    elapsed_sec = int(time.monotonic() - install_started)
    print(f"INSTALL_TO_TERMINAL_ELAPSED_SECONDS={elapsed_sec}", flush=True)
    if terminal_doc.get("status") not in {"COMMITTED", "ROLLED_BACK"}:
        raise GateError(
            f"tx_b2_nonterminal_after_observe:{terminal_doc.get('status')}:{terminal_doc.get('phase')}"
        )

    print("PHASE=POST_TERMINAL_VERIFY", flush=True)
    guard = run_cmd(
        ("/usr/bin/python3", "-I", str(paths.live_pyz), "--check-application-start"),
        check=False,
        timeout=30,
    )
    if guard.returncode != 0:
        raise GateError(f"post_terminal_boot_guard_failed:{guard.returncode}")

    post = run_cmd(
        (
            "/usr/bin/python3",
            "-I",
            "-c",
            REMOTE_POST_TERMINAL_SCRIPT,
            str(paths.live_pyz),
            str(paths.tx_file),
            EXPECTED_TX_A_ID,
            EXPECTED_TX_B1_ID,
            EXPECTED_TX_B2_ID,
            EXPECTED_TARGET_REF,
            EXPECTED_TARGET_VERSION,
            EXPECTED_PREDECESSOR_REF,
            EXPECTED_PREDECESSOR_ID,
            EXPECTED_MANAGER_REF,
            EXPECTED_BROKER_REF,
            EXPECTED_USB_UUID,
        ),
        check=False,
        timeout=180,
    )
    if post.returncode != 0:
        detail = (post.stderr or post.stdout).decode("utf-8", "replace").strip()
        raise GateError(f"post_terminal_verify_failed:{detail[:240]}")
    info = json.loads(post.stdout.decode("utf-8"))

    print(f"TRANSACTION_B2_ID={info['tx_b2_id']}")
    print(f"TRANSACTION_B2_FILE_SHA256={info['tx_b2_file_sha256']}")
    print(f"TRANSACTION_B2_STATUS={info['status']}")
    print(f"TRANSACTION_B2_PHASE={info['phase']}")
    print(f"TRANSACTION_B2_FAILURE_CODE={json.dumps(info['failure_code'])}")
    print(f"TRANSACTION_B2_RECOVERY_REQUIRED={str(info['recovery_required']).lower()}")
    print(f"TRANSACTION_B2_AUTHORIZATION_CLAIMED={str(info['authorization_claimed']).lower()}")
    print(f"TRANSACTION_B2_AUTHORIZATION_CONSUMED={str(info['authorization_consumed']).lower()}")
    print(f"TRANSACTION_B2_AUTHORIZATION_ID_SHA256={info['authorization_id_sha256']}")
    print(f"TRANSACTION_B2_ACCEPTANCE_ATTEMPTS={info['acceptance_attempts']}")
    print(
        "TRANSACTION_B2_ACCEPTANCE_VERDICTS="
        + json.dumps(info["acceptance_verdicts"], sort_keys=True)
    )
    print(
        "TRANSACTION_B2_ACCEPTANCE_RECEIPT_PRESENT="
        + str(info["acceptance_receipt_present"]).lower()
    )
    print(
        "TRANSACTION_B2_ACCEPTANCE_RETRY_AFTER_UNIX="
        + json.dumps(info["acceptance_retry_after_unix"])
    )
    print(
        "USB_CAPACITY_EVENT_OPERATIONS="
        + json.dumps(info["usb_capacity_event_operations"])
    )
    print(
        "USB_CAPACITY_EVENTS="
        + json.dumps(info["usb_capacity_events"], sort_keys=True)
    )
    print(f"BOUND_USB_TX_A_PRESERVED={str(info['tx_a_usb_preserved']).lower()}")
    print(f"BOUND_USB_TX_B1_PRESERVED={str(info['tx_b1_usb_preserved']).lower()}")
    print(f"BOUND_USB_TX_B2_PRESERVED={str(info['tx_b2_usb_preserved']).lower()}")
    print(f"USB_AVAILABLE_BYTES_AFTER={info['usb_available_bytes_after']}")
    print(f"ROOT_AVAILABLE_BYTES_AFTER={info['root_available_bytes_after']}")
    print("BOOT_GUARD_CHECK_APPLICATION_START=PASS")

    if info["status"] == "COMMITTED" and info["phase"] == "U13A_COMMITTED":
        print(f"POST_COMMIT_LAUNCH_SHA256={info['post_commit_launch_sha256']}")
        print(f"HA_RUNNING_REF={info['ha_running_ref']}")
        print(f"HA_RUNNING_ID={info['ha_running_id']}")
        print(f"HA_PORTABLE_IDENTITY_VERDICT={info['ha_portable_identity_verdict']}")
        print(f"OTA_INSTALLED_VERSION={info['ota_installed_version']}")
        print(f"OLD_2026_10_0_IMAGE_PRESENT={str(info['old_2026_10_0_image_present']).lower()}")
        print(f"PROTECTED_DATA_BASELINE_COMPARE={info['protected_data_baseline_compare']}")
        print(
            "PROTECTED_DATA_FRESH_SAMPLE_SHA256="
            + info["protected_data_fresh_sample_sha256"]
        )
        print(f"MANAGER_BROKER_HA_SELF_TEST={info['monitoring_self_test']}")
        print(
            "MANAGER_BROKER_HA_SELF_TEST_SHA256="
            + info["monitoring_self_test_sha256"]
        )
        print(f"LISTENERS={json.dumps(info['listeners'], sort_keys=True)}")
        print("INSTALL_AUTHORITY_REPLAY=false")
        print("BROKER_OTA=false")
        print("HOST_REBOOT=false")
        print("R8V13_10_AUTO_ADVANCE=false")
        print("RESULT=R8V13_09_TX_B_ATTEMPT02_U13A_COMMITTED_PASS")
        return 0

    print("INSTALL_AUTHORITY_REPLAY=false")
    print("RESULT=R8V13_09_TX_B_ATTEMPT02_U13B_ROLLED_BACK")
    return 3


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


def run_local_driver(repo: Path) -> int:
    if os.environ.get(APPROVAL_ENV) != "YES":
        raise GateError(f"explicit_approval_required:{APPROVAL_ENV}=YES")
    ssh_target = os.environ.get(SSH_TARGET_ENV, "").strip()
    if not ssh_target:
        raise GateError(f"ssh_target_required:{SSH_TARGET_ENV}")
    require_authorized_repo(repo)
    print(f"LOCAL_TX_B2_ID={EXPECTED_TX_B2_ID}")
    print(f"LOCAL_AUTHORIZATION_ID={AUTHORIZATION_ID}", flush=True)

    existing_ctl = os.environ.get(SSH_CONTROL_PATH_ENV, "").strip()
    own_master = not bool(existing_ctl)
    ctl_path = (
        existing_ctl
        if existing_ctl
        else f"/tmp/n3w-r8v13-09-a2-inst-{os.getpid()}.ctl"
    )
    ssh_opts = _ssh_opts_with_control(ctl_path)
    script_bytes = Path(__file__).read_bytes()
    try:
        if own_master:
            subprocess.run(
                ("ssh", *SSH_OPTIONS, "-MNf", "-S", ctl_path, ssh_target),
                check=True,
                timeout=120,
            )
        command = ("ssh", *ssh_opts, ssh_target, "/usr/bin/python3 - --remote-install")
        sys.stdout.flush()
        result = subprocess.run(command, input=script_bytes, check=False, timeout=4200)
        return result.returncode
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
    parser = argparse.ArgumentParser(
        description=(
            "R8V13-09 controlled fresh transaction B Attempt 02 INSTALL-to-terminal "
            "(U4 -> U13A/U13B via product systemd owner)"
        )
    )
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path(__file__).resolve().parents[4]
        if len(Path(__file__).resolve().parents) >= 5
        else Path.cwd(),
    )
    parser.add_argument("--remote-install", action="store_true")
    parser.add_argument("--config-b64", default="")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.remote_install:
            if args.config_b64:
                base64.urlsafe_b64decode(args.config_b64.encode("ascii"))
            return run_remote_install()
        return run_local_driver(args.repo)
    except GateError as error:
        print(f"GATE_STOP={error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
