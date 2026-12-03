#!/usr/bin/env python3
"""Check a signed offline Broker package or publish its offer on the spare T1."""

from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import os
from pathlib import Path
import platform
import re
import shutil
import stat
import subprocess
import sys
import tempfile

CONFIRMATION = "S1_06_STAGE_SPARE_BROKER_2_1_2"
PREDECESSOR_TRANSACTION = "35592becd2acbab3c942505c53e5868712d70e3a7bcd95c163441984c980a746"
PREDECESSOR = "e7099fd45db5e7cb646ecf454dc1a572517ccea7c26fcb2326984675a8b9d775"
PREDECESSOR_RUNTIME = "04fd66671b29988729997c968c1b06676a1913aa9a07d91e1479e04fa31b2e39"
TARGET = "local/n3w-mosquitto:2.1.2-3184566d"
TARGET_ARCHIVE_SHA = "5992cfb4105f31eb80c9f220bc1ae2c6ab6506b8f4b685ccfb74df17865879b6"
APPROVAL_FILE = "broker-product-approval.json"


def require(condition: bool, code: str) -> None:
    if not condition:
        raise RuntimeError(code)


def protected_file(path: Path) -> Path:
    details = path.lstat()
    require(stat.S_ISREG(details.st_mode) and details.st_uid == os.geteuid()
            and details.st_mode & 0o077 == 0 and details.st_nlink == 1, "release_authority_file_invalid")
    return path


def copy_protected_file(source: Path, destination: Path) -> None:
    with protected_file(source).open("rb") as old, destination.open("xb") as new:
        shutil.copyfileobj(old, new, 1024 * 1024)
        new.flush()
        os.fsync(new.fileno())


