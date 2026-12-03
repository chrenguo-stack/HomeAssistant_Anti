#!/usr/bin/env python3
"""Read the receipt for the bound Manager or Broker one-click offer on spare T1."""

from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

UPDATER = Path("/opt/n3w-t1-core-updater/ha-recovery.pyz")
UPDATER_SHA = "8de14e2e5a63ce382dfa340e6c3d2196e36a16a64604a50a05dd6301aa50eb99"
HOST_FINGERPRINT = "SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE"
OFFER = "04035b40c46886db1e3593c8c60c42ce6adbd7b7921abbf5811f5656f6296938"
FINAL_RELEASE = "e7099fd45db5e7cb646ecf454dc1a572517ccea7c26fcb2326984675a8b9d775"
FINAL_MANIFEST = "d057733b70e4a49bbdb1f3bb90947e691cafed9a2877338ed2f602217e53dc06"
FINAL_IMAGE = "local/greenhouse-manager:fresh-592bdeb15b49"
BRIDGE_RELEASE = "0f4787b04728b25dd74ca2599a34bd4080baa2069b2b2a76ff889536230c38c1"
BRIDGE_IMAGE = "local/greenhouse-manager:fresh-025556e355aa"
BRIDGE_RUNTIME = "sha256:3c05969fa85ea138e9e6abc1e4bebb23616b98d68005d23780e397b9c73ab98a"
PEERS = {
    "homeassistant": "sha256:31bc185bfa185ed3dddce2f5bab867eb7d4ae96302bfd8b7f839fb0a9d5b7365",
    "broker": "sha256:77c0c69f40d3e57b7f4d964188e4fa8b280af80a7894fbdb3cfeb4b5e7f5657b",
}
BROKER_OFFER = "f3ade8ef310826f7c73cffac5085bf8addfc08bd0b132ada0891be377b63c649"
BROKER_RELEASE = "bd68bbf0d165d5f995d019d66448a19a6d1b03f7c85c8d581a2ccc82d6468075"
BROKER_MANIFEST = "7f322c2451a6b048dce933a6e0c22d9b6ed568f1854a252e3e52e5f9d81cc229"
BROKER_TARGET = "local/n3w-mosquitto:2.1.2-3184566d"
BROKER_TARGET_ID = "sha256:df265f1e2b2e3dc35d5eb194e698c598e01c5ebca370da307b34332f9bf0a563"
BROKER_PREDECESSOR = "local/n3w-mosquitto:2.1.4-5d96ab48"
BROKER_PREDECESSOR_RUNTIME = "04fd66671b29988729997c968c1b06676a1913aa9a07d91e1479e04fa31b2e39"
FINAL_MANAGER_RUNTIME = "sha256:6bfc30dcb0715be5c7df5b31aa7abaa61f1195c7b8dbb21729acf9781904a628"


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise RuntimeError(reason)


def inspect_upgrade(store, product, host) -> dict:
    from n3w_t1_core_updater_release_contract import committed_component_release, read_accepted_release

    journal = product._journal()
    key = "manager:" + OFFER
    entry = journal["offers"].get(key)
    if entry is None:
        offer = product.panel()["offers"].get("manager")
        return {"status": "NO_UPGRADE_REQUEST", "offer": offer}
    require(entry["action"] == "UPGRADE", "unexpected_action_for_offer")
    result = {"status": entry["state"], "action": entry["action"], "offer_id": OFFER,
              "transaction_id_sha256": entry["transaction"]}
    if entry["state"] not in {"COMMITTED", "ROLLED_BACK"}:
        return result

    record = product._product_record("manager", entry)
    require(record is not None and record["component"] == "manager"
            and record["status"] == entry["state"] and record["authorization_consumed"]
            and record["signed_release"]["release_id"] == FINAL_RELEASE
            and record["signed_release"]["manifest_sha256"] == FINAL_MANIFEST,
            "exact_upgrade_receipt_unavailable")
    root = store.root / "signed-releases"
    accepted = read_accepted_release(root)
    observed = host.inspect_v2()
    require(all(observed["runtime"][name]["image_id"] == digest for name, digest in PEERS.items()),
            "peer_runtime_image_changed")
    manager = observed["runtime"]["manager"]
    if entry["state"] == "COMMITTED":
        require(accepted["release_id"] == FINAL_RELEASE and manager["image_ref"] == FINAL_IMAGE
                and committed_component_release(root / "manager", record, observed) == accepted,
                "final_commit_live_binding_mismatch")
    else:
        require(accepted["release_id"] == BRIDGE_RELEASE and manager["image_ref"] == BRIDGE_IMAGE
                and manager["image_id"] == BRIDGE_RUNTIME,
                "rollback_live_binding_mismatch")
    require(journal == product._journal(), "upgrade_state_changed_during_observation")
    return {
        **result, "attempted_release_id": FINAL_RELEASE, "accepted_release_id": accepted["release_id"],
        "running_manager": manager["image_ref"],
        "running_image_ids": {name: runtime["image_id"] for name, runtime in observed["runtime"].items()},
        "mqtt_authenticated": observed["mqtt_authenticated"],
        "homeassistant_http_status": observed["homeassistant_http_status"],
    }


