#!/usr/bin/env python3
"""Read the terminal receipt for this spare T1's final Manager offer."""

from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys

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


def main() -> None:
    try:
        require(os.geteuid() == 0, "root_required")
        fingerprint = subprocess.check_output(
            ["ssh-keygen", "-lf", "/etc/ssh/ssh_host_ed25519_key.pub", "-E", "sha256"], text=True, timeout=10,
        ).split()[1]
        require(fingerprint == HOST_FINGERPRINT and sha256(UPDATER.read_bytes()).hexdigest() == UPDATER_SHA,
                "host_or_updater_identity_mismatch")
        sys.path.insert(0, str(UPDATER))
        from n3w_t1_core_updater_host import LocalHost
        from n3w_t1_core_updater_product_intent import ProductIntents
        from n3w_t1_core_updater_v2_state import V2StateStore

        store = V2StateStore()
        report = inspect_upgrade(store, ProductIntents(store), LocalHost())
    except (OSError, RuntimeError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as error:
        reason = str(error)
        if re.fullmatch(r"[A-Za-z0-9_.:-]{1,100}", reason) is None:
            reason = type(error).__name__
        report = {"status": "STOP", "reason": reason}
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
