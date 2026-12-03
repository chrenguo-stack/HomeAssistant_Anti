#!/usr/bin/env python3
"""One-time, offline Manager bridge install using the spare T1's existing updater."""

from __future__ import annotations

import argparse
from dataclasses import asdict
import hashlib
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
import zipfile

BUNDLE_SHA = "68dc21a9c4a59e4089a865ddedaab3bfec75238c96f211f6b683dfd1248a96ad"
RELEASE_ID = "0f4787b04728b25dd74ca2599a34bd4080baa2069b2b2a76ff889536230c38c1"
AUTH_ID = "N3W_T1_CORE_UPDATER_S1_06_SPARE_MANAGER_BRIDGE_0F4787B0"
CONFIRMATION = "S1_06_INSTALL_SPARE_MANAGER_025556E355AA"
TRUST_FILES = ("trust.json",)
RELEASE_FILES = ("index.json", "index.json.sig", "release.json", "release.json.sig", "compatibility.json")


class BridgeStop(RuntimeError):
    pass


def require(condition: bool, code: str) -> None:
    if not condition:
        raise BridgeStop(code)


def authenticate_bundle(bundle: Path) -> dict[str, bytes]:
    require(bundle.is_file() and not bundle.is_symlink(), "bundle_missing")
    raw = bundle.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == BUNDLE_SHA, "bundle_sha256_mismatch")
    with zipfile.ZipFile(bundle) as files:
        return {name: files.read(name) for name in (
            *TRUST_FILES, *RELEASE_FILES, "binding.json", "target.json",
        )}


def copy_archive(source: Path, destination: Path) -> None:
    descriptor = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as original, destination.open("xb") as copied:
        shutil.copyfileobj(original, copied, 1024 * 1024)
        copied.flush()
        os.fsync(copied.fileno())


def installed_receipt(store, host, release_pin, transaction_id, manifest: dict) -> dict | None:
    from n3w_t1_core_updater_product_intent import ProductIntents
    from n3w_t1_core_updater_release_contract import committed_component_release, read_accepted_release
    from n3w_t1_core_updater_v2_common import sha256_bytes
    import spare_manager_preflight as preflight

    record = store.read()
    if record is None or (record.get("signed_release") or {}).get("release_id") != RELEASE_ID:
        return None
    require(record["signed_release"] == asdict(release_pin)
            and (transaction_id is None or record["transaction_id_sha256"] == transaction_id)
            and record["component"] == "manager"
            and record["authorization_consumed"]
            and record["authorization_id_sha256"] == sha256_bytes(AUTH_ID.encode()),
            "bridge_transaction_receipt_mismatch")
    require(record["status"] in {"COMMITTED", "ROLLED_BACK"}, "bridge_transaction_pending")
    directory = store.root / "signed-releases"
    snapshot = host.inspect_v2()
    accepted = read_accepted_release(directory)
    if record["status"] == "COMMITTED":
        after = committed_component_release(directory / "manager", record, snapshot)
        require(accepted in (manifest["predecessor"], after), "existing_accepted_release_conflict")
        if accepted != after:
            ProductIntents(store)._write_document(directory / "accepted-release.json", after)
    else:
        preflight.verify_snapshot(snapshot)
        require(accepted == manifest["predecessor"], "rollback_accepted_release_conflict")
    return {
        "status": record["status"],
        "release_id": RELEASE_ID,
        "accepted_release_id": read_accepted_release(directory)["release_id"],
        "transaction_id_sha256": record["transaction_id_sha256"],
        "running_image_ids": {name: facts["image_id"] for name, facts in snapshot["runtime"].items()},
        "running_manager": snapshot["image_bindings"]["manager"],
    }


