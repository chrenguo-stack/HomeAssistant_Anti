#!/usr/bin/env python3
"""Controlled BOTA-08 Batch 2 live executor for spare T1 Broker OTA V1.3.

Requires explicit user authorization for spare T1 writes.
Uses the live installed /opt/n3w-t1-core-updater/ha-recovery.pyz (6d49417e...)
with zero product code mutation.

Physical acceptance matrix executed sequentially on spare T1 (starting from
healthy BOTA-08 Batch 1 state on local/n3w-mosquitto:2.1.4-5d96ab48):
  1. Dynamic / capacity shortage (pre-stop B2 target_image_load):
     - Fail-closed -> B10B_ROLLED_BACK (broker_internal_target_space_insufficient),
       zero service stop, live 2.1.4 Broker container ID unchanged.
  2. Dynamic / capacity shortage (post-stop B5 broker_data_backup):
     - B5 stops services+broker, detects insufficient / space for backup,
       autonomously restores predecessor 2.1.4 Broker + Services -> B10B_ROLLED_BACK.
  3. Real fault-injection rollback (B7 target 2.1.2-3184566d started -> canary file
     + DynSec canary role injected -> unmodified real evaluate_broker_acceptance()
     detects dynsec_semantic_continuity failure across bounded attempts -> B9
     renameat2(RENAME_EXCHANGE) atomic inode-swap restore of /var/lib/n3wfc4-broker
     -> restores GH_BROKER_IMAGE=2.1.4-5d96ab48 -> restarts healthy predecessor ->
     B10B_ROLLED_BACK):
     - Proves canary file eliminated, DynSec byte-identical (b319d002...), ext4 inode
       changed via renameat2, 0 orphan Docker volumes, terminal non-replay, and
       all 3 systemd guards open.

Local Mac driver uses Python 3.9+ stdlib only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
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
EXPECTED_BATCH1_TX_FILE_SHA256 = (
    "2d5cc152fae014f95ff0a9b09b8d88880abac622f8254913f8b3c16283085f05"
)
EXPECTED_DYNSEC_FILE_SHA256 = (
    "b319d0027f67b9d5cf4c06fc4aed3eec45df6a1e11f286f724027cedcfa889cb"
)
EXPECTED_DYNSEC_SEMANTIC_SHA256 = (
    "38c3c8d2b7bb0b5e5754573978a5ff34336c9b698708c4110310589ac325f853"
)
COMPAT_REVIEW_SHA256 = (
    "bdfb41cf68a759b474436e84ff8940ec7844e094222a099c1edf9191b3a5998d"
)

PREDECESSOR_REF = "local/n3w-mosquitto:2.1.4-5d96ab48"
TARGET_ROLLBACK_TEST_REF = "local/n3w-mosquitto:2.1.2-3184566d"
CANARY_FILENAME = ".bota08_rollback_canary"
CANARY_ROLE_NAME = "bota08-fault-injection-canary-role"

DEFAULT_AUTH_PREFIX = "N3W_T1_CORE_UPDATER_BOTA08_BATCH2"
REQUIRED_CONFIRMATION = "T1_CORE_UPDATER_APPLY"
AUTH_ID_RE = re.compile(r"^N3W_T1_CORE_UPDATER_[A-Za-z0-9_-]{1,140}$")

STAGING_DIR = Path("/var/lib/n3w-t1-core-updater/bota08-staging")
LIVE_PYZ = Path("/opt/n3w-t1-core-updater/ha-recovery.pyz")
UPDATER_STATE_ROOT = Path("/var/lib/n3w-t1-core-updater")
BROKER_DATA_DIR = Path("/var/lib/n3wfc4-broker")
HOST_ED25519_PUB = Path("/etc/ssh/ssh_host_ed25519_key.pub")

SSH_OPTIONS = (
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


def _ssh_options() -> tuple[str, ...]:
    control_path = os.environ.get(SSH_CONTROL_PATH_ENV, "").strip()
    if control_path:
        return (
            *SSH_OPTIONS,
            "-o",
            f"ControlPath={control_path}",
            "-o",
            "ControlMaster=auto",
        )
    return SSH_OPTIONS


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
) -> subprocess.CompletedProcess[bytes]:
    result = subprocess.run(
        argv,
        stdin=subprocess.DEVNULL,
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


def _capture_live_baseline(host: Any, policy: Any, baseline_cls: Any, a1_sha: str) -> tuple[dict[str, Any], Any]:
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


def _build_rollback_test_target(
    *,
    tar_sha256: str,
    target_cls: Any,
    a1_sha: str,
) -> Any:
    doc = {
        "schema": "gh.n3w-t1-core-updater-target/2",
        "component": "broker",
        "mutation_profile": "IMAGE_ONLY_V1",
        "target_image_ref": TARGET_ROLLBACK_TEST_REF,
        "target_platform": "linux/arm64",
        "target_archive_sha256": tar_sha256,
        "artifact_identity": {
            "artifact_id": 2026112702,
            "artifact_digest_sha256": tar_sha256,
            "artifact_name": "n3w-t1-broker-2.1.2-arm64-3184566d-rollback-test",
        },
        "expected_predecessor_image_ref": PREDECESSOR_REF,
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


def run_remote_batch2(
    *,
    auth_prefix: str,
    confirmation: str,
    paths: RemotePaths = RemotePaths(),
    require_root: bool = True,
) -> int:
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

    broker_tx_path = paths.state_root / "broker-upgrade.json"
    if not broker_tx_path.is_file():
        raise GateError("batch1_tx_missing")
    pre_tx_doc = json.loads(broker_tx_path.read_text(encoding="utf-8"))
    if (
        pre_tx_doc.get("status") not in {"COMMITTED", "ROLLED_BACK"}
        or pre_tx_doc.get("recovery_required") is not False
    ):
        raise GateError(f"pre_batch2_tx_non_terminal:{pre_tx_doc.get('phase')}:{pre_tx_doc.get('status')}")

    dynsec_path = paths.broker_data_dir / "dynamic-security.json"
    if sha256_file(dynsec_path) != EXPECTED_DYNSEC_FILE_SHA256:
        raise GateError("pre_batch2_dynsec_file_drift")

    if str(paths.live_pyz) not in sys.path:
        sys.path.insert(0, str(paths.live_pyz))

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

    # Export cached local/n3w-mosquitto:2.1.2-3184566d tar locally on T1 for Batch 2 tests
    paths.staging_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    tar_212 = paths.staging_dir / "broker-2.1.2-arm64.tar"
    run_cmd(("docker", "save", "-o", str(tar_212), TARGET_ROLLBACK_TEST_REF), timeout=120)
    tar_212_sha = sha256_file(tar_212)
    tar_212_size = tar_212.stat().st_size

    real_host = LocalHost()
    policy = LocalA1Policy()
    store = BrokerStateStore(paths.state_root)
    target_212 = _build_rollback_test_target(
        tar_sha256=tar_212_sha,
        target_cls=ComponentTarget,
        a1_sha=A1_CLASSIFICATION_SHA256,
    )

    # ------------------------------------------------------------------
    # TEST 1: Pre-stop B2 dynamic / capacity shortage (zero service stop)
    # ------------------------------------------------------------------
    pre_snap_1, baseline_1 = _capture_live_baseline(
        real_host, policy, UpgradeBaseline, A1_CLASSIFICATION_SHA256
    )
    if pre_snap_1["image_bindings"]["broker"] != PREDECESSOR_REF:
        raise GateError(f"pre_batch2_broker_drift:{pre_snap_1['image_bindings']['broker']}")
    pre_cid_1 = pre_snap_1["runtime"]["broker"]["container_id"]

    class _LowRootSpaceHost(LocalHost):
        def __init__(self, forced_bytes: int) -> None:
            super().__init__()
            self._forced_bytes = forced_bytes

        def root_available_bytes(self, path: Path = Path("/")) -> int:
            return self._forced_bytes

    t1_engine = BrokerOtaEngine(
        host=_LowRootSpaceHost(10 * 1024 * 1024),
        store=store,
        policy=policy,
    )
    t1_res = t1_engine.prepare(target_212, baseline_1, tar_212)
    t1_tx = store.read()
    t1_tx_sha = sha256_file(broker_tx_path)
    post_snap_1 = real_host.inspect_v2()
    if (
        t1_res.get("phase") != "B10B_ROLLED_BACK"
        or t1_res.get("status") != "ROLLED_BACK"
        or t1_res.get("error_code") != "broker_internal_target_space_insufficient"
        or post_snap_1["runtime"]["broker"]["container_id"] != pre_cid_1
    ):
        raise GateError(f"test1_b2_capacity_unexpected:{t1_res}")

    test1_evidence = {
        "tx_id": (t1_tx or {}).get("transaction_id_sha256"),
        "tx_file_sha256": t1_tx_sha,
        "phase": t1_res.get("phase"),
        "status": t1_res.get("status"),
        "error_code": t1_res.get("error_code"),
        "capacity_events": (t1_tx or {}).get("capacity_events"),
        "broker_container_unchanged": True,
        "pass": True,
    }

    # ------------------------------------------------------------------
    # TEST 2: Post-stop B5 broker_data_backup dynamic / capacity shortage
    # ------------------------------------------------------------------
    pre_snap_2, baseline_2 = _capture_live_baseline(
        real_host, policy, UpgradeBaseline, A1_CLASSIFICATION_SHA256
    )
    t2_prep_engine = BrokerOtaEngine(host=real_host, store=store, policy=policy)
    t2_prep = t2_prep_engine.prepare(target_212, baseline_2, tar_212)
    if t2_prep.get("phase") != "B3_READY_TO_INSTALL":
        raise GateError(f"test2_prepare_failed:{t2_prep}")

    t2_install_engine = BrokerOtaEngine(
        host=_LowRootSpaceHost(10 * 1024 * 1024),
        store=store,
        policy=policy,
    )
    t2_res = t2_install_engine.install(
        authorization_id=f"{auth_prefix}_CAP_B5_20261127",
        confirmation=confirmation,
    )
    t2_tx = store.read()
    t2_tx_sha = sha256_file(broker_tx_path)
    post_snap_2 = real_host.inspect_v2()
    if (
        t2_res.get("phase") != "B10B_ROLLED_BACK"
        or t2_res.get("status") != "ROLLED_BACK"
        or t2_res.get("error_code") != "broker_internal_backup_space_insufficient"
        or post_snap_2["runtime"]["broker"]["image_ref"] != PREDECESSOR_REF
        or list(real_host.docker_volume_names()) != []
    ):
        raise GateError(f"test2_b5_capacity_unexpected:{t2_res}")

    test2_evidence = {
        "tx_id": (t2_tx or {}).get("transaction_id_sha256"),
        "tx_file_sha256": t2_tx_sha,
        "phase": t2_res.get("phase"),
        "status": t2_res.get("status"),
        "error_code": t2_res.get("error_code"),
        "capacity_events": (t2_tx or {}).get("capacity_events"),
        "post_broker_image_ref": post_snap_2["runtime"]["broker"]["image_ref"],
        "post_docker_volumes": [],
        "pass": True,
    }

    # ------------------------------------------------------------------
    # TEST 3: Real fault-injection B10B rollback + /var/lib/n3wfc4-broker
    #         canary elimination & renameat2(RENAME_EXCHANGE) inode swap
    # ------------------------------------------------------------------
    pre_snap_3, baseline_3 = _capture_live_baseline(
        real_host, policy, UpgradeBaseline, A1_CLASSIFICATION_SHA256
    )
    pre_broker_dir_inode = paths.broker_data_dir.stat().st_ino
    pre_mosquitto_db_sha = sha256_file(paths.broker_data_dir / "mosquitto.db")

    injected_facts: dict[str, Any] = {
        "injected": False,
        "target_running_at_injection": None,
        "canary_file_existed_before_rollback": False,
        "canary_role_injected": False,
    }

    class _FaultInjectAfterTargetStartHost(LocalHost):
        def activate_component(self, component: str) -> None:
            super().activate_component(component)
            if (
                component == "broker"
                and not injected_facts["injected"]
                and self.component_binding_v2("broker") == TARGET_ROLLBACK_TEST_REF
            ):
                injected_facts["injected"] = True
                snap_mid = self.observe_v2()
                injected_facts["target_running_at_injection"] = snap_mid["runtime"]["broker"]["image_ref"]

                # 1. Drop canary file inside /var/lib/n3wfc4-broker (1883:1883, 0600)
                canary_file = paths.broker_data_dir / CANARY_FILENAME
                canary_file.write_text("bota08-batch2-canary-must-be-eliminated\n", encoding="utf-8")
                os.chown(canary_file, 1883, 1883)
                os.chmod(canary_file, 0o600)
                injected_facts["canary_file_existed_before_rollback"] = canary_file.is_file()

                # 2. Mutate dynamic-security.json with canary role so UNMODIFIED real
                #    evaluate_broker_acceptance() fails dynsec_semantic_continuity naturally!
                doc = json.loads(dynsec_path.read_text(encoding="utf-8"))
                doc["roles"].append({"rolename": CANARY_ROLE_NAME, "acls": []})
                dynsec_path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
                os.chown(dynsec_path, 1883, 1883)
                os.chmod(dynsec_path, 0o600)
                injected_facts["canary_role_injected"] = True

    t3_host = _FaultInjectAfterTargetStartHost()
    t3_engine = BrokerOtaEngine(host=t3_host, store=store, policy=policy)
    t3_prep = t3_engine.prepare(target_212, baseline_3, tar_212)
    if t3_prep.get("phase") != "B3_READY_TO_INSTALL":
        raise GateError(f"test3_prepare_failed:{t3_prep}")

    t0 = time.monotonic()
    t3_res = t3_engine.install(
        authorization_id=f"{auth_prefix}_FAULT_ROLLBACK_20261127",
        confirmation=confirmation,
    )
    t3_elapsed_s = round(time.monotonic() - t0, 2)
    t3_tx = store.read()
    t3_tx_sha = sha256_file(broker_tx_path)

    # Verify terminal non-replay via real --resume-pending
    noop_proc = run_cmd(
        ("/usr/bin/python3", "-I", str(paths.live_pyz), "--resume-pending"),
        check=False,
        timeout=60,
    )
    if noop_proc.returncode != 0 or sha256_file(broker_tx_path) != t3_tx_sha:
        raise GateError("test3_terminal_non_replay_failed")

    for flag in (
        "--check-broker-start",
        "--check-broker-cert-lifecycle",
        "--check-application-start",
    ):
        res = run_cmd(
            ("/usr/bin/python3", "-I", str(paths.live_pyz), flag),
            check=False,
            timeout=30,
        )
        if res.returncode != 0:
            raise GateError(f"post_batch2_guard_blocked:{flag}")

    real_host.wait_services(timeout=60)
    post_snap_3 = real_host.inspect_v2()
    post_broker_dir_inode = paths.broker_data_dir.stat().st_ino
    post_dynsec_sha = sha256_file(dynsec_path)
    post_dynsec_summary = parse_dynsec_summary(dynsec_path)
    canary_still_exists = (paths.broker_data_dir / CANARY_FILENAME).exists()
    canary_role_still_present = CANARY_ROLE_NAME in post_dynsec_summary["role_names"]
    post_volumes = list(real_host.docker_volume_names())
    ha_tx_after_sha = sha256_file(ha_tx_path)

    if (
        not injected_facts["injected"]
        or injected_facts["target_running_at_injection"] != TARGET_ROLLBACK_TEST_REF
        or t3_res.get("phase") != "B10B_ROLLED_BACK"
        or t3_res.get("status") != "ROLLED_BACK"
        or t3_res.get("recovery_required") is not False
        or "dynsec_semantic_continuity" not in str(t3_res.get("error_code", ""))
        or canary_still_exists
        or canary_role_still_present
        or post_broker_dir_inode == pre_broker_dir_inode
        or post_dynsec_sha != EXPECTED_DYNSEC_FILE_SHA256
        or post_dynsec_summary["semantic_sha256"] != EXPECTED_DYNSEC_SEMANTIC_SHA256
        or post_snap_3["runtime"]["broker"]["image_ref"] != PREDECESSOR_REF
        or post_snap_3["image_binding_modes"]["broker"] != "dynamic"
        or post_volumes != []
        or ha_tx_after_sha != EXPECTED_HA_TX_FILE_SHA256
    ):
        raise GateError(
            f"test3_rollback_verification_failed:res={t3_res}:canary={canary_still_exists}:"
            f"role={canary_role_still_present}:inodes={pre_broker_dir_inode}->{post_broker_dir_inode}:"
            f"dynsec={post_dynsec_sha}"
        )

    report = {
        "schema": "gh.n3w-t1-broker-ota-bota08-batch2/1",
        "host_ed25519_fingerprint": fingerprint,
        "live_pyz_sha256": live_pyz_sha,
        "staged_target_212_tar_size": tar_212_size,
        "staged_target_212_tar_sha256": tar_212_sha,
        "test1_b2_prestop_capacity_shortage": test1_evidence,
        "test2_b5_poststop_backup_capacity_shortage": test2_evidence,
        "test3_real_fault_injection_b10b_rollback": {
            "tx_id": (t3_tx or {}).get("transaction_id_sha256"),
            "tx_file_sha256": t3_tx_sha,
            "phase": t3_res.get("phase"),
            "status": t3_res.get("status"),
            "error_code": t3_res.get("error_code"),
            "acceptance_attempts": (t3_tx or {}).get("acceptance_attempts"),
            "elapsed_seconds": t3_elapsed_s,
            "injected_facts": injected_facts,
            "broker_data_restore": (t3_tx or {}).get("broker_data_restore"),
            "broker_dir_inode_before": pre_broker_dir_inode,
            "broker_dir_inode_after": post_broker_dir_inode,
            "inode_swapped_via_renameat2": post_broker_dir_inode != pre_broker_dir_inode,
            "canary_file_eliminated": not canary_still_exists,
            "canary_role_eliminated": not canary_role_still_present,
            "pre_mosquitto_db_sha256": pre_mosquitto_db_sha,
            "post_dynsec_file_sha256": post_dynsec_sha,
            "post_dynsec_semantic_sha256": post_dynsec_summary["semantic_sha256"],
            "last_acceptance_report": (t3_tx or {}).get("last_acceptance_report"),
            "capacity_events": (t3_tx or {}).get("capacity_events"),
            "pass": True,
        },
        "post_batch2": {
            "broker_image_ref": post_snap_3["runtime"]["broker"]["image_ref"],
            "broker_image_id": post_snap_3["runtime"]["broker"]["image_id"],
            "broker_binding_mode": post_snap_3["image_binding_modes"]["broker"],
            "mqtt_authenticated": post_snap_3["mqtt_authenticated"],
            "homeassistant_http_status": post_snap_3["homeassistant_http_status"],
            "docker_volumes": post_volumes,
            "guards_all_zero": True,
            "terminal_non_replay_verified": True,
            "ha_tx_unchanged": True,
        },
        "result": "BOTA08_BATCH2_ROLLBACK_AND_CAPACITY_PASS",
    }
    print(json.dumps(report, indent=2, sort_keys=True))
    print(f"TEST1_B2_CAP_TX_ID={test1_evidence['tx_id']}")
    print(f"TEST2_B5_CAP_TX_ID={test2_evidence['tx_id']}")
    print(f"TEST3_ROLLBACK_TX_ID={(t3_tx or {}).get('transaction_id_sha256')}")
    print(f"TEST3_ROLLBACK_TX_FILE_SHA256={t3_tx_sha}")
    print(f"BROKER_DATA_INODE_SWAP={pre_broker_dir_inode}->{post_broker_dir_inode}")
    print("CANARY_FILE_ELIMINATED=true")
    print("CANARY_ROLE_ELIMINATED=true")
    print(f"POST_BROKER_IMAGE_REF={post_snap_3['runtime']['broker']['image_ref']}")
    print(f"POST_DYNSEC_FILE_SHA256={post_dynsec_sha}")
    print(f"POST_DOCKER_VOLUME_COUNT={len(post_volumes)}")
    print("RESULT=BOTA08_BATCH2_ROLLBACK_AND_CAPACITY_PASS")
    return 0


def run_local_driver(*, repo: Path, auth_prefix: str, confirmation: str) -> int:
    require_authorized_repo(repo)
    ssh_target = os.environ.get(SSH_TARGET_ENV, "").strip()
    if not ssh_target:
        raise GateError(f"ssh_target_required:{SSH_TARGET_ENV}")
    if confirmation != REQUIRED_CONFIRMATION:
        raise GateError("confirmation_invalid")
    if AUTH_ID_RE.fullmatch(auth_prefix) is None:
        raise GateError("authorization_prefix_invalid")

    script_bytes = Path(__file__).read_bytes()
    remote_cmd = (
        f"/usr/bin/python3 - --remote-batch2 "
        f"--auth-prefix {auth_prefix} --confirmation {confirmation}"
    )
    sys.stdout.flush()
    result = subprocess.run(
        ("ssh", *_ssh_options(), ssh_target, remote_cmd),
        input=script_bytes,
        check=False,
        timeout=1200,
    )
    return result.returncode


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="BOTA-08 Batch 2 real fault-injection rollback & dynamic capacity acceptance"
    )
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path(__file__).resolve().parents[4]
        if len(Path(__file__).resolve().parents) >= 5
        else Path.cwd(),
    )
    parser.add_argument("--auth-prefix", default=DEFAULT_AUTH_PREFIX)
    parser.add_argument("--confirmation", default="")
    parser.add_argument("--remote-batch2", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.remote_batch2:
            return run_remote_batch2(
                auth_prefix=args.auth_prefix,
                confirmation=args.confirmation,
            )
        return run_local_driver(
            repo=args.repo,
            auth_prefix=args.auth_prefix,
            confirmation=args.confirmation,
        )
    except GateError as error:
        print(f"GATE_STOP={error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
