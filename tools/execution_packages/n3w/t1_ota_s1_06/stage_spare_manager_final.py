#!/usr/bin/env python3
"""Stage the signed final Manager offer on the bound spare T1 for HA one-click."""

from __future__ import annotations

import argparse
import ctypes
from dataclasses import asdict
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time

CONFIRMATION = "S1_06_STAGE_SPARE_MANAGER_592BDEB15B49"
BRIDGE_RELEASE = "0f4787b04728b25dd74ca2599a34bd4080baa2069b2b2a76ff889536230c38c1"
BRIDGE_TRANSACTION = "6d08f04971ce7a20e775c254e94a43443b1df2072104f3f96da8024b38f56325"
BRIDGE_RUNTIME = "sha256:3c05969fa85ea138e9e6abc1e4bebb23616b98d68005d23780e397b9c73ab98a"
PUBLIC_KEY_SHA = "587590500cfcc04f16ba8e72b02fdcbd225a8af6cfbe3fbfb07555d3f08d4352"
FINAL_IMAGE = "local/greenhouse-manager:fresh-592bdeb15b49"
FINAL_TAR_SHA = "bdce6ec84e1e81d3ba48d9d34445712fc125d9c6ee6c663188be98a10ec0294e"
SIGNED_FILES = ("index.json", "index.json.sig", "release.json", "release.json.sig", "compatibility.json")


class StageStop(RuntimeError):
    pass


def require(condition: bool, code: str) -> None:
    if not condition:
        raise StageStop(code)


def exchange_directories(left: Path, right: Path) -> None:
    libc = ctypes.CDLL(None, use_errno=True)
    rename = getattr(libc, "renameat2", None)
    require(rename is not None, "atomic_directory_exchange_unavailable")
    rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    rename.restype = ctypes.c_int
    if rename(-100, os.fsencode(left), -100, os.fsencode(right), 2) != 0:
        raise OSError(ctypes.get_errno(), "atomic_directory_exchange_failed")


