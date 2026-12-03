#!/usr/bin/env python3
"""Read the bound spare T1 Broker baseline before selecting an offline candidate."""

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
ACCEPTED_RELEASE = "e7099fd45db5e7cb646ecf454dc1a572517ccea7c26fcb2326984675a8b9d775"
PREVIOUS_BROKER = "local/n3w-mosquitto:2.1.2-3184566d"
PREVIOUS_ARCHIVE = Path("/var/lib/n3w-t1-core-updater/bota08-staging/broker-2.1.2-arm64.tar")
PREVIOUS_ARCHIVE_SHA = "7ff611dfa337e156b5f9e9818b4572f1f6a7dc3a1e766ec628be6cc24160fb96"
EXPECTED = {
    "manager": ("local/greenhouse-manager:fresh-592bdeb15b49",
                "sha256:6bfc30dcb0715be5c7df5b31aa7abaa61f1195c7b8dbb21729acf9781904a628"),
    "homeassistant": ("local/n3w-homeassistant:2026.10.4-5881590f",
                      "sha256:31bc185bfa185ed3dddce2f5bab867eb7d4ae96302bfd8b7f839fb0a9d5b7365"),
    "broker": ("local/n3w-mosquitto:2.1.4-5d96ab48",
               "sha256:77c0c69f40d3e57b7f4d964188e4fa8b280af80a7894fbdb3cfeb4b5e7f5657b"),
}


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise RuntimeError(reason)


def existing_archive() -> dict:
    if PREVIOUS_ARCHIVE.is_symlink() or not PREVIOUS_ARCHIVE.is_file():
        return {"status": "NOT_AVAILABLE"}
    with PREVIOUS_ARCHIVE.open("rb") as stream:
        digest = sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
        count = stream.tell()
    actual = digest.hexdigest()
    return {"status": "HISTORICAL_MATCH" if actual == PREVIOUS_ARCHIVE_SHA else "REQUIRES_REVIEW",
            "size_bytes": count, "sha256": actual}


def inspect_baseline() -> dict:
    require(os.geteuid() == 0, "root_required")
    fingerprint = subprocess.check_output(
        ["ssh-keygen", "-lf", "/etc/ssh/ssh_host_ed25519_key.pub", "-E", "sha256"], text=True, timeout=10,
    ).split()[1]
    require(fingerprint == HOST_FINGERPRINT and sha256(UPDATER.read_bytes()).hexdigest() == UPDATER_SHA,
            "host_or_updater_identity_mismatch")
    sys.path.insert(0, str(UPDATER))
    from n3w_t1_core_updater_host import LocalHost
    from n3w_t1_core_updater_product_intent import ProductIntents
    from n3w_t1_core_updater_release_contract import read_accepted_release, release_runtime_sha256
    from n3w_t1_core_updater_v2 import MultiComponentCoreUpdater
    from n3w_t1_core_updater_v2_common import canonical, sha256_bytes
    from n3w_t1_core_updater_v2_state import V2StateStore

    store = V2StateStore()
    require(store.root.is_dir() and not store.root.is_symlink(), "state_root_missing")
    host = LocalHost()
    with store.lock():
        records = store.require_idle()
        require(not ProductIntents(store).pending(), "product_intent_pending")
        host.assert_component_upgradeable("broker")
        snapshot = host.inspect_v2()
        observed = {}
        for name, expected in EXPECTED.items():
            runtime = snapshot["runtime"][name]
            require((runtime["image_ref"], runtime["image_id"]) == expected and runtime["platform"] == "linux/arm64"
                    and snapshot["image_binding_modes"][name] == "dynamic", f"runtime_drift_{name}")
            observed[name] = {field: runtime[field] for field in ("image_ref", "image_id", "platform")}
        accepted = read_accepted_release(store.root / "signed-releases")
        require(accepted["release_id"] == ACCEPTED_RELEASE, "accepted_release_drift")
        runtime_sha = release_runtime_sha256(accepted, snapshot)
        baseline = MultiComponentCoreUpdater(host, store).baseline()
        return {
            "status": "BROKER_PREFLIGHT_PASS",
            "running": observed,
            "accepted_release_id": accepted["release_id"],
            "accepted_runtime_sha256": runtime_sha,
            "baseline_sha256": sha256_bytes(canonical(baseline)),
            "previous_broker_runtime_id_if_cached": host.image_id(PREVIOUS_BROKER),
            "previous_broker_archive": existing_archive(),
            "docker_free_bytes": host.image_storage_available_bytes(),
            "state_free_bytes": host.root_available_bytes(store.root),
            "mqtt_authenticated": snapshot["mqtt_authenticated"],
            "homeassistant_http_status": snapshot["homeassistant_http_status"],
            "broker_last_state": records["broker"]["status"] if records["broker"] else None,
        }


if __name__ == "__main__":
    try:
        result = inspect_baseline()
    except (OSError, RuntimeError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as error:
        reason = str(error)
        if re.fullmatch(r"[A-Za-z0-9_.:-]{1,100}", reason) is None:
            reason = type(error).__name__
        result = {"status": "STOP", "reason": reason}
    print(json.dumps(result, sort_keys=True, indent=2))
    raise SystemExit(0 if result["status"] == "BROKER_PREFLIGHT_PASS" else 1)