def inspect_broker_upgrade(store, product, host, *, offer_id=None, release_id=None, manifest_sha=None) -> dict:
    offer_id = BROKER_OFFER if offer_id is None else offer_id
    release_id = BROKER_RELEASE if release_id is None else release_id
    manifest_sha = BROKER_MANIFEST if manifest_sha is None else manifest_sha
    from n3w_t1_core_updater_broker_acceptance import PASS
    from n3w_t1_core_updater_broker_state import B10A, B10B
    from n3w_t1_core_updater_release_contract import (
        committed_component_release, read_accepted_release, release_runtime_sha256,
    )
    from n3w_t1_core_updater_v2_common import canonical, sha256_bytes

    journal = product._journal()
    entry = journal["offers"].get("broker:" + offer_id)
    if entry is None:
        offer = product.panel()["offers"].get("broker")
        require(offer is None or offer["offer_id"] == offer_id, "broker_offer_changed")
        return {"status": "NO_UPGRADE_REQUEST", "component": "broker", "offer": offer}
    transaction = sha256_bytes(canonical({"broker_product_offer_sha256": entry["digest"]}))
    require(entry["action"] == "UPGRADE" and entry["transaction"] == transaction,
            "unexpected_broker_request_binding")
    result = {"status": entry["state"], "component": "broker", "action": entry["action"],
              "offer_id": offer_id, "transaction_id_sha256": transaction}
    record = product._product_record("broker", entry)
    if record:
        report = record.get("last_acceptance_report") or {}
        next_attempt = record.get("acceptance_next_attempt_at_unix")
        result.update(broker_phase=record["phase"], broker_state=record["status"],
                      failure_code=record.get("failure_code"), acceptance_attempts=record["acceptance_attempts"],
                      max_acceptance_attempts=record.get("max_acceptance_attempts"),
                      target_acceptance_verdict=report.get("verdict"),
                      target_failed_checks=[
                          check for check in report.get("failed_checks", [])
                          if isinstance(check, str) and re.fullmatch(r"[A-Za-z0-9_:-]{1,96}", check)
                      ],
                      rollback_step=record.get("rollback_step"))
        if record["phase"] == "B8_TARGET_ACCEPTANCE" and type(next_attempt) is int:
            result["next_attempt_in_seconds"] = max(0, next_attempt - int(time.time()))
    if entry["state"] not in {"COMMITTED", "ROLLED_BACK"}:
        return result

    require(record is not None and record["component"] == "broker"
            and record["status"] == entry["state"] and record["authorization_consumed"]
            and not record["recovery_required"]
            and record["predecessor_image"] == BROKER_PREDECESSOR
            and record["target_image"] == BROKER_TARGET
            and record["signed_release"]["release_id"] == release_id
            and record["signed_release"]["manifest_sha256"] == manifest_sha,
            "exact_broker_receipt_unavailable")
    root = store.root / "signed-releases"
    accepted = read_accepted_release(root)
    snapshot = host.inspect_v2()
    runtime = snapshot["runtime"]
    broker = runtime["broker"]
    mqtt = snapshot["mqtt_authenticated"]
    require(runtime["manager"]["image_id"] == FINAL_MANAGER_RUNTIME
            and runtime["homeassistant"]["image_id"] == PEERS["homeassistant"],
            "peer_runtime_image_changed")
    require(mqtt["manager"] is True and mqtt["homeassistant"] is True
            and snapshot["homeassistant_http_status"] in (200, 401), "post_upgrade_health_unavailable")
    acceptance = (record.get("last_acceptance_report") or {}).get("verdict")
    if entry["state"] == "COMMITTED":
        require(record["phase"] == B10A and acceptance == PASS
                and broker["image_ref"] == BROKER_TARGET and broker["image_id"] == BROKER_TARGET_ID
                and accepted["release_id"] == release_id
                and committed_component_release(root / "broker", record, snapshot) == accepted,
                "broker_commit_live_binding_mismatch")
    else:
        require(record["phase"] == B10B and record["rollback_step"] == "COMPLETED"
                and broker["image_ref"] == BROKER_PREDECESSOR and broker["image_id"] == PEERS["broker"]
                and accepted["release_id"] == FINAL_RELEASE
                and release_runtime_sha256(accepted, snapshot) == BROKER_PREDECESSOR_RUNTIME,
                "broker_rollback_live_binding_mismatch")
    require(journal == product._journal() and record == product._product_record("broker", entry),
            "upgrade_state_changed_during_observation")
    return {
        **result, "attempted_release_id": release_id, "accepted_release_id": accepted["release_id"],
        "running_broker": broker["image_ref"], "target_acceptance_verdict": acceptance,
        "running_image_ids": {name: item["image_id"] for name, item in runtime.items()},
        "mqtt_authenticated": mqtt, "homeassistant_http_status": snapshot["homeassistant_http_status"],
    }