def write_cache(directory: Path, documents: dict[str, bytes], archive: Path, authorization: dict, prepared: dict) -> None:
    from n3w_t1_core_updater_product_intent import _sync_directory
    from n3w_t1_core_updater_v2_common import canonical

    component = directory / "manager"
    component.mkdir(mode=0o700, parents=True)
    os.chmod(directory, 0o700)
    global_docs = {"trust.json": documents["trust.json"],
                   "accepted-release.json": canonical(json.loads(documents["release.json"])["predecessor"])}
    local_docs = {name: documents[name] for name in RELEASE_FILES}
    local_docs.update({"prepared.json": canonical(prepared),
                       "install-authorization.json": canonical(authorization)})
    for target, files in ((directory, global_docs), (component, local_docs)):
        for name, content in files.items():
            with (target / name).open("xb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
    copy_archive(archive, component / "archive.tar")
    _sync_directory(component)
    _sync_directory(directory)


def verify_cache_matches(directory: Path, documents: dict[str, bytes], prepared: dict, authorization: dict) -> None:
    from n3w_t1_core_updater_release_contract import require_private_release_directory
    from n3w_t1_core_updater_v2_common import canonical

    component = directory / "manager"
    for folder in (directory, component):
        require_private_release_directory(folder)
    require(set(item.name for item in directory.iterdir())
            == {"trust.json", "accepted-release.json", "manager"}, "unexpected_test_trust_state")
    require(set(item.name for item in component.iterdir())
            == {*RELEASE_FILES, "archive.tar", "prepared.json", "install-authorization.json"},
            "unexpected_manager_cache_state")
    for name in TRUST_FILES:
        require((directory / name).read_bytes() == documents[name], "existing_test_trust_mismatch")
    for name in RELEASE_FILES:
        require((component / name).read_bytes() == documents[name], "existing_manager_cache_mismatch")
    require((component / "prepared.json").read_bytes() == canonical(prepared), "prepared_transaction_changed")
    existing = json.loads((component / "install-authorization.json").read_bytes())
    require(existing == {**authorization, "expires_at_unix": existing["expires_at_unix"]}
            and type(existing["expires_at_unix"]) is int
            and time.time() < existing["expires_at_unix"] <= authorization["expires_at_unix"],
            "existing_install_grant_changed_or_expired")


def perform_install(bundle: Path, archive: Path) -> dict:
    documents = authenticate_bundle(bundle)
    sys.path.insert(0, str(bundle))
    import spare_manager_preflight as preflight

    preflight.load_updater()
    from n3w_t1_core_updater_ha_recovery_startup import LocalHaPredecessorRuntime
    from n3w_t1_core_updater_product_intent import ProductIntents, _sync_directory
    from n3w_t1_core_updater_release_contract import (
        AUTHORIZATION_SCHEMA, CHECKER_CAPABILITIES, CHECKER_VERSION, PREPARED_SCHEMA,
        LocalComponentInstall, SignedMetadata, trust_key, verify_component_release,
    )
    from n3w_t1_core_updater_v2 import MultiComponentCoreUpdater
    from n3w_t1_core_updater_v2_common import (
        APPLY_CONFIRMATION_V2, ComponentTarget, UpgradeBaseline, canonical, sha256_bytes,
    )
    from n3w_t1_core_updater_v2_state import V2StateStore

    fingerprint = subprocess.check_output(
        ("/usr/bin/ssh-keygen", "-lf", "/etc/ssh/ssh_host_ed25519_key.pub", "-E", "sha256"),
        text=True, timeout=10,
    ).split()[1]
    require(fingerprint == preflight.HOST_FINGERPRINT, "spare_t1_fingerprint_mismatch")
    binding = json.loads(documents["binding.json"])
    manifest = json.loads(documents["release.json"])
    policy = json.loads(documents["trust.json"])
    target = ComponentTarget.from_document(json.loads(documents["target.json"]))
    key = trust_key(policy["public_key_der_base64"])
    release = verify_component_release(
        SignedMetadata(*(documents[name] for name in RELEASE_FILES[:4])),
        key=key, minimum_sequence=policy["minimum_index_sequence"], updater_version=CHECKER_VERSION,
        updater_capabilities=CHECKER_CAPABILITIES,
    )
    require(release.pin.release_id == binding["release_id"] == RELEASE_ID
            and release.pin.manifest_sha256 == binding["manifest_sha256"]
            and sha256_bytes(key) == binding["public_key_spki_sha256"]
            and target.target_image_ref == release.target_image == preflight.BRIDGE,
            "unexpected_bridge_release")
    host, store = LocalHaPredecessorRuntime(), V2StateStore()
    require(store.root.is_dir() and not store.root.is_symlink(), "state_root_missing")
    updater = MultiComponentCoreUpdater(host, store)
    authority = store.root / "signed-releases"

    with store.lock():
        store.require_idle()
        require(not ProductIntents(store).pending(), "product_intent_pending")
        receipt = installed_receipt(store, host, release.pin, None, manifest)
        if receipt is not None:
            return receipt
        snapshot = host.inspect_v2()
        preflight.verify_snapshot(snapshot)
        baseline = UpgradeBaseline.from_document(updater.baseline())
        baseline_sha = sha256_bytes(canonical(baseline.public()))
        require(baseline_sha == binding["baseline_sha256"], "spare_baseline_changed_since_preflight")
        plan = updater.plan(target, baseline, archive)
        host.require_manager_recovery_guard()
        capacity = lambda required: (plan["target_image_prestate"] == "PRESENT_AND_EXACT"
                                     or host.image_storage_available_bytes() >= required)
        prepared = {
            "schema": PREPARED_SCHEMA, "release": asdict(release.pin),
            "target_sha256": sha256_bytes(canonical(target.public())), "baseline_sha256": baseline_sha,
        }
        transaction_id = sha256_bytes(canonical(prepared))
        authorization = {
            "schema": AUTHORIZATION_SCHEMA, "transaction_id": transaction_id,
            "release": asdict(release.pin), "intent_sha256": sha256_bytes(AUTH_ID.encode()),
            "expires_at_unix": min(release.expires_at_unix, int(time.time()) + 1800),
        }
        require(not store.was_authorization_consumed(authorization["intent_sha256"]), "install_grant_consumed")
        require(not authority.is_symlink(), "invalid_test_trust_path")
        if authority.exists() and any(authority.iterdir()):
            verify_cache_matches(authority, documents, prepared, authorization)
        else:
            with tempfile.TemporaryDirectory(prefix=".s1-06-manager-stage-", dir=store.root) as staging:
                scratch = Path(staging)
                proposed = scratch / "signed-releases"
                write_cache(proposed, documents, archive, authorization, prepared)
                admission = LocalComponentInstall.read(scratch, target, baseline_sha, snapshot)
                admission.verify_prepare(target, admission.archive_path(), capacity)
                proposed.replace(authority)
                _sync_directory(store.root)
                _sync_directory(scratch)
        admission = LocalComponentInstall.read(store.root, target, baseline_sha, snapshot)
        require(admission.transaction_id == transaction_id, "prepared_transaction_changed")
        admission.verify_prepare(target, admission.archive_path(), capacity)

    try:
        result = updater.apply(
            target, baseline, admission.archive_path(), confirmation=APPLY_CONFIRMATION_V2,
            authorization_id=AUTH_ID, expected_release_id=RELEASE_ID,
        )
    except (OSError, RuntimeError, subprocess.SubprocessError):
        with store.lock():
            receipt = installed_receipt(store, host, release.pin, transaction_id, manifest)
        if receipt is not None:
            return receipt
        raise

    with store.lock():
        receipt = installed_receipt(store, host, release.pin, transaction_id, manifest)
        if receipt is not None:
            return receipt
    return {"status": "RECOVERY_PENDING", "engine_status": result["transaction_status"],
            "transaction_id_sha256": transaction_id}


def main() -> int:
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--confirm", required=True)
    args = parser.parse_args()
    try:
        require(os.geteuid() == 0 and platform.machine() == "aarch64", "root_arm64_required")
        require(args.confirm == CONFIRMATION, "explicit_confirmation_required")
        result = perform_install(args.bundle, args.archive)
    except (OSError, RuntimeError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as error:
        reason = str(error)
        if re.fullmatch(r"[A-Za-z0-9_.:-]{1,100}", reason) is None:
            reason = type(error).__name__
        result = {"status": "STOP", "reason": reason}
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["status"] == "COMMITTED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