def write_candidate(root: Path, files: dict[str, bytes], archive: Path, *, component: str = "manager") -> None:
    from n3w_t1_core_updater_product_intent import _sync_directory

    for relative, raw in files.items():
        with (root / relative).open("xb") as out:
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
    verified_input = os.open(archive, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(verified_input, "rb") as source, (root / component / "archive.tar").open("xb") as out:
        shutil.copyfileobj(source, out, 1024 * 1024)
        out.flush()
        os.fsync(out.fileno())
    _sync_directory(root / component)
    _sync_directory(root)


def stage(package: Path, archive: Path) -> dict:
    sys.path.insert(0, str(package))
    import spare_manager_preflight as preflight

    preflight.load_updater()
    from n3w_t1_core_updater_ha_recovery_startup import LocalHaPredecessorRuntime
    from n3w_t1_core_updater_product_intent import APPROVAL_SCHEMA, OFFER_SCHEMA, ProductIntents, _sync_directory
    from n3w_t1_core_updater_release_contract import (
        CHECKER_CAPABILITIES, CHECKER_VERSION, PREPARED_SCHEMA, LocalComponentInstall,
        SignedMetadata, read_accepted_release, release_runtime_sha256, require_private_release_directory,
        trust_key, verify_component_release,
    )
    from n3w_t1_core_updater_v2 import MultiComponentCoreUpdater
    from n3w_t1_core_updater_v2_common import ComponentTarget, UpgradeBaseline, canonical, sha256_bytes
    from n3w_t1_core_updater_v2_state import V2StateStore

    fingerprint = subprocess.check_output(
        ("/usr/bin/ssh-keygen", "-lf", "/etc/ssh/ssh_host_ed25519_key.pub", "-E", "sha256"),
        text=True, timeout=10,
    ).split()[1]
    require(fingerprint == preflight.HOST_FINGERPRINT, "spare_t1_fingerprint_mismatch")
    target = ComponentTarget.load(package / "target.json")
    manifest = json.loads((package / "release.json").read_bytes())
    binding = json.loads((package / "binding.json").read_bytes())
    metadata = {name: (package / name).read_bytes() for name in SIGNED_FILES}
    host, store = LocalHaPredecessorRuntime(), V2StateStore()
    require(store.root.is_dir() and not store.root.is_symlink(), "state_root_missing")
    authority = store.root / "signed-releases"
    product = ProductIntents(store)

    with store.lock():
        store.require_idle()
        require(not product.pending(), "product_intent_pending")
        record = store.read()
        require(record is not None and record["status"] == "COMMITTED"
                and record["component"] == "manager"
                and record["transaction_id_sha256"] == BRIDGE_TRANSACTION
                and record["target_runtime_image_id"] == BRIDGE_RUNTIME
                and record["signed_release"]["release_id"] == BRIDGE_RELEASE
                and record["authorization_consumed"], "bridge_commit_mismatch")
        require_private_release_directory(authority)
        require_private_release_directory(authority / "manager")
        accepted = read_accepted_release(authority)
        require(accepted == manifest["predecessor"] and accepted["release_id"] == BRIDGE_RELEASE,
                "accepted_predecessor_mismatch")
        trust_raw = (authority / "trust.json").read_bytes()
        trust = json.loads(trust_raw)
        key = trust_key(trust["public_key_der_base64"])
        require(sha256_bytes(key) == PUBLIC_KEY_SHA, "dedicated_test_signer_mismatch")
        release = verify_component_release(
            SignedMetadata(*(metadata[name] for name in SIGNED_FILES[:4])),
            key=key, minimum_sequence=trust["minimum_index_sequence"], updater_version=CHECKER_VERSION,
            updater_capabilities=CHECKER_CAPABILITIES,
        )
        require(release.pin.release_id == binding["release_id"]
                and release.pin.manifest_sha256 == binding["manifest_sha256"]
                and release.predecessor_id == BRIDGE_RELEASE
                and release.archive_sha256 == target.target_archive_sha256 == FINAL_TAR_SHA
                and release.target_image == target.target_image_ref == FINAL_IMAGE,
                "unexpected_final_release")
        snapshot = host.inspect_v2()
        require(release_runtime_sha256(accepted, snapshot) == release.predecessor_runtime_sha256,
                "spare_runtime_changed")
        require(all(snapshot["runtime"][name]["runtime_contract_sha256"] == values[2]
                    for name, values in preflight.EXPECTED.items()), "runtime_contract_changed")

        approval_file = "manager-product-approval.json"
        if (authority / approval_file).exists():
            offer = product._offer("manager")
            require(offer.pin == release.pin and product._approved_expiry(offer) > time.time(),
                    "existing_manager_offer_conflict")
            require(product._next(offer, product._journal(), None) == "UPGRADE", "existing_offer_not_ready")
            return receipt(offer, binding)
        require({path.name for path in authority.iterdir()} == {"trust.json", "accepted-release.json", "manager"},
                "unexpected_prior_trust_state")
        updater = MultiComponentCoreUpdater(host, store)
        baseline = UpgradeBaseline.from_document(updater.baseline())
        plan = updater.plan(target, baseline, archive)
        host.require_manager_recovery_guard()
        baseline_sha = sha256_bytes(canonical(baseline.public()))

        approval = canonical({"schema": APPROVAL_SCHEMA, "manifest_sha256": release.pin.manifest_sha256,
                              "expires_at_unix": release.expires_at_unix,
                              "target": target.public(), "baseline": baseline.public()})
        approval_id = sha256_bytes(approval)
        prepared = canonical({"schema": PREPARED_SCHEMA, "release": asdict(release.pin),
                              "target_sha256": sha256_bytes(canonical(target.public())),
                              "baseline_sha256": baseline_sha})
        frontend = canonical({"schema": OFFER_SCHEMA, "offer_id": approval_id, "approval_sha256": approval_id,
                              "expires_at_unix": release.expires_at_unix, "release_id": release.pin.release_id,
                              "target": target.public(), "baseline": baseline.public()})
        files = {f"manager/{name}": raw for name, raw in metadata.items()}
        files.update({"trust.json": trust_raw, "accepted-release.json": canonical(accepted),
                      approval_file: approval, "manager/prepared.json": prepared, "manager/frontend.json": frontend})

        staging = Path(tempfile.mkdtemp(prefix=".s1-06-manager-final-", dir=store.root))
        proposed = staging / "signed-releases"
        proposed.mkdir(mode=0o700)
        (proposed / "manager").mkdir(mode=0o700)
        exchanged = False
        try:
            write_candidate(proposed, files, archive)
            admission = LocalComponentInstall.read(staging, target, baseline_sha, snapshot)
            admission.verify_prepare(target, admission.archive_path(), lambda size: (
                plan["target_image_prestate"] == "PRESENT_AND_EXACT" or host.image_storage_available_bytes() >= size
            ))
            _sync_directory(staging)
            exchange_directories(proposed, authority)
            exchanged = True
            _sync_directory(store.root)
            _sync_directory(staging)
            offer = product._offer("manager")
            require(offer.pin == release.pin and product._next(offer, product._journal(), None) == "UPGRADE",
                    "prepared_product_offer_not_ready")
        except Exception:
            if exchanged:
                exchange_directories(proposed, authority)
                _sync_directory(store.root)
                _sync_directory(staging)
            shutil.rmtree(staging)
            raise
    return receipt(offer, binding)


def receipt(offer, binding: dict) -> dict:
    return {"status": "READY_FOR_HA_UPGRADE", "component": "manager", "next_action": "UPGRADE",
            "target_image": FINAL_IMAGE, "release_id": offer.pin.release_id, "offer_id": offer.offer_id,
            "manifest_sha256": binding["manifest_sha256"], "expires_at_unix": offer.expires_at_unix}


def main() -> int:
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--confirm", required=True)
    args = parser.parse_args()
    try:
        require(os.geteuid() == 0 and platform.machine() == "aarch64", "root_arm64_required")
        require(args.confirm == CONFIRMATION, "explicit_confirmation_required")
        result = stage(Path(__file__).resolve().parent, args.archive)
    except (RuntimeError, OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as error:
        reason = str(error)
        if re.fullmatch(r"[A-Za-z0-9_.:-]{1,120}", reason) is None:
            reason = type(error).__name__
        result = {"status": "STOP", "reason": reason}
    print(json.dumps(result, sort_keys=True, indent=2))
    return 0 if result["status"] == "READY_FOR_HA_UPGRADE" else 1


if __name__ == "__main__":
    raise SystemExit(main())
