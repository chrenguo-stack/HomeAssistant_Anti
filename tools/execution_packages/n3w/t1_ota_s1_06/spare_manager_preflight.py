#!/usr/bin/env python3
"""Read-only checks for the first locally delivered S1-06 Manager candidate."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

UPDATER = Path("/opt/n3w-t1-core-updater/ha-recovery.pyz")
UPDATER_SHA = "8de14e2e5a63ce382dfa340e6c3d2196e36a16a64604a50a05dd6301aa50eb99"
HOST_FINGERPRINT = "SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE"
BRIDGE = "local/greenhouse-manager:fresh-025556e355aa"
ARCHIVE_SHA = "51bbd6367f5b9266036ffda6b3936d9f329c866f8058aad64f4775b0e98e9de2"
ARCHIVE_BYTES = 62_977_536
CONFIG_DIGEST = "sha256:bc6d365ba11df8958c19f2b4b053c575b2fe3066bbea7d1f8c708317fd51bfad"
EXPECTED = {
    "manager": ("local/greenhouse-manager:fresh-1cae18039eee",
                "sha256:c4bcb441de0554ebb20e3feb2b98a65cc435750539a2c951eb7be710ff191221",
                "16f4ce7417c632ebd0e7bb7bfcd50a953d68565bc10c75b91ba5ced7bd0a6b63"),
    "homeassistant": ("local/n3w-homeassistant:2026.10.4-5881590f",
                      "sha256:31bc185bfa185ed3dddce2f5bab867eb7d4ae96302bfd8b7f839fb0a9d5b7365",
                      "f9fe47b63d7c56131e6db9fdfa80a460e3a6766eedb997c9527183cf19aaa1e9"),
    "broker": ("local/n3w-mosquitto:2.1.4-5d96ab48",
               "sha256:77c0c69f40d3e57b7f4d964188e4fa8b280af80a7894fbdb3cfeb4b5e7f5657b",
               "b4e002c7eb494812629b1a99d7e53b712d5f2239460c99334556976b6fdad492"),
}


class PreflightError(RuntimeError):
    pass


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise PreflightError(reason)


def load_updater() -> None:
    metadata = UPDATER.lstat()
    require(stat.S_ISREG(metadata.st_mode) and metadata.st_uid == 0
            and (metadata.st_mode & 0o022) == 0, "installed_updater_metadata_invalid")
    require(hashlib.sha256(UPDATER.read_bytes()).hexdigest() == UPDATER_SHA,
            "installed_updater_digest_mismatch")
    sys.path.insert(0, str(UPDATER))


def verify_archive(path: Path) -> int:
    from n3w_t1_portable_image_identity import parse_verified_load_archive

    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as archive:
        metadata = os.fstat(archive.fileno())
        require(stat.S_ISREG(metadata.st_mode) and metadata.st_size == ARCHIVE_BYTES,
                "candidate_archive_size_invalid")
        hasher = hashlib.sha256()
        for block in iter(lambda: archive.read(1024 * 1024), b""):
            hasher.update(block)
        digest = hasher.hexdigest()
        require(digest == ARCHIVE_SHA, "candidate_archive_digest_mismatch")
        archive.seek(0)
        layer_sizes: list[int] = []
        identity = parse_verified_load_archive(
            archive, archive_sha256=digest, archive_size_bytes=metadata.st_size,
            expected_tag=BRIDGE, unpacked_sizes=layer_sizes,
        )
        require(identity.config_digest == CONFIG_DIGEST, "candidate_image_config_mismatch")
    return max(ARCHIVE_BYTES, sum(layer_sizes))


def verify_snapshot(snapshot: dict) -> None:
    for name, expected in EXPECTED.items():
        image = snapshot["runtime"][name]
        observed = image["image_ref"], image["image_id"], image["runtime_contract_sha256"]
        require(observed == expected and image["platform"] == "linux/arm64"
                and snapshot["image_bindings"][name] == expected[0]
                and snapshot["image_binding_modes"][name] == "dynamic",
                f"predecessor_runtime_drift_{name}")


def inspect_spare(archive: Path) -> dict:
    from n3w_t1_core_updater_ha_recovery_startup import LocalHaPredecessorRuntime
    from n3w_t1_core_updater_product_intent import ProductIntents
    from n3w_t1_core_updater_v2 import MultiComponentCoreUpdater
    from n3w_t1_core_updater_v2_common import canonical, sha256_bytes
    from n3w_t1_core_updater_v2_state import V2StateStore

    fingerprint = subprocess.check_output(
        ("/usr/bin/ssh-keygen", "-lf", "/etc/ssh/ssh_host_ed25519_key.pub", "-E", "sha256"),
        text=True, timeout=10,
    ).split()[1]
    require(fingerprint == HOST_FINGERPRINT, "spare_t1_fingerprint_mismatch")
    docker_required = verify_archive(archive)
    host = LocalHaPredecessorRuntime()
    store = V2StateStore()
    require(store.root.is_dir() and not store.root.is_symlink(), "state_root_missing")
    with store.lock():
        store.require_idle()
        require(not ProductIntents(store).pending(), "product_intent_pending")
        authority = store.root / "signed-releases"
        require(not authority.is_symlink() and (not authority.exists() or authority.is_dir()),
                "signed_material_path_invalid")
        require(not authority.exists() or not any(authority.iterdir()), "signed_material_already_present")
        verify_snapshot(host.inspect_v2())
        host.assert_mutation_safe("manager")
        host.assert_component_upgradeable("manager")
        target_present = host.image_id(BRIDGE) is not None
        if target_present:
            host.verify_image_archive(BRIDGE, archive, ARCHIVE_SHA)
        baseline = MultiComponentCoreUpdater(host, store).baseline()
        verify_snapshot(host.inspect_v2())
        docker_free = host.image_storage_available_bytes()
        state_free = shutil.disk_usage(store.root).free
        require(target_present or docker_free >= docker_required, "docker_image_capacity_insufficient")
        require(state_free >= ARCHIVE_BYTES, "local_release_cache_capacity_insufficient")
    return {
        "status": "PREFLIGHT_PASS", "mutation": False,
        "candidate_image": BRIDGE, "candidate_archive_sha256": ARCHIVE_SHA,
        "baseline_sha256": sha256_bytes(canonical(baseline)),
        "target_already_loaded": target_present,
        "docker_required_bytes": 0 if target_present else docker_required, "docker_free_bytes": docker_free,
        "state_free_bytes": state_free,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    try:
        require(os.geteuid() == 0 and platform.machine() == "aarch64", "root_arm64_required")
        load_updater()
        result = inspect_spare(args.archive)
    except (OSError, RuntimeError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as error:
        reason = str(error)
        if re.fullmatch(r"[A-Za-z0-9_.:-]{1,100}", reason) is None:
            reason = type(error).__name__
        print(json.dumps({"status": "STOP", "reason": reason}, sort_keys=True))
        return 1
    print(json.dumps(result, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
