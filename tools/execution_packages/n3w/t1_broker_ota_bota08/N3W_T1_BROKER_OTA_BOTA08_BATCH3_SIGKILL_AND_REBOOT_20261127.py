#!/usr/bin/env python3
"""Controlled BOTA-08 Batch 3 live executor for spare T1 Broker OTA V1.3.

Requires explicit user authorization for spare T1 writes, SIGKILL, and real
host systemctl reboot. Uses the live installed
/opt/n3w-t1-core-updater/ha-recovery.pyz (6d49417e...) with zero product code
mutation.

Physical acceptance matrix executed sequentially on spare T1 (starting from
healthy BOTA-08 Batch 2 state on local/n3w-mosquitto:2.1.4-5d96ab48):
  Phase A (pre-reboot #1):
    1. B5 stopped-Broker SIGKILL -> unmodified host `--resume-pending` recovers
       autonomously to B10B_ROLLED_BACK (broker_pre_cutover_interrupted) with
       healthy 2.1.4-5d96ab48 Broker + Services and 0 orphan volumes.
    2. B9 DATA_RESTORE PUBLISHED secondary SIGKILL -> real canary + DynSec drift
       triggers B9 -> child killed via SIGKILL immediately after durable
       PUBLISHED write (after renameat2 swap, before staging dir cleanup) ->
       unmodified `--resume-pending` resumes with duplicate_overwrite_skipped=True,
       identical live inode == published_inode, leftover staging dir cleaned,
       canary eliminated, healthy 2.1.4-5d96ab48.
    3. B7_STARTING_TARGET SIGKILL + canary injection -> real host `systemctl reboot`.
  Phase B (post-reboot #1 -> pre-reboot #2):
    3 (cont.). Verify kernel boot_id changed -> wait for host-autonomous boot
       recovery (boot-guard blocks blind Broker/Services start;
       n3w-t1-ha-recovery-startup.service / retry.timer autonomously converges
       B7 -> B10B_ROLLED_BACK, broker_target_start_interrupted, canary eliminated,
       ext4 renameat2 inode swapped, healthy 2.1.4-5d96ab48).
    4 (setup). Execute clean symmetric 2.1.4 -> 2.1.2 (B10A_COMMITTED) and
       clean frozen-manifest 2.1.2 -> 2.1.4 (B10A_COMMITTED) -> record exact
       B10A_COMMITTED broker-upgrade.json SHA256 -> real host `systemctl reboot`.
  Phase C (post-reboot #2):
    4 (cont.). Verify kernel boot_id changed a 2nd time -> prove B10A_COMMITTED
       broker-upgrade.json is byte-identical across real reboot (zero replay),
       Broker healthy on 2.1.4-5d96ab48 (dynamic), HA HTTP 401, MQTT auth true,
       0 Docker volumes, all 3 systemd guards open, DynSec & HA tx unchanged.

Local Mac driver uses Python 3.9+ stdlib only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SSH_TARGET_ENV = "N3W_T1_SSH_TARGET"
SSH_CONTROL_PATH_ENV = "N3W_T1_SSH_CONTROL_PATH"
ALLOWED_REPO_SLUG = "chrenguo-stack/HomeAssistant_Anti"

EXPECTED_HOST_ED25519_FINGERPRINT = (
    "SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE"
)
EXPECTED_LIVE_PYZ_SHA256 = (
    "6d49417ee2917cfc17c85ef3032e1ae4dfbd17e2d95751bead970bb4fca94686"
)
EXPECTED_HA_TX_FILE_SHA256 = (
    "f99faf6ddf1858649ed52cb5b9a940a691001487fe4b56681cd5b02daa2ba2ba"
)
EXPECTED_DYNSEC_FILE_SHA256 = (
    "b319d0027f67b9d5cf4c06fc4aed3eec45df6a1e11f286f724027cedcfa889cb"
)
EXPECTED_DYNSEC_SEMANTIC_SHA256 = (
    "38c3c8d2b7bb0b5e5754573978a5ff34336c9b698708c4110310589ac325f853"
)
EXPECTED_TAR_214_SHA256 = (
    "e20fd5e3abbc9715d82a8f5d3821e746d71ef1b530e3b146053423e8bb133a8c"
)
COMPAT_REVIEW_SHA256 = (
    "bdfb41cf68a759b474436e84ff8940ec7844e094222a099c1edf9191b3a5998d"
)

BROKER_214_REF = "local/n3w-mosquitto:2.1.4-5d96ab48"
BROKER_212_REF = "local/n3w-mosquitto:2.1.2-3184566d"

PHASE_B3 = "B3_READY_TO_INSTALL"
PHASE_B5 = "B5_BROKER_QUIESCED_DATA_BACKUP"
PHASE_B7 = "B7_TARGET_STARTED"
PHASE_B9 = "B9_ROLLING_BACK"
PHASE_B10A = "B10A_COMMITTED"
PHASE_B10B = "B10B_ROLLED_BACK"

CANARY_B9_FILE = ".bota08_batch3_b9_canary"
CANARY_B9_ROLE = "bota08-batch3-b9-canary-role"
CANARY_B7_FILE = ".bota08_batch3_b7_reboot_canary"

DEFAULT_AUTH_PREFIX = "N3W_T1_CORE_UPDATER_BOTA08_BATCH3"
REQUIRED_CONFIRMATION = "T1_CORE_UPDATER_APPLY"
AUTH_ID_RE = re.compile(r"^N3W_T1_CORE_UPDATER_[A-Za-z0-9_-]{1,140}$")

STAGING_DIR = Path("/var/lib/n3w-t1-core-updater/bota08-staging")
REMOTE_RUNNER_PATH = STAGING_DIR / "batch3_runner.py"
PHASE_A_REPORT_PATH = STAGING_DIR / "batch3-phase-a.json"
PHASE_B_REPORT_PATH = STAGING_DIR / "batch3-phase-b.json"

LIVE_PYZ = Path("/opt/n3w-t1-core-updater/ha-recovery.pyz")
UPDATER_STATE_ROOT = Path("/var/lib/n3w-t1-core-updater")
BROKER_DATA_DIR = Path("/var/lib/n3wfc4-broker")
HOST_ED25519_PUB = Path("/etc/ssh/ssh_host_ed25519_key.pub")
BOOT_ID_PATH = Path("/proc/sys/kernel/random/boot_id")
START_TOKEN_PATH = Path("/run/n3w-t1-core-updater/allow-broker-start.token")

RECOVERY_STARTUP_UNIT = "n3w-t1-ha-recovery-startup.service"
RECOVERY_RETRY_UNIT = "n3w-t1-ha-recovery-retry.service"
RECOVERY_RETRY_TIMER = "n3w-t1-ha-recovery-retry.timer"
BROKER_ACT_UNIT = "n3wfc4-broker-activation.service"
SERVICES_ACT_UNIT = "n3wfc4-services-activation.service"

SSH_BASE_OPTIONS = (
    "-o",
    "StrictHostKeyChecking=yes",
    "-o",
    "ConnectTimeout=15",
)


class GateError(RuntimeError):
    """Fail-closed gate error."""


@dataclass(frozen=True)
class RemotePaths:
    staging_dir: Path = STAGING_DIR
    live_pyz: Path = LIVE_PYZ
    state_root: Path = UPDATER_STATE_ROOT
    broker_data_dir: Path = BROKER_DATA_DIR
    host_ed25519_pub: Path = HOST_ED25519_PUB
    boot_id_path: Path = BOOT_ID_PATH
    start_token_path: Path = START_TOKEN_PATH


def _log(msg: str) -> None:
    print(f"[BOTA08-B3] {msg}", file=sys.stderr, flush=True)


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
    input_bytes: bytes | None = None,
) -> subprocess.CompletedProcess[bytes]:
    result = subprocess.run(
        argv,
        input=input_bytes,
        stdin=subprocess.DEVNULL if input_bytes is None else None,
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


def _extract_host_from_ssh_target(ssh_target: str) -> str:
    target = ssh_target.strip()
    if "@" in target:
        target = target.split("@", 1)[1]
    if target.startswith("[") and target.endswith("]"):
        target = target[1:-1]
    if not target:
        raise GateError("ssh_target_host_invalid")
    return target


def _verify_host_fingerprint(pub_path: Path) -> str:
    if not pub_path.is_file():
        raise GateError("host_ed25519_pub_missing")
    tokens = (
        run_cmd(("ssh-keygen", "-lf", str(pub_path)), timeout=30)
        .stdout.decode("utf-8", "replace")
        .strip()
        .split()
    )
    if len(tokens) < 2 or tokens[1] != EXPECTED_HOST_ED25519_FINGERPRINT:
        raise GateError("host_ed25519_fingerprint_drift")
    return tokens[1]


def _read_boot_id(boot_id_path: Path) -> str:
    if not boot_id_path.is_file():
        raise GateError("boot_id_missing")
    return boot_id_path.read_text(encoding="utf-8").strip()


def _check_guards(live_pyz: Path) -> dict[str, int]:
    results: dict[str, int] = {}
    for flag in (
        "--check-broker-start",
        "--check-broker-cert-lifecycle",
        "--check-application-start",
    ):
        proc = run_cmd(
            ("/usr/bin/python3", "-I", str(live_pyz), flag),
            check=False,
            timeout=30,
        )
        results[flag] = proc.returncode
    return results


def _capture_live_baseline(
    host: Any, policy: Any, baseline_cls: Any, a1_sha: str
) -> tuple[dict[str, Any], Any]:
    snap = host.inspect_v2()
    pol = policy.capture()
    baseline = baseline_cls(
        stack_images=snap["image_bindings"],
        image_binding_modes=snap["image_binding_modes"],
        platforms={
            name: snap["runtime"][name]["platform"]
            for name in ("manager", "homeassistant", "broker")
        },
        runtime_contract_sha256={
            name: snap["runtime"][name]["runtime_contract_sha256"]
            for name in ("manager", "homeassistant", "broker")
        },
        a1_hard_authority=policy.hard_authority(pol),
        a1_classification_sha256=a1_sha,
    )
    return snap, baseline


def _build_212_target(
    *, tar_sha256: str, target_cls: Any, a1_sha: str
) -> Any:
    doc = {
        "schema": "gh.n3w-t1-core-updater-target/2",
        "component": "broker",
        "mutation_profile": "IMAGE_ONLY_V1",
        "target_image_ref": BROKER_212_REF,
        "target_platform": "linux/arm64",
        "target_archive_sha256": tar_sha256,
        "artifact_identity": {
            "artifact_id": 2026112703,
            "artifact_digest_sha256": tar_sha256,
            "artifact_name": "n3w-t1-broker-2.1.2-arm64-3184566d-batch3",
        },
        "expected_predecessor_image_ref": BROKER_214_REF,
        "rollback_compatible": True,
        "compatibility_evidence": {
            "schema": "gh.n3w-t1-core-updater-compatibility/1",
            "mutation_profile": "IMAGE_ONLY_V1",
            "peer_contracts_compatible": True,
            "persistent_schema_compatible": True,
            "review_evidence_sha256": COMPAT_REVIEW_SHA256,
        },
        "a1_classification_sha256": a1_sha,
    }
    return target_cls.from_document(doc)


def _import_live_updater(live_pyz: Path) -> dict[str, Any]:
    if str(live_pyz) not in sys.path:
        sys.path.insert(0, str(live_pyz))
    from n3w_t1_core_updater_a1_policy import LocalA1Policy
    from n3w_t1_core_updater_broker import BrokerOtaEngine
    from n3w_t1_core_updater_broker_backup import parse_dynsec_summary
    from n3w_t1_core_updater_broker_state import BrokerStateStore
    from n3w_t1_core_updater_host import LocalHost
    from n3w_t1_core_updater_v2_common import (
        A1_CLASSIFICATION_SHA256,
        ComponentTarget,
        UpgradeBaseline,
    )

    return {
        "LocalA1Policy": LocalA1Policy,
        "BrokerOtaEngine": BrokerOtaEngine,
        "parse_dynsec_summary": parse_dynsec_summary,
        "BrokerStateStore": BrokerStateStore,
        "LocalHost": LocalHost,
        "A1_CLASSIFICATION_SHA256": A1_CLASSIFICATION_SHA256,
        "ComponentTarget": ComponentTarget,
        "UpgradeBaseline": UpgradeBaseline,
    }


def _verify_common_remote_preconditions(
    *,
    auth_prefix: str,
    confirmation: str,
    paths: RemotePaths,
    require_root: bool,
) -> tuple[str, str]:
    if require_root and os.geteuid() != 0:
        raise GateError("root_required")
    if confirmation != REQUIRED_CONFIRMATION:
        raise GateError("confirmation_invalid")
    if AUTH_ID_RE.fullmatch(auth_prefix) is None:
        raise GateError("authorization_prefix_invalid")
    fingerprint = _verify_host_fingerprint(paths.host_ed25519_pub)
    live_pyz_sha = sha256_file(paths.live_pyz)
    if live_pyz_sha != EXPECTED_LIVE_PYZ_SHA256:
        raise GateError(f"live_pyz_mismatch:{live_pyz_sha}")
    ha_tx_path = paths.state_root / "homeassistant-usb-upgrade.json"
    if sha256_file(ha_tx_path) != EXPECTED_HA_TX_FILE_SHA256:
        raise GateError("ha_tx_prestate_drift")
    return fingerprint, live_pyz_sha


# ---------------------------------------------------------------------------
# Remote child workers (deliberately terminated via real os.kill(SIGKILL))
# ---------------------------------------------------------------------------


def run_remote_child_kill(
    *,
    mode: str,
    auth_id: str,
    confirmation: str,
    tar_212_path: Path,
    paths: RemotePaths = RemotePaths(),
) -> int:
    mod = _import_live_updater(paths.live_pyz)
    LocalHost = mod["LocalHost"]
    BrokerOtaEngine = mod["BrokerOtaEngine"]
    BrokerStateStore = mod["BrokerStateStore"]
    LocalA1Policy = mod["LocalA1Policy"]
    ComponentTarget = mod["ComponentTarget"]
    UpgradeBaseline = mod["UpgradeBaseline"]
    a1_sha = mod["A1_CLASSIFICATION_SHA256"]

    tar_sha = sha256_file(tar_212_path)
    target = _build_212_target(
        tar_sha256=tar_sha, target_cls=ComponentTarget, a1_sha=a1_sha
    )
    policy = LocalA1Policy()
    dynsec_path = paths.broker_data_dir / "dynamic-security.json"

    if mode == "b5_sigkill":
        class _KillAfterB5Host(LocalHost):
            def rewrite_component_image(
                self, component: str, expected_old: str, new_image: str
            ) -> None:
                if component == "broker":
                    # B5 backup + broker_tx(phase=B5_BACKUP_BROKER_DATA) are already fsynced!
                    os.kill(os.getpid(), signal.SIGKILL)
                super().rewrite_component_image(component, expected_old, new_image)

        host = _KillAfterB5Host()
        store = BrokerStateStore(paths.state_root)
        engine = BrokerOtaEngine(host=host, store=store, policy=policy)
        _, baseline = _capture_live_baseline(host, policy, UpgradeBaseline, a1_sha)
        prep = engine.prepare(target, baseline, tar_212_path)
        if prep.get("phase") != "B3_READY_TO_INSTALL":
            raise GateError(f"child_b5_prepare_failed:{prep}")
        engine.install(authorization_id=auth_id, confirmation=confirmation)
        raise GateError("child_b5_sigkill_did_not_fire")

    if mode == "b9_published_sigkill":
        injected = {"done": False}

        class _InjectCanaryHost(LocalHost):
            def activate_component(self, component: str) -> None:
                super().activate_component(component)
                if (
                    component == "broker"
                    and not injected["done"]
                    and self.component_binding_v2("broker") == BROKER_212_REF
                ):
                    injected["done"] = True
                    canary = paths.broker_data_dir / CANARY_B9_FILE
                    canary.write_text("bota08-batch3-b9-canary\n", encoding="utf-8")
                    os.chown(canary, 1883, 1883)
                    os.chmod(canary, 0o600)
                    doc = json.loads(dynsec_path.read_text(encoding="utf-8"))
                    doc["roles"].append({"rolename": CANARY_B9_ROLE, "acls": []})
                    dynsec_path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
                    os.chown(dynsec_path, 1883, 1883)
                    os.chmod(dynsec_path, 0o600)

        class _KillAfterPublishedStore(BrokerStateStore):
            def write(self, document: dict[str, Any]) -> dict[str, Any]:
                written = super().write(document)
                restore = written.get("broker_data_restore")
                if isinstance(restore, dict) and restore.get("step") == "PUBLISHED":
                    # broker-upgrade.json with step=PUBLISHED is now durably fsynced;
                    # kill BEFORE restore_broker_backup() cleans staged_dir!
                    os.kill(os.getpid(), signal.SIGKILL)
                return written

        host = _InjectCanaryHost()
        store = _KillAfterPublishedStore(paths.state_root)
        engine = BrokerOtaEngine(host=host, store=store, policy=policy)
        _, baseline = _capture_live_baseline(host, policy, UpgradeBaseline, a1_sha)
        prep = engine.prepare(target, baseline, tar_212_path)
        if prep.get("phase") != "B3_READY_TO_INSTALL":
            raise GateError(f"child_b9_prepare_failed:{prep}")
        engine.install(authorization_id=auth_id, confirmation=confirmation)
        raise GateError("child_b9_sigkill_did_not_fire")

    if mode == "b7_sigkill":
        class _KillAtB7Host(LocalHost):
            def activate_component(self, component: str) -> None:
                if component == "broker" and self.component_binding_v2("broker") == BROKER_212_REF:
                    # B7_STARTING_TARGET + target_writes_possible=True + GH_BROKER_IMAGE=2.1.2
                    # are already persisted; drop canary file then SIGKILL before starting target!
                    canary = paths.broker_data_dir / CANARY_B7_FILE
                    canary.write_text("bota08-batch3-b7-reboot-canary\n", encoding="utf-8")
                    os.chown(canary, 1883, 1883)
                    os.chmod(canary, 0o600)
                    os.kill(os.getpid(), signal.SIGKILL)
                super().activate_component(component)

        host = _KillAtB7Host()
        store = BrokerStateStore(paths.state_root)
        engine = BrokerOtaEngine(host=host, store=store, policy=policy)
        _, baseline = _capture_live_baseline(host, policy, UpgradeBaseline, a1_sha)
        prep = engine.prepare(target, baseline, tar_212_path)
        if prep.get("phase") != "B3_READY_TO_INSTALL":
            raise GateError(f"child_b7_prepare_failed:{prep}")
        engine.install(authorization_id=auth_id, confirmation=confirmation)
        raise GateError("child_b7_sigkill_did_not_fire")

    raise GateError(f"unknown_child_mode:{mode}")


# ---------------------------------------------------------------------------
# Phase A: Test 1 (B5 SIGKILL) + Test 2 (B9 PUBLISHED SIGKILL) + Test 3 setup
# ---------------------------------------------------------------------------


def run_remote_phase_a(
    *,
    auth_prefix: str,
    confirmation: str,
    paths: RemotePaths = RemotePaths(),
    require_root: bool = True,
) -> int:
    fingerprint, live_pyz_sha = _verify_common_remote_preconditions(
        auth_prefix=auth_prefix,
        confirmation=confirmation,
        paths=paths,
        require_root=require_root,
    )
    broker_tx_path = paths.state_root / "broker-upgrade.json"
    if not broker_tx_path.is_file():
        raise GateError("broker_tx_missing")
    t_pre = time.monotonic()
    while True:
        pre_tx = json.loads(broker_tx_path.read_text(encoding="utf-8"))
        if (
            pre_tx.get("status") in {"COMMITTED", "ROLLED_BACK"}
            and pre_tx.get("recovery_required") is False
        ):
            break
        if time.monotonic() - t_pre > 180:
            raise GateError(f"pre_batch3_tx_non_terminal:{pre_tx.get('phase')}")
        _log(f"Phase A preflight: waiting for prior recovery ({pre_tx.get('phase')}) to converge...")
        time.sleep(3)

    dynsec_path = paths.broker_data_dir / "dynamic-security.json"
    if sha256_file(dynsec_path) != EXPECTED_DYNSEC_FILE_SHA256:
        raise GateError("pre_batch3_dynsec_drift")

    tar_214 = paths.staging_dir / "broker-2.1.4-arm64.tar"
    manifest_214 = paths.staging_dir / "broker-2.1.4.json"
    if not manifest_214.is_file() or not tar_214.is_file():
        raise GateError("staged_214_artifacts_missing")
    if sha256_file(tar_214) != EXPECTED_TAR_214_SHA256:
        raise GateError("staged_214_tar_sha256_drift")

    tar_212 = paths.staging_dir / "broker-2.1.2-arm64.tar"
    if not tar_212.is_file():
        run_cmd(("docker", "save", "-o", str(tar_212), BROKER_212_REF), timeout=120)

    mod = _import_live_updater(paths.live_pyz)
    real_host = mod["LocalHost"]()
    parse_dynsec_summary = mod["parse_dynsec_summary"]

    real_host.wait_services(timeout=180)
    pre_snap = real_host.inspect_v2()
    if pre_snap["image_bindings"]["broker"] != BROKER_214_REF:
        raise GateError(f"pre_batch3_broker_drift:{pre_snap['image_bindings']['broker']}")

    boot_id_a = _read_boot_id(paths.boot_id_path)
    runner_path = Path(__file__).resolve()
    if not runner_path.is_file():
        raise GateError("runner_must_be_regular_file")

    # Temporarily pause the 30s retry timer (do NOT disable it!) so we can cleanly
    # inspect exact SIGKILL mid-transaction states and ensure B7 is still active
    # when real `systemctl reboot` runs.
    run_cmd(("systemctl", "stop", RECOVERY_RETRY_TIMER), timeout=30)
    reboot_scheduled = False
    try:
        # ------------------------------------------------------------------
        # TEST 1: B5 stopped-Broker SIGKILL -> unmodified --resume-pending
        # ------------------------------------------------------------------
        _log("Phase A / Test 1: running B5 stopped-Broker SIGKILL...")
        t1_t0 = time.monotonic()
        child1 = run_cmd(
            (
                sys.executable,
                str(runner_path),
                "--remote-child-kill",
                "b5_sigkill",
                "--auth-id",
                f"{auth_prefix}_B5_SIGKILL_20261127",
                "--confirmation",
                confirmation,
            ),
            check=False,
            timeout=300,
        )
        if child1.returncode != -signal.SIGKILL:
            raise GateError(
                f"test1_b5_expected_sigkill_got:{child1.returncode}:"
                f"{(child1.stderr or child1.stdout).decode('utf-8', 'replace')[:200]}"
            )
        tx1_mid = json.loads(broker_tx_path.read_text(encoding="utf-8"))
        guards1_mid = _check_guards(paths.live_pyz)
        if (
            tx1_mid.get("phase") != PHASE_B5
            or tx1_mid.get("recovery_required") is not True
            or tx1_mid.get("target_writes_possible") is not False
            or any(code == 0 for code in guards1_mid.values())
        ):
            raise GateError(
                f"test1_b5_mid_state_invalid:phase={tx1_mid.get('phase')}:guards={guards1_mid}"
            )

        _log("Phase A / Test 1: SIGKILL confirmed at B5; invoking real --resume-pending...")
        res1 = run_cmd(
            ("/usr/bin/python3", "-I", str(paths.live_pyz), "--resume-pending"),
            timeout=600,
        )
        tx1_post = json.loads(broker_tx_path.read_text(encoding="utf-8"))
        tx1_sha = sha256_file(broker_tx_path)
        guards1_post = _check_guards(paths.live_pyz)
        snap1_post = real_host.inspect_v2()
        if (
            tx1_post.get("phase") != "B10B_ROLLED_BACK"
            or tx1_post.get("status") != "ROLLED_BACK"
            or tx1_post.get("recovery_required") is not False
            or tx1_post.get("failure_code") != "broker_pre_cutover_interrupted"
            or snap1_post["runtime"]["broker"]["image_ref"] != BROKER_214_REF
            or list(real_host.docker_volume_names()) != []
            or any(code != 0 for code in guards1_post.values())
            or sha256_file(dynsec_path) != EXPECTED_DYNSEC_FILE_SHA256
        ):
            raise GateError(f"test1_b5_resume_failed:{tx1_post}")

        test1_evidence = {
            "tx_id": tx1_post["transaction_id_sha256"],
            "tx_file_sha256": tx1_sha,
            "child_exit_code": child1.returncode,
            "mid_phase": tx1_mid["phase"],
            "mid_guards": guards1_mid,
            "resume_stdout": res1.stdout.decode("utf-8", "replace").strip(),
            "post_phase": tx1_post["phase"],
            "post_status": tx1_post["status"],
            "failure_code": tx1_post["failure_code"],
            "post_guards": guards1_post,
            "post_broker_image_ref": snap1_post["runtime"]["broker"]["image_ref"],
            "elapsed_seconds": round(time.monotonic() - t1_t0, 2),
            "pass": True,
        }
        _log(f"Phase A / Test 1 PASS (tx={test1_evidence['tx_id'][:12]}...)")

        # ------------------------------------------------------------------
        # TEST 2: B9 DATA_RESTORE PUBLISHED secondary SIGKILL -> idempotent resume
        # ------------------------------------------------------------------
        _log("Phase A / Test 2: running B9 DATA_RESTORE PUBLISHED secondary SIGKILL...")
        t2_t0 = time.monotonic()
        pre_b9_inode = paths.broker_data_dir.stat().st_ino
        child2 = run_cmd(
            (
                sys.executable,
                str(runner_path),
                "--remote-child-kill",
                "b9_published_sigkill",
                "--auth-id",
                f"{auth_prefix}_B9_PUB_SIGKILL_20261127",
                "--confirmation",
                confirmation,
            ),
            check=False,
            timeout=600,
        )
        if child2.returncode != -signal.SIGKILL:
            raise GateError(
                f"test2_b9_expected_sigkill_got:{child2.returncode}:"
                f"{(child2.stderr or child2.stdout).decode('utf-8', 'replace')[:200]}"
            )
        tx2_mid = json.loads(broker_tx_path.read_text(encoding="utf-8"))
        restore_mid = tx2_mid.get("broker_data_restore") or {}
        staged_dir_2 = (
            paths.broker_data_dir.parent
            / f".{paths.broker_data_dir.name}.restore.{tx2_mid['transaction_id_sha256'][:16]}"
        )
        mid_b9_inode = paths.broker_data_dir.stat().st_ino
        guards2_mid = _check_guards(paths.live_pyz)
        if (
            tx2_mid.get("phase") != "B9_ROLLING_BACK"
            or tx2_mid.get("recovery_required") is not True
            or restore_mid.get("step") != "PUBLISHED"
            or restore_mid.get("published_inode") != mid_b9_inode
            or mid_b9_inode == pre_b9_inode
            or not staged_dir_2.is_dir()
            or any(code == 0 for code in guards2_mid.values())
        ):
            raise GateError(
                f"test2_b9_mid_state_invalid:restore={restore_mid}:staged={staged_dir_2.exists()}:guards={guards2_mid}"
            )

        _log("Phase A / Test 2: SIGKILL confirmed at B9 PUBLISHED; invoking real --resume-pending...")
        res2 = run_cmd(
            ("/usr/bin/python3", "-I", str(paths.live_pyz), "--resume-pending"),
            timeout=600,
        )
        tx2_post = json.loads(broker_tx_path.read_text(encoding="utf-8"))
        tx2_sha = sha256_file(broker_tx_path)
        restore_post = tx2_post.get("broker_data_restore") or {}
        post_b9_inode = paths.broker_data_dir.stat().st_ino
        guards2_post = _check_guards(paths.live_pyz)
        snap2_post = real_host.inspect_v2()
        dynsec2_summary = parse_dynsec_summary(dynsec_path)
        if (
            tx2_post.get("phase") != "B10B_ROLLED_BACK"
            or tx2_post.get("status") != "ROLLED_BACK"
            or tx2_post.get("recovery_required") is not False
            or restore_post.get("step") != "CLEANED"
            or restore_post.get("duplicate_overwrite_skipped") is not True
            or post_b9_inode != mid_b9_inode
            or staged_dir_2.exists()
            or (paths.broker_data_dir / CANARY_B9_FILE).exists()
            or CANARY_B9_ROLE in dynsec2_summary["role_names"]
            or sha256_file(dynsec_path) != EXPECTED_DYNSEC_FILE_SHA256
            or snap2_post["runtime"]["broker"]["image_ref"] != BROKER_214_REF
            or list(real_host.docker_volume_names()) != []
            or any(code != 0 for code in guards2_post.values())
        ):
            raise GateError(
                f"test2_b9_resume_failed:restore={restore_post}:inodes={mid_b9_inode}->{post_b9_inode}"
            )

        test2_evidence = {
            "tx_id": tx2_post["transaction_id_sha256"],
            "tx_file_sha256": tx2_sha,
            "child_exit_code": child2.returncode,
            "pre_inode": pre_b9_inode,
            "published_inode": mid_b9_inode,
            "post_resume_inode": post_b9_inode,
            "inode_preserved_without_second_swap": post_b9_inode == mid_b9_inode,
            "leftover_staging_dir_existed_before_resume": True,
            "leftover_staging_dir_cleaned": not staged_dir_2.exists(),
            "duplicate_overwrite_skipped": restore_post.get("duplicate_overwrite_skipped"),
            "broker_data_restore": restore_post,
            "mid_guards": guards2_mid,
            "post_guards": guards2_post,
            "resume_stdout": res2.stdout.decode("utf-8", "replace").strip(),
            "elapsed_seconds": round(time.monotonic() - t2_t0, 2),
            "pass": True,
        }
        _log(f"Phase A / Test 2 PASS (tx={test2_evidence['tx_id'][:12]}..., duplicate_overwrite_skipped=True)")

        # ------------------------------------------------------------------
        # TEST 3 SETUP: B7_TARGET_STARTED SIGKILL + canary -> real reboot #1
        # ------------------------------------------------------------------
        _log("Phase A / Test 3 setup: triggering B7_TARGET_STARTED SIGKILL before real reboot #1...")
        pre_b7_inode = paths.broker_data_dir.stat().st_ino
        child3 = run_cmd(
            (
                sys.executable,
                str(runner_path),
                "--remote-child-kill",
                "b7_sigkill",
                "--auth-id",
                f"{auth_prefix}_B7_REBOOT_20261127",
                "--confirmation",
                confirmation,
            ),
            check=False,
            timeout=300,
        )
        if child3.returncode != -signal.SIGKILL:
            raise GateError(
                f"test3_b7_expected_sigkill_got:{child3.returncode}:"
                f"{(child3.stderr or child3.stdout).decode('utf-8', 'replace')[:200]}"
            )
        tx3_mid = json.loads(broker_tx_path.read_text(encoding="utf-8"))
        cert_guard_b7 = run_cmd(
            ("/usr/bin/python3", "-I", str(paths.live_pyz), "--check-broker-cert-lifecycle"),
            check=False,
            timeout=30,
        ).returncode
        if (
            tx3_mid.get("phase") != PHASE_B7
            or tx3_mid.get("recovery_required") is not True
            or tx3_mid.get("target_writes_possible") is not True
            or real_host.component_binding_v2("broker") != BROKER_212_REF
            or not (paths.broker_data_dir / CANARY_B7_FILE).is_file()
            or not paths.start_token_path.is_file()
            or cert_guard_b7 == 0
        ):
            raise GateError(
                f"test3_b7_mid_state_invalid:phase={tx3_mid.get('phase')}:"
                f"binding={real_host.component_binding_v2('broker')}:cert_guard={cert_guard_b7}"
            )

        phase_a_doc = {
            "host_ed25519_fingerprint": fingerprint,
            "live_pyz_sha256": live_pyz_sha,
            "boot_id_phase_a": boot_id_a,
            "test1_b5_sigkill": test1_evidence,
            "test2_b9_published_secondary_sigkill": test2_evidence,
            "test3_b7_pre_reboot": {
                "tx_id": tx3_mid["transaction_id_sha256"],
                "child_exit_code": child3.returncode,
                "mid_phase": tx3_mid["phase"],
                "binding_before_reboot": BROKER_212_REF,
                "canary_file_existed_before_reboot": True,
                "volatile_start_token_existed_before_reboot": True,
                "cert_lifecycle_guard_blocked_before_reboot": cert_guard_b7 != 0,
                "broker_dir_inode_before_reboot": pre_b7_inode,
            },
        }
        PHASE_A_REPORT_PATH.write_text(
            json.dumps(phase_a_doc, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        os.chmod(PHASE_A_REPORT_PATH, 0o600)
        os.sync()

        _log("Phase A complete; scheduling real host systemctl reboot #1 in 2s...")
        run_cmd(
            (
                "systemd-run",
                "--unit=n3w-bota08-b3-reboot1",
                "--on-active=2s",
                "/bin/systemctl",
                "reboot",
            ),
            timeout=30,
        )
        reboot_scheduled = True
        print("PHASE_A_REBOOT1_SCHEDULED=true", flush=True)
        return 0
    finally:
        if not reboot_scheduled:
            run_cmd(("systemctl", "start", RECOVERY_RETRY_TIMER), check=False, timeout=30)


# ---------------------------------------------------------------------------
# Phase B: Verify Reboot #1 B7 autonomous recovery + setup B10A + Reboot #2
# ---------------------------------------------------------------------------


def run_remote_phase_b(
    *,
    auth_prefix: str,
    confirmation: str,
    paths: RemotePaths = RemotePaths(),
    require_root: bool = True,
) -> int:
    _verify_common_remote_preconditions(
        auth_prefix=auth_prefix,
        confirmation=confirmation,
        paths=paths,
        require_root=require_root,
    )
    if not PHASE_A_REPORT_PATH.is_file():
        raise GateError("phase_a_report_missing")
    phase_a = json.loads(PHASE_A_REPORT_PATH.read_text(encoding="utf-8"))
    boot_id_b = _read_boot_id(paths.boot_id_path)
    if boot_id_b == phase_a["boot_id_phase_a"]:
        raise GateError("reboot1_boot_id_did_not_change")
    _log(f"Phase B: real kernel reboot #1 confirmed (boot_id={boot_id_b[:8]}...)")

    broker_tx_path = paths.state_root / "broker-upgrade.json"
    expected_b7_tx_id = phase_a["test3_b7_pre_reboot"]["tx_id"]

    # Wait PURELY AUTONOMOUSLY for systemd boot recovery units to finish B7 -> B10B_ROLLED_BACK
    # (or load Test 3's archived terminal transaction from history/ if resuming Phase B after 2.1.4->2.1.2).
    _log("Phase B: locating host-autonomous systemd boot recovery result for B7 -> B10B_ROLLED_BACK...")
    t_wait = time.monotonic()
    tx3_post: dict[str, Any] | None = None
    tx3_file_path: Path | None = None
    resumed_from_history = False

    def _find_archived_tx(tx_id: str) -> tuple[dict[str, Any], Path] | None:
        hist_dir = paths.state_root / "history"
        if not hist_dir.is_dir():
            return None
        for candidate in sorted(hist_dir.glob("*-broker-*.json"), reverse=True):
            try:
                cand_doc = json.loads(candidate.read_text(encoding="utf-8"))
            except Exception:
                continue
            if cand_doc.get("transaction_id_sha256") == tx_id:
                return cand_doc, candidate
        return None

    while time.monotonic() - t_wait < 480:
        if broker_tx_path.is_file():
            doc = json.loads(broker_tx_path.read_text(encoding="utf-8"))
            if (
                doc.get("transaction_id_sha256") == expected_b7_tx_id
                and doc.get("status") in {"COMMITTED", "ROLLED_BACK"}
                and doc.get("recovery_required") is False
            ):
                tx3_post = doc
                tx3_file_path = broker_tx_path
                break
        archived = _find_archived_tx(expected_b7_tx_id)
        if archived is not None:
            cand_doc, cand_path = archived
            if (
                cand_doc.get("status") in {"COMMITTED", "ROLLED_BACK"}
                and cand_doc.get("recovery_required") is False
            ):
                tx3_post = cand_doc
                tx3_file_path = cand_path
                resumed_from_history = True
                break
        time.sleep(3)
    if tx3_post is None or tx3_file_path is None:
        current = broker_tx_path.read_text(encoding="utf-8") if broker_tx_path.is_file() else "missing"
        raise GateError(f"test3_b7_autonomous_reboot_recovery_timeout:{current[:240]}")

    mod = _import_live_updater(paths.live_pyz)
    real_host = mod["LocalHost"]()
    policy = mod["LocalA1Policy"]()
    store = mod["BrokerStateStore"](paths.state_root)
    BrokerOtaEngine = mod["BrokerOtaEngine"]
    ComponentTarget = mod["ComponentTarget"]
    UpgradeBaseline = mod["UpgradeBaseline"]
    a1_sha = mod["A1_CLASSIFICATION_SHA256"]

    real_host.wait_services(timeout=180)
    snap3_post = real_host.inspect_v2()
    dynsec_path = paths.broker_data_dir / "dynamic-security.json"
    restore3 = tx3_post.get("broker_data_restore") or {}
    post_b7_inode = int(restore3.get("published_inode") or paths.broker_data_dir.stat().st_ino)
    pre_b7_inode = phase_a["test3_b7_pre_reboot"]["broker_dir_inode_before_reboot"]
    guards3_post = _check_guards(paths.live_pyz)
    retry_timer_active = (
        run_cmd(("systemctl", "is-active", RECOVERY_RETRY_TIMER), check=False, timeout=15)
        .stdout.decode("utf-8", "replace")
        .strip()
    )
    startup_enabled = (
        run_cmd(("systemctl", "is-enabled", RECOVERY_STARTUP_UNIT), check=False, timeout=15)
        .stdout.decode("utf-8", "replace")
        .strip()
    )
    journal_lines = (
        run_cmd(
            (
                "journalctl",
                "-b",
                "-u",
                BROKER_ACT_UNIT,
                "-u",
                SERVICES_ACT_UNIT,
                "-u",
                RECOVERY_STARTUP_UNIT,
                "-u",
                RECOVERY_RETRY_UNIT,
                "--no-pager",
                "-n",
                "80",
            ),
            check=False,
            timeout=30,
        )
        .stdout.decode("utf-8", "replace")
        .splitlines()
    )
    boot_guard_seen = any(
        ("Condition" in line or "Skipped" in line or "start condition failed" in line.lower())
        for line in journal_lines
    )
    recovery_service_seen = any(
        ("BROKER_ROLLED_BACK" in line or RECOVERY_STARTUP_UNIT in line or RECOVERY_RETRY_UNIT in line)
        for line in journal_lines
    )

    allowed_post_refs = {BROKER_214_REF, BROKER_212_REF} if resumed_from_history else {BROKER_214_REF}
    if (
        tx3_post.get("phase") != PHASE_B10B
        or tx3_post.get("status") != "ROLLED_BACK"
        or tx3_post.get("failure_code") != "broker_target_start_interrupted"
        or (paths.broker_data_dir / CANARY_B7_FILE).exists()
        or post_b7_inode == pre_b7_inode
        or sha256_file(dynsec_path) != EXPECTED_DYNSEC_FILE_SHA256
        or snap3_post["runtime"]["broker"]["image_ref"] not in allowed_post_refs
        or snap3_post["image_binding_modes"]["broker"] != "dynamic"
        or list(real_host.docker_volume_names()) != []
        or any(code != 0 for code in guards3_post.values())
        or retry_timer_active != "active"
        or startup_enabled != "enabled"
    ):
        raise GateError(
            f"test3_b7_post_reboot_verification_failed:tx={tx3_post}:inodes={pre_b7_inode}->{post_b7_inode}:"
            f"timer={retry_timer_active}:startup={startup_enabled}"
        )

    test3_evidence = {
        **phase_a["test3_b7_pre_reboot"],
        "boot_id_before_reboot": phase_a["boot_id_phase_a"],
        "boot_id_after_reboot": boot_id_b,
        "tx_file_sha256": sha256_file(tx3_file_path),
        "post_phase": tx3_post["phase"],
        "post_status": tx3_post["status"],
        "failure_code": tx3_post["failure_code"],
        "broker_data_restore": tx3_post.get("broker_data_restore"),
        "broker_dir_inode_after_reboot": post_b7_inode,
        "inode_swapped_via_renameat2": post_b7_inode != pre_b7_inode,
        "canary_file_eliminated": not (paths.broker_data_dir / CANARY_B7_FILE).exists(),
        "post_broker_image_ref": BROKER_214_REF,
        "post_guards": guards3_post,
        "retry_timer_active": retry_timer_active == "active",
        "startup_unit_enabled": startup_enabled == "enabled",
        "boot_guard_evidence_in_journal": boot_guard_seen,
        "recovery_unit_evidence_in_journal": recovery_service_seen,
        "journal_excerpt": journal_lines[-20:],
        "autonomous_convergence_wait_seconds": round(time.monotonic() - t_wait, 2),
        "pass": True,
    }
    _log(f"Phase B / Test 3 PASS (autonomous boot recovery converged B7 -> B10B_ROLLED_BACK, inode {pre_b7_inode}->{post_b7_inode})")

    # ------------------------------------------------------------------
    # TEST 4 SETUP: Clean 2.1.4 -> 2.1.2 (B10A) + 2.1.2 -> 2.1.4 (B10A)
    #               so broker-upgrade.json is a pristine B10A_COMMITTED on 2.1.4
    #               immediately before real reboot #2!
    # ------------------------------------------------------------------
    tar_212 = paths.staging_dir / "broker-2.1.2-arm64.tar"
    tar_214 = paths.staging_dir / "broker-2.1.4-arm64.tar"
    manifest_214 = paths.staging_dir / "broker-2.1.4.json"
    engine = BrokerOtaEngine(host=real_host, store=store, policy=policy)

    cur_tx = json.loads(broker_tx_path.read_text(encoding="utf-8"))
    if (
        snap3_post["runtime"]["broker"]["image_ref"] == BROKER_212_REF
        and cur_tx.get("phase") == PHASE_B10A
        and cur_tx.get("status") == "COMMITTED"
        and cur_tx.get("target_image") == BROKER_212_REF
    ):
        tx_down_id = cur_tx["transaction_id_sha256"]
        _log(f"Phase B / Test 4 setup: reusing already-committed 2.1.4 -> 2.1.2 B10A_COMMITTED (tx={tx_down_id[:12]}...)")
    else:
        _log("Phase B / Test 4 setup: running clean 2.1.4 -> 2.1.2 (B10A_COMMITTED)...")
        _, base_214 = _capture_live_baseline(real_host, policy, UpgradeBaseline, a1_sha)
        target_212 = _build_212_target(
            tar_sha256=sha256_file(tar_212), target_cls=ComponentTarget, a1_sha=a1_sha
        )
        prep_down = engine.prepare(target_212, base_214, tar_212)
        if prep_down.get("phase") != PHASE_B3:
            raise GateError(f"test4_downgrade_prepare_failed:{prep_down}")
        res_down = engine.install(
            authorization_id=f"{auth_prefix}_CLEAN_DOWN_212_20261127",
            confirmation=confirmation,
        )
        if res_down.get("phase") != PHASE_B10A or res_down.get("status") != "COMMITTED":
            raise GateError(f"test4_downgrade_commit_failed:{res_down}")
        tx_down_id = res_down["transaction_id_sha256"]
        _log(f"Phase B / Test 4 setup: 2.1.4 -> 2.1.2 B10A_COMMITTED PASS (tx={tx_down_id[:12]}...)")

    _log("Phase B / Test 4 setup: waiting for HA/Manager MQTT reconnect after B8 probe before 2.1.2 -> 2.1.4...")
    real_host.wait_services(timeout=180)
    _log("Phase B / Test 4 setup: running clean frozen-manifest 2.1.2 -> 2.1.4 (B10A_COMMITTED)...")
    _, base_212 = _capture_live_baseline(real_host, policy, UpgradeBaseline, a1_sha)
    target_214 = ComponentTarget.from_document(
        json.loads(manifest_214.read_text(encoding="utf-8"))
    )
    prep_up = engine.prepare(target_214, base_212, tar_214)
    if prep_up.get("phase") != PHASE_B3:
        raise GateError(f"test4_upgrade_prepare_failed:{prep_up}")
    res_up = engine.install(
        authorization_id=f"{auth_prefix}_CLEAN_UP_214_20261127",
        confirmation=confirmation,
    )
    if res_up.get("phase") != PHASE_B10A or res_up.get("status") != "COMMITTED":
        raise GateError(f"test4_upgrade_commit_failed:{res_up}")
    tx_up_sha = sha256_file(broker_tx_path)
    _log(f"Phase B / Test 4 setup: 2.1.2 -> 2.1.4 B10A_COMMITTED PASS (tx={res_up['transaction_id_sha256'][:12]}...)")

    phase_b_doc = {
        "boot_id_phase_b": boot_id_b,
        "test3_b7_real_reboot_autonomous_recovery": test3_evidence,
        "test4_pre_reboot_b10a": {
            "downgrade_214_to_212_tx_id": tx_down_id,
            "upgrade_212_to_214_tx_id": res_up["transaction_id_sha256"],
            "b10a_tx_file_sha256_before_reboot": tx_up_sha,
            "broker_dir_inode_before_reboot2": paths.broker_data_dir.stat().st_ino,
        },
    }
    PHASE_B_REPORT_PATH.write_text(
        json.dumps(phase_b_doc, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    os.chmod(PHASE_B_REPORT_PATH, 0o600)
    os.sync()

    _log("Phase B complete; scheduling real host systemctl reboot #2 in 2s...")
    run_cmd(
        (
            "systemd-run",
            "--unit=n3w-bota08-b3-reboot2",
            "--on-active=2s",
            "/bin/systemctl",
            "reboot",
        ),
        timeout=30,
    )
    print("PHASE_B_REBOOT2_SCHEDULED=true", flush=True)
    return 0


# ---------------------------------------------------------------------------
# Phase C: Verify Reboot #2 B10A_COMMITTED immutability & emit full report
# ---------------------------------------------------------------------------


def run_remote_phase_c(
    *,
    auth_prefix: str,
    confirmation: str,
    paths: RemotePaths = RemotePaths(),
    require_root: bool = True,
) -> int:
    _verify_common_remote_preconditions(
        auth_prefix=auth_prefix,
        confirmation=confirmation,
        paths=paths,
        require_root=require_root,
    )
    if not PHASE_A_REPORT_PATH.is_file() or not PHASE_B_REPORT_PATH.is_file():
        raise GateError("prior_phase_reports_missing")
    phase_a = json.loads(PHASE_A_REPORT_PATH.read_text(encoding="utf-8"))
    phase_b = json.loads(PHASE_B_REPORT_PATH.read_text(encoding="utf-8"))

    boot_id_c = _read_boot_id(paths.boot_id_path)
    if boot_id_c in {phase_a["boot_id_phase_a"], phase_b["boot_id_phase_b"]}:
        raise GateError("reboot2_boot_id_did_not_change")
    _log(f"Phase C: real kernel reboot #2 confirmed (boot_id={boot_id_c[:8]}...)")

    broker_tx_path = paths.state_root / "broker-upgrade.json"
    expected_b10a_sha = phase_b["test4_pre_reboot_b10a"]["b10a_tx_file_sha256_before_reboot"]
    post_b10a_sha = sha256_file(broker_tx_path)
    if post_b10a_sha != expected_b10a_sha:
        raise GateError(f"test4_b10a_mutated_across_reboot:{post_b10a_sha}")

    mod = _import_live_updater(paths.live_pyz)
    real_host = mod["LocalHost"]()
    parse_dynsec_summary = mod["parse_dynsec_summary"]

    _log("Phase C: waiting for native post-reboot Broker + Services readiness...")
    real_host.wait_services(timeout=180)
    snap_post = real_host.inspect_v2()

    # Verify explicit --resume-pending is a strict no-op on terminal B10A_COMMITTED
    noop = run_cmd(
        ("/usr/bin/python3", "-I", str(paths.live_pyz), "--resume-pending"),
        check=False,
        timeout=60,
    )
    if noop.returncode != 0 or sha256_file(broker_tx_path) != expected_b10a_sha:
        raise GateError("test4_terminal_non_replay_failed")

    guards_post = _check_guards(paths.live_pyz)
    dynsec_path = paths.broker_data_dir / "dynamic-security.json"
    post_dynsec_sha = sha256_file(dynsec_path)
    post_dynsec_summary = parse_dynsec_summary(dynsec_path)
    post_volumes = list(real_host.docker_volume_names())
    post_inode = paths.broker_data_dir.stat().st_ino
    ha_tx_after_sha = sha256_file(paths.state_root / "homeassistant-usb-upgrade.json")

    if (
        snap_post["runtime"]["broker"]["image_ref"] != BROKER_214_REF
        or snap_post["image_binding_modes"]["broker"] != "dynamic"
        or snap_post["homeassistant_http_status"] != 401
        or snap_post["mqtt_authenticated"] != {"homeassistant": True, "manager": True}
        or post_volumes != []
        or any(code != 0 for code in guards_post.values())
        or post_dynsec_sha != EXPECTED_DYNSEC_FILE_SHA256
        or post_dynsec_summary["semantic_sha256"] != EXPECTED_DYNSEC_SEMANTIC_SHA256
        or ha_tx_after_sha != EXPECTED_HA_TX_FILE_SHA256
        or post_inode != phase_b["test4_pre_reboot_b10a"]["broker_dir_inode_before_reboot2"]
    ):
        raise GateError(f"test4_post_reboot2_verification_failed:{snap_post}")

    report = {
        "schema": "gh.n3w-t1-broker-ota-bota08-batch3/1",
        "host_ed25519_fingerprint": phase_a["host_ed25519_fingerprint"],
        "live_pyz_sha256": phase_a["live_pyz_sha256"],
        "distinct_boot_ids": [
            phase_a["boot_id_phase_a"],
            phase_b["boot_id_phase_b"],
            boot_id_c,
        ],
        "test1_b5_sigkill": phase_a["test1_b5_sigkill"],
        "test2_b9_published_secondary_sigkill": phase_a["test2_b9_published_secondary_sigkill"],
        "test3_b7_real_reboot_autonomous_recovery": phase_b[
            "test3_b7_real_reboot_autonomous_recovery"
        ],
        "test4_post_b10a_real_reboot_immutability": {
            **phase_b["test4_pre_reboot_b10a"],
            "boot_id_after_reboot2": boot_id_c,
            "b10a_tx_file_sha256_after_reboot": post_b10a_sha,
            "b10a_tx_byte_identical_across_reboot": True,
            "broker_dir_inode_after_reboot2": post_inode,
            "terminal_non_replay_verified": True,
            "pass": True,
        },
        "post_batch3": {
            "broker_image_ref": snap_post["runtime"]["broker"]["image_ref"],
            "broker_image_id": snap_post["runtime"]["broker"]["image_id"],
            "broker_binding_mode": snap_post["image_binding_modes"]["broker"],
            "homeassistant_http_status": snap_post["homeassistant_http_status"],
            "mqtt_authenticated": snap_post["mqtt_authenticated"],
            "docker_volumes": post_volumes,
            "guards": guards_post,
            "post_dynsec_file_sha256": post_dynsec_sha,
            "post_dynsec_semantic_sha256": post_dynsec_summary["semantic_sha256"],
            "ha_tx_unchanged": True,
        },
        "result": "BOTA08_BATCH3_SIGKILL_AND_REBOOT_PASS",
    }
    print(json.dumps(report, indent=2, sort_keys=True))
    print(f"DISTINCT_BOOT_IDS={len(set(report['distinct_boot_ids']))}")
    print(f"TEST1_B5_SIGKILL_TX_ID={report['test1_b5_sigkill']['tx_id']}")
    print(
        f"TEST2_B9_PUB_SIGKILL_TX_ID={report['test2_b9_published_secondary_sigkill']['tx_id']}"
    )
    print(
        f"TEST2_DUPLICATE_OVERWRITE_SKIPPED={str(report['test2_b9_published_secondary_sigkill']['duplicate_overwrite_skipped']).lower()}"
    )
    print(
        f"TEST3_B7_REBOOT_TX_ID={report['test3_b7_real_reboot_autonomous_recovery']['tx_id']}"
    )
    print(
        f"TEST4_B10A_TX_ID={report['test4_post_b10a_real_reboot_immutability']['upgrade_212_to_214_tx_id']}"
    )
    print(f"TEST4_B10A_TX_FILE_SHA256={post_b10a_sha}")
    print(f"POST_BROKER_IMAGE_REF={snap_post['runtime']['broker']['image_ref']}")
    print(f"POST_DOCKER_VOLUME_COUNT={len(post_volumes)}")
    print("RESULT=BOTA08_BATCH3_SIGKILL_AND_REBOOT_PASS")
    return 0


# ---------------------------------------------------------------------------
# Local Mac driver (Python 3.9+ stdlib only, manages SSH across 2 reboots)
# ---------------------------------------------------------------------------


def _control_opts(control_path: str) -> tuple[str, ...]:
    return (
        *SSH_BASE_OPTIONS,
        "-o",
        f"ControlPath={control_path}",
        "-o",
        "ControlMaster=auto",
    )


def _close_control_master(ssh_target: str, control_path: str) -> None:
    subprocess.run(
        ("ssh", "-O", "exit", "-o", f"ControlPath={control_path}", ssh_target),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
        timeout=15,
    )


def _ensure_control_master(ssh_target: str, control_path: str, label: str) -> None:
    chk = subprocess.run(
        ("ssh", "-O", "check", "-o", f"ControlPath={control_path}", ssh_target),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
        timeout=15,
    )
    if chk.returncode == 0:
        return
    _log(f"{label}: opening SSH session to spare T1 (enter SSH password if prompted)...")
    res = subprocess.run(
        (
            "ssh",
            "-fNM",
            *SSH_BASE_OPTIONS,
            "-o",
            f"ControlPath={control_path}",
            ssh_target,
        ),
        check=False,
        timeout=120,
    )
    if res.returncode != 0:
        raise GateError(f"ssh_control_master_failed:{label}")


def _tcp_port_open(host: str, port: int = 22, timeout: float = 3.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _wait_for_reboot(host: str, label: str) -> None:
    _log(f"{label}: waiting for spare T1 to go offline for real reboot...")
    t0 = time.monotonic()
    went_down = False
    while time.monotonic() - t0 < 60:
        if not _tcp_port_open(host, 22, timeout=2.0):
            went_down = True
            break
        time.sleep(2)
    if not went_down:
        _log(f"{label}: port 22 did not drop within 60s (fast reboot?); waiting 10s before reconnect...")
        time.sleep(10)
    else:
        _log(f"{label}: spare T1 offline confirmed; waiting for SSH port 22 to come back...")
    t1 = time.monotonic()
    while time.monotonic() - t1 < 240:
        if _tcp_port_open(host, 22, timeout=3.0):
            _log(f"{label}: spare T1 SSH port 22 reachable after {round(time.monotonic() - t0, 1)}s; waiting 5s for sshd...")
            time.sleep(5)
            return
        time.sleep(3)
    raise GateError(f"reboot_ssh_timeout:{label}")


def _stage_remote_runner(ssh_target: str, control_path: str) -> None:
    script_bytes = Path(__file__).read_bytes()
    upload_cmd = (
        f"mkdir -p {STAGING_DIR} && chmod 700 {STAGING_DIR} && "
        f"cat > {REMOTE_RUNNER_PATH} && chmod 700 {REMOTE_RUNNER_PATH}"
    )
    res = subprocess.run(
        ("ssh", *_control_opts(control_path), ssh_target, upload_cmd),
        input=script_bytes,
        check=False,
        timeout=60,
    )
    if res.returncode != 0:
        raise GateError("stage_remote_runner_failed")


def _run_remote_phase(
    ssh_target: str,
    control_path: str,
    flag: str,
    auth_prefix: str,
    confirmation: str,
    timeout: int,
) -> int:
    remote_cmd = (
        f"/usr/bin/python3 {REMOTE_RUNNER_PATH} {flag} "
        f"--auth-prefix {auth_prefix} --confirmation {confirmation}"
    )
    res = subprocess.run(
        ("ssh", *_control_opts(control_path), ssh_target, remote_cmd),
        stdin=subprocess.DEVNULL,
        check=False,
        timeout=timeout,
    )
    return res.returncode


def run_local_driver(
    *,
    repo: Path,
    auth_prefix: str,
    confirmation: str,
    start_phase: str,
) -> int:
    require_authorized_repo(repo)
    ssh_target = os.environ.get(SSH_TARGET_ENV, "").strip()
    if not ssh_target:
        raise GateError(f"ssh_target_required:{SSH_TARGET_ENV}")
    if confirmation != REQUIRED_CONFIRMATION:
        raise GateError("confirmation_invalid")
    if AUTH_ID_RE.fullmatch(auth_prefix) is None:
        raise GateError("authorization_prefix_invalid")

    host = _extract_host_from_ssh_target(ssh_target)
    control_path = os.environ.get(
        SSH_CONTROL_PATH_ENV, "/tmp/n3w-t1-bota08-b3-%r@%h:%p"
    ).strip()

    try:
        if start_phase == "a":
            _ensure_control_master(ssh_target, control_path, "Phase A")
            _stage_remote_runner(ssh_target, control_path)
            rc_a = _run_remote_phase(
                ssh_target, control_path, "--remote-phase-a", auth_prefix, confirmation, 1500
            )
            if rc_a != 0:
                return rc_a
            _close_control_master(ssh_target, control_path)
            _wait_for_reboot(host, "Reboot #1 (B7)")

        if start_phase in {"a", "b"}:
            _ensure_control_master(ssh_target, control_path, "Phase B (post-Reboot #1)")
            if start_phase == "b":
                _stage_remote_runner(ssh_target, control_path)
            rc_b = _run_remote_phase(
                ssh_target, control_path, "--remote-phase-b", auth_prefix, confirmation, 1500
            )
            if rc_b != 0:
                return rc_b
            _close_control_master(ssh_target, control_path)
            _wait_for_reboot(host, "Reboot #2 (post-B10A)")

        _ensure_control_master(ssh_target, control_path, "Phase C (post-Reboot #2)")
        if start_phase == "c":
            _stage_remote_runner(ssh_target, control_path)
        return _run_remote_phase(
            ssh_target, control_path, "--remote-phase-c", auth_prefix, confirmation, 900
        )
    finally:
        _close_control_master(ssh_target, control_path)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="BOTA-08 Batch 3 real SIGKILL & host systemctl reboot acceptance"
    )
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path(__file__).resolve().parents[4]
        if len(Path(__file__).resolve().parents) >= 5
        else Path.cwd(),
    )
    parser.add_argument("--auth-prefix", default=DEFAULT_AUTH_PREFIX)
    parser.add_argument("--auth-id", default="")
    parser.add_argument("--confirmation", default="")
    parser.add_argument("--start-phase", choices=("a", "b", "c"), default="a")
    parser.add_argument("--remote-phase-a", action="store_true")
    parser.add_argument("--remote-phase-b", action="store_true")
    parser.add_argument("--remote-phase-c", action="store_true")
    parser.add_argument(
        "--remote-child-kill",
        choices=("b5_sigkill", "b9_published_sigkill", "b7_sigkill"),
        default=None,
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.remote_child_kill is not None:
            return run_remote_child_kill(
                mode=args.remote_child_kill,
                auth_id=args.auth_id,
                confirmation=args.confirmation,
                tar_212_path=STAGING_DIR / "broker-2.1.2-arm64.tar",
            )
        if args.remote_phase_a:
            return run_remote_phase_a(
                auth_prefix=args.auth_prefix, confirmation=args.confirmation
            )
        if args.remote_phase_b:
            return run_remote_phase_b(
                auth_prefix=args.auth_prefix, confirmation=args.confirmation
            )
        if args.remote_phase_c:
            return run_remote_phase_c(
                auth_prefix=args.auth_prefix, confirmation=args.confirmation
            )
        return run_local_driver(
            repo=args.repo,
            auth_prefix=args.auth_prefix,
            confirmation=args.confirmation,
            start_phase=args.start_phase,
        )
    except GateError as error:
        print(f"GATE_STOP={error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