def check_or_stage(package: Path, publish: bool) -> dict:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from spare_manager_preflight import HOST_FINGERPRINT, load_updater
    from stage_spare_manager_final import PUBLIC_KEY_SHA, SIGNED_FILES, exchange_directories, write_candidate

    load_updater()
    from n3w_t1_core_updater_broker import BrokerOtaEngine
    from n3w_t1_core_updater_broker_state import BrokerStateStore
    from n3w_t1_core_updater_host import LocalHost
    from n3w_t1_core_updater_product_intent import APPROVAL_SCHEMA, OFFER_SCHEMA, ProductIntents, _sync_directory
    from n3w_t1_core_updater_release_contract import (
        CHECKER_CAPABILITIES, CHECKER_VERSION, PREPARED_SCHEMA, SignedMetadata,
        read_accepted_release, release_runtime_sha256, require_private_release_directory,
        trust_key, verify_component_release,
    )
    from n3w_t1_core_updater_v2 import MultiComponentCoreUpdater
    from n3w_t1_core_updater_v2_common import ComponentTarget, UpgradeBaseline, canonical, sha256_bytes
    from n3w_t1_core_updater_v2_state import V2StateStore

    fingerprint = subprocess.check_output(
        ("/usr/bin/ssh-keygen", "-lf", "/etc/ssh/ssh_host_ed25519_key.pub", "-E", "sha256"),
        text=True, timeout=10,
    ).split()[1]
    require(fingerprint == HOST_FINGERPRINT, "spare_t1_fingerprint_mismatch")
    target = ComponentTarget.load(package / "target.json")
    archive = package / "broker-arm64.tar"
    binding = json.loads((package / "binding.json").read_bytes())
    metadata = {name: (package / name).read_bytes() for name in SIGNED_FILES}
    host, store = LocalHost(), V2StateStore()
    product = ProductIntents(store)
    authority = store.root / "signed-releases"
    require_private_release_directory(store.root)
    require_private_release_directory(authority)

    with store.lock():
        store.require_idle()
        require(not product.pending(), "product_intent_pending")
        record = store.read()
        require(record is not None and record["status"] == "COMMITTED"
                and record["component"] == "manager" and record["authorization_consumed"]
                and record["transaction_id_sha256"] == PREDECESSOR_TRANSACTION
                and record["signed_release"]["release_id"] == PREDECESSOR, "manager_commit_mismatch")
        accepted = read_accepted_release(authority)
        require(accepted["release_id"] == PREDECESSOR, "accepted_predecessor_mismatch")
        trust_raw = protected_file(authority / "trust.json").read_bytes()
        trust = json.loads(trust_raw)
        key = trust_key(trust["public_key_der_base64"])
        require(sha256_bytes(key) == PUBLIC_KEY_SHA, "dedicated_test_signer_mismatch")
        release = verify_component_release(
            SignedMetadata(*(metadata[name] for name in SIGNED_FILES[:4])),
            key=key, minimum_sequence=trust["minimum_index_sequence"], updater_version=CHECKER_VERSION,
            updater_capabilities=CHECKER_CAPABILITIES,
        )
        require(release.component == target.component == "broker"
                and release.pin.release_id == binding["release_id"]
                and release.pin.manifest_sha256 == binding["manifest_sha256"]
                and release.predecessor_id == PREDECESSOR
                and release.target_image == target.target_image_ref == TARGET
                and release.archive_sha256 == target.target_archive_sha256 == TARGET_ARCHIVE_SHA,
                "unexpected_broker_release")
        snapshot = host.inspect_v2()
        require(release_runtime_sha256(accepted, snapshot) == release.predecessor_runtime_sha256
                == PREDECESSOR_RUNTIME, "spare_runtime_changed")
        baseline = UpgradeBaseline.from_document(MultiComponentCoreUpdater(host, store).baseline())
        baseline_doc = baseline.public()
        baseline_sha = sha256_bytes(canonical(baseline_doc))
        approval = canonical({"schema": APPROVAL_SCHEMA, "manifest_sha256": release.pin.manifest_sha256,
                              "expires_at_unix": release.expires_at_unix,
                              "target": target.public(), "baseline": baseline_doc})
        approval_id = sha256_bytes(approval)
        report = {"status": "SIGNED_BROKER_RELEASE_VERIFIED", "component": "broker", "target_image": TARGET,
                  "release_id": release.pin.release_id, "manifest_sha256": release.pin.manifest_sha256,
                  "expires_at_unix": release.expires_at_unix}
        if publish:
            report.update(status="READY_FOR_HA_UPGRADE", next_action="UPGRADE", offer_id=approval_id)
        if (authority / APPROVAL_FILE).exists():
            offer = product._offer("broker")
            require(offer.pin == release.pin and offer.offer_id == approval_id
                    and product._next(offer, product._journal(), None) == "UPGRADE",
                    "existing_broker_offer_conflict")
            require(BrokerOtaEngine(host, BrokerStateStore(store.root)).check_candidate(
                target, baseline, offer.directory / "archive.tar",
            ) == release.pin.release_id, "existing_broker_candidate_mismatch")
            return report
        require({path.name for path in authority.iterdir()} ==
                {"trust.json", "accepted-release.json", "manager", "manager-product-approval.json"},
                "unexpected_prior_release_state")
        manager_directory = authority / "manager"
        require_private_release_directory(manager_directory)
        previous_files = list(manager_directory.iterdir()) if publish else []
        required = release.archive_size + 128 * 1024
        required += sum(protected_file(item).stat().st_size for item in previous_files)
        parent = store.root if publish else package
        require(host.root_available_bytes(parent) >= required, "candidate_cache_capacity_insufficient")
        staging = Path(tempfile.mkdtemp(prefix=".s1-06-broker-",
                                       dir=parent))
        proposed = staging / "signed-releases"
        exchanged = False
        try:
            proposed.mkdir(mode=0o700)
            (proposed / "broker").mkdir(mode=0o700)
            if publish:
                (proposed / "manager").mkdir(mode=0o700)
                for item in previous_files:
                    copy_protected_file(item, proposed / "manager" / item.name)
                _sync_directory(proposed / "manager")
                copy_protected_file(authority / "manager-product-approval.json",
                                    proposed / "manager-product-approval.json")
            files = {f"broker/{name}": value for name, value in metadata.items()}
            files.update({
                "trust.json": trust_raw,
                "accepted-release.json": protected_file(authority / "accepted-release.json").read_bytes(),
                APPROVAL_FILE: approval,
                "broker/prepared.json": canonical({
                    "schema": PREPARED_SCHEMA, "release": asdict(release.pin),
                    "target_sha256": sha256_bytes(canonical(target.public())), "baseline_sha256": baseline_sha,
                }),
                "broker/frontend.json": canonical({
                    "schema": OFFER_SCHEMA, "offer_id": approval_id, "approval_sha256": approval_id,
                    "expires_at_unix": release.expires_at_unix, "release_id": release.pin.release_id,
                    "target": target.public(), "baseline": baseline_doc,
                }),
            })
            write_candidate(proposed, files, archive, component="broker")
            require(BrokerOtaEngine(host, BrokerStateStore(staging)).check_candidate(
                target, baseline, proposed / "broker/archive.tar",
            ) == release.pin.release_id, "broker_candidate_mismatch")
            if publish:
                _sync_directory(staging)
                exchange_directories(proposed, authority)
                exchanged = True
                _sync_directory(store.root)
                _sync_directory(staging)
                offer = product._offer("broker")
                require(offer.pin == release.pin and offer.offer_id == approval_id
                        and product._next(offer, product._journal(), None) == "UPGRADE",
                        "broker_offer_not_ready")
        except Exception:
            if exchanged:
                exchange_directories(proposed, authority)
                _sync_directory(store.root)
                _sync_directory(staging)
            shutil.rmtree(staging)
            raise
        if not publish:
            shutil.rmtree(staging)
        return report


def main() -> int:
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--check", action="store_true")
    modes.add_argument("--confirm", choices=[CONFIRMATION])
    args = parser.parse_args()
    try:
        require(os.geteuid() == 0 and platform.machine() == "aarch64", "root_arm64_required")
        result = check_or_stage(Path(__file__).resolve().parent, publish=bool(args.confirm))
    except (RuntimeError, OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as error:
        reason = str(error)
        if re.fullmatch(r"[A-Za-z0-9_.:-]{1,120}", reason) is None:
            reason = type(error).__name__
        result = {"status": "STOP", "reason": reason}
    print(json.dumps(result, sort_keys=True, indent=2))
    return int(result["status"] == "STOP")


if __name__ == "__main__":
    raise SystemExit(main())