def main() -> None:
    args = sys.argv[1:]
    broker_mode = bool(args) and args[0] in ("--broker", "--broker-retest")
    retest = bool(args) and args[0] == "--broker-retest"
    host = None
    try:
        facts = {}
        expected_recovery = UPDATER_SHA
        if retest:
            require(len(args) == 2 and re.fullmatch(r"[a-f0-9]{64}", args[1]) is not None
                    and args[1] != BROKER_OFFER, "new_broker_offer_id_required")
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            from stage_spare_broker_offer import RETEST_RECOVERY_SHA

            binding = json.loads(Path(__file__).with_name("binding.json").read_bytes())
            require(binding["scope"] == "s1-06-spare-t1-broker-local-ota-retest"
                    and binding["release_id"] != BROKER_RELEASE and binding["manifest_sha256"] != BROKER_MANIFEST,
                    "new_broker_release_required")
            expected_recovery = RETEST_RECOVERY_SHA
            facts = {"offer_id": args[1], "release_id": binding["release_id"], "manifest_sha": binding["manifest_sha256"]}
        else:
            require(args in ([], ["--broker"]), "unexpected_arguments")
        require(os.geteuid() == 0, "root_required")
        fingerprint = subprocess.check_output(
            ["ssh-keygen", "-lf", "/etc/ssh/ssh_host_ed25519_key.pub", "-E", "sha256"], text=True, timeout=10,
        ).split()[1]
        require(fingerprint == HOST_FINGERPRINT and sha256(UPDATER.read_bytes()).hexdigest() == expected_recovery,
                "host_or_updater_identity_mismatch")
        sys.path.insert(0, str(UPDATER))
        from n3w_t1_core_updater_host import LocalHost
        from n3w_t1_core_updater_product_intent import ProductIntents
        from n3w_t1_core_updater_v2_state import V2StateStore

        store = V2StateStore()
        host = LocalHost()
        inspect = inspect_broker_upgrade if broker_mode else inspect_upgrade
        report = inspect(store, ProductIntents(store), host, **facts)
    except (OSError, RuntimeError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as error:
        reason = str(error)
        if re.fullmatch(r"[A-Za-z0-9_.:-]{1,100}", reason) is None:
            reason = type(error).__name__
        report = {"status": "STOP", "reason": reason}
    if broker_mode and host is not None and report["status"] not in {"COMMITTED", "ROLLED_BACK"}:
        report["homeassistant_local_http_status"] = host._homeassistant_http_status(allow_unavailable=True)
        units = ("n3wfc4-broker-activation.service", "n3wfc4-services-activation.service",
                 "n3w-t1-ha-recovery-retry.timer", "n3w-t1-ha-recovery-retry.service")
        try:
            statuses = subprocess.run(("systemctl", "is-active", *units), check=False, text=True,
                                      capture_output=True, timeout=10).stdout.splitlines()
            if len(statuses) == len(units):
                report["systemd_active_states"] = dict(zip(units, statuses, strict=True))
        except (OSError, subprocess.SubprocessError):
            report["systemd_active_states"] = None
        try:
            process = subprocess.run(
                ("docker", "ps", "--all", "--filter", "label=com.docker.compose.service=homeassistant",
                 "--format", "{{.State}}"), check=True, text=True, capture_output=True, timeout=10,
            )
            report["homeassistant_container_states"] = process.stdout.splitlines()
        except (OSError, subprocess.SubprocessError):
            report["homeassistant_container_states"] = None
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
