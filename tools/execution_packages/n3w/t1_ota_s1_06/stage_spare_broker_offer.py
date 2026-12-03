#!/usr/bin/env python3
"""Check a signed offline Broker package or publish its offer on the spare T1."""

from __future__ import annotations

import argparse
import base64
from dataclasses import asdict
from hashlib import sha256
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
RETEST_CONFIRMATION = "S1_06_STAGE_SPARE_BROKER_2_1_2_RETEST"
LAB_CONFIRMATION = "S1_06_STAGE_BROKER_RETEST_WITH_TEMPORARY_TRUST"
LAB_RESTORE = "S1_06_RESTORE_BROKER_RETEST_TRUST"
LAB_KEY_FILE = "spare-broker-retest-public-key.json"
LAB_ORIGIN = "https://ota.s1-06.invalid/offline"
RETEST_SCOPE = "s1-06-spare-t1-broker-local-ota-retest"
RETEST_RECOVERY_SHA = "5be82d4e9868fbcfc7ef63c991c06152c43ae6e227b4ce9dc036d25f3e756c28"
OLD_OFFER = "f3ade8ef310826f7c73cffac5085bf8addfc08bd0b132ada0891be377b63c649"
OLD_TRANSACTION = "7763780392ab709cc4e8de912ca22193c4dfee428a61226f00f7fc5d1784990f"
OLD_RELEASE = "bd68bbf0d165d5f995d019d66448a19a6d1b03f7c85c8d581a2ccc82d6468075"
OLD_MANIFEST = "7f322c2451a6b048dce933a6e0c22d9b6ed568f1854a252e3e52e5f9d81cc229"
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


def read_retest_history(store, product, broker_record: dict | None) -> dict:
    from n3w_t1_core_updater_ha_ipc import SIGNED_INDEX_STATE, read_signed_index
    from n3w_t1_core_updater_release_contract import require_private_release_directory

    authority = store.root / "signed-releases"
    for path in (authority, authority / "broker", authority / "manager"):
        require_private_release_directory(path)
    require(set(item.name for item in authority.iterdir()) == {
        "trust.json", "accepted-release.json", "manager", "manager-product-approval.json", "broker", APPROVAL_FILE,
    }, "unexpected_prior_release_state")
    journal = product._journal()
    entry = journal["offers"].get(f"broker:{OLD_OFFER}")
    require(entry is not None and entry["action"] == "UPGRADE" and entry["state"] == "ROLLED_BACK"
            and entry["transaction"] == OLD_TRANSACTION, "previous_broker_offer_not_rolled_back")
    require(broker_record is not None and broker_record["transaction_id_sha256"] == OLD_TRANSACTION
            and broker_record["status"] == "ROLLED_BACK" and broker_record["phase"] == "B10B_ROLLED_BACK"
            and broker_record["rollback_step"] == "COMPLETED" and broker_record["authorization_consumed"]
            and not broker_record["recovery_required"], "previous_broker_rollback_incomplete")
    pin = broker_record["signed_release"]
    require(pin["release_id"] == OLD_RELEASE and pin["manifest_sha256"] == OLD_MANIFEST,
            "previous_broker_release_mismatch")

    def digest(path: Path) -> str:
        return sha256(protected_file(path).read_bytes()).hexdigest()

    old = authority / "broker"
    require(digest(old / "frontend.json") == entry["digest"]
            and digest(authority / APPROVAL_FILE) == OLD_OFFER
            and digest(old / "release.json") == OLD_MANIFEST
            and digest(old / "index.json") == pin["index_sha256"], "previous_broker_offer_binding_mismatch")
    trust = json.loads(protected_file(authority / "trust.json").read_bytes())
    manager_seq = json.loads(protected_file(authority / "manager/index.json").read_bytes())["sequence"]
    ha_index_path = store.root / SIGNED_INDEX_STATE
    ha_seq = read_signed_index(ha_index_path)["sequence"] if os.path.lexists(ha_index_path) else 0
    sequences = (pin["index_sequence"], manager_seq, ha_seq)
    require(all(type(value) is int and value >= 0 for value in sequences), "invalid_cached_index_sequence")
    return {"trust": trust, "highest_index_sequence": max(sequences)}


def lab_public_key(package: Path, binding: dict) -> bytes | None:
    if "temporary_signer_sha256" not in binding:
        return None
    from n3w_t1_core_updater_release_contract import trust_key

    policy = json.loads((package / LAB_KEY_FILE).read_bytes())
    require(set(policy) == {"public_key_der_base64"} and binding.get("scope") == RETEST_SCOPE,
            "unexpected_temporary_signer_policy")
    public = trust_key(policy["public_key_der_base64"])
    require(sha256(public).hexdigest() == binding["temporary_signer_sha256"], "temporary_signer_binding_mismatch")
    return public


def verify_spare_host(retest: bool) -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import spare_manager_preflight as preflight

    fingerprint = subprocess.check_output(
        ("/usr/bin/ssh-keygen", "-lf", "/etc/ssh/ssh_host_ed25519_key.pub", "-E", "sha256"),
        text=True, timeout=10,
    ).split()[1]
    require(fingerprint == preflight.HOST_FINGERPRINT, "spare_t1_fingerprint_mismatch")
    if retest:
        preflight.UPDATER_SHA = RETEST_RECOVERY_SHA
    preflight.load_updater()


def check_or_stage(package: Path, publish: bool, *, retest: bool = False) -> dict:
    verify_spare_host(retest)
    from stage_spare_manager_final import PUBLIC_KEY_SHA, SIGNED_FILES, exchange_directories, write_candidate

    from n3w_t1_core_updater_broker import BrokerOtaEngine
    from n3w_t1_core_updater_broker_state import BrokerStateStore
    from n3w_t1_core_updater_host import LocalHost
    from n3w_t1_core_updater_product_intent import APPROVAL_SCHEMA, OFFER_SCHEMA, ProductIntents, _sync_directory
    from n3w_t1_core_updater_release_contract import (
        CHECKER_CAPABILITIES, CHECKER_VERSION, PREPARED_SCHEMA, TRUST_SCHEMA, SignedMetadata,
        read_accepted_release, release_runtime_sha256, require_private_release_directory,
        trust_key, verify_component_release,
    )
    from n3w_t1_core_updater_v2 import MultiComponentCoreUpdater
    from n3w_t1_core_updater_v2_common import ComponentTarget, UpgradeBaseline, canonical, sha256_bytes
    from n3w_t1_core_updater_v2_state import V2StateStore

    target = ComponentTarget.load(package / "target.json")
    archive = package / "broker-arm64.tar"
    binding = json.loads((package / "binding.json").read_bytes())
    lab_key = lab_public_key(package, binding)
    metadata = {name: (package / name).read_bytes() for name in SIGNED_FILES}
    host, store = LocalHost(), V2StateStore()
    product = ProductIntents(store)
    authority = store.root / "signed-releases"
    require_private_release_directory(store.root)
    require_private_release_directory(authority)

    with store.lock():
        records = store.require_idle()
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
        signer = sha256_bytes(key)
        if lab_key is not None:
            require(retest and set(trust) == {"schema", "base_url", "minimum_index_sequence", "public_key_der_base64"}
                    and trust["schema"] == TRUST_SCHEMA and trust["base_url"] == LAB_ORIGIN,
                    "temporary_signer_requires_offline_spare_trust")
            require(signer in (PUBLIC_KEY_SHA, binding["temporary_signer_sha256"]), "dedicated_test_signer_mismatch")
            trust_raw = canonical({**trust, "public_key_der_base64": base64.b64encode(lab_key).decode()})
            key = lab_key
        else:
            require(signer == PUBLIC_KEY_SHA, "dedicated_test_signer_mismatch")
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
        if retest:
            require(release.pin.release_id != OLD_RELEASE and release.pin.manifest_sha256 != OLD_MANIFEST
                    and binding.get("baseline_sha256") == baseline_sha
                    and binding.get("index_sequence") == release.pin.index_sequence,
                    "retest_candidate_binding_mismatch")
        approval = canonical({"schema": APPROVAL_SCHEMA, "manifest_sha256": release.pin.manifest_sha256,
                              "expires_at_unix": release.expires_at_unix,
                              "target": target.public(), "baseline": baseline_doc})
        approval_id = sha256_bytes(approval)
        report = {"status": "SIGNED_BROKER_RELEASE_VERIFIED", "component": "broker", "target_image": TARGET,
                  "release_id": release.pin.release_id, "manifest_sha256": release.pin.manifest_sha256,
                  "expires_at_unix": release.expires_at_unix}
        if lab_key is not None:
            report["temporary_signer_sha256"] = binding["temporary_signer_sha256"]
        if publish:
            report.update(status="READY_FOR_HA_UPGRADE", next_action="UPGRADE", offer_id=approval_id)
        approval_path = authority / APPROVAL_FILE
        same_approval = approval_path.exists() and protected_file(approval_path).read_bytes() == approval
        if same_approval or not retest and approval_path.exists():
            offer = product._offer("broker")
            require(offer.pin == release.pin and offer.offer_id == approval_id
                    and product._next(offer, product._journal(), None) == "UPGRADE",
                    "existing_broker_offer_conflict")
            require(BrokerOtaEngine(host, BrokerStateStore(store.root)).check_candidate(
                target, baseline, offer.directory / "archive.tar",
            ) == release.pin.release_id, "existing_broker_candidate_mismatch")
            if lab_key is not None:
                report["prior_trust_backup"] = json.loads(
                    protected_file(offer.directory / "prior-trust-backup.json").read_bytes()
                )["directory"]
            return report
        if lab_key is not None:
            require(signer == PUBLIC_KEY_SHA, "temporary_signer_already_in_use")
        if retest:
            history = read_retest_history(store, product, records["broker"])
            require(release.pin.index_sequence > history["highest_index_sequence"], "retest_index_not_new")
        else:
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
            if lab_key is not None and publish:
                files["broker/prior-trust-backup.json"] = canonical({"directory": staging.name})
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
                if lab_key is not None:
                    report["prior_trust_backup"] = staging.name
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


def restore_lab_trust(package: Path, offer_id: str) -> dict:
    verify_spare_host(retest=True)
    from stage_spare_manager_final import PUBLIC_KEY_SHA
    from verify_spare_manager_one_click import inspect_broker_upgrade
    from n3w_t1_core_updater_host import LocalHost
    from n3w_t1_core_updater_product_intent import ProductIntents, _sync_directory
    from n3w_t1_core_updater_release_contract import (
        read_accepted_release, release_runtime_sha256, require_private_release_directory, trust_key,
    )
    from n3w_t1_core_updater_v2_state import V2StateStore

    require(re.fullmatch(r"[a-f0-9]{64}", offer_id) is not None and offer_id != OLD_OFFER,
            "new_broker_offer_id_required")
    binding = json.loads((package / "binding.json").read_bytes())
    lab_key = lab_public_key(package, binding)
    require(lab_key is not None, "temporary_signer_required")
    host, store = LocalHost(), V2StateStore()
    authority = store.root / "signed-releases"
    for path in (store.root, authority, authority / "broker"):
        require_private_release_directory(path)
    with store.lock():
        records = store.require_idle()
        product = ProductIntents(store)
        journal = product._journal()
        require(journal["active"] is None, "product_intent_pending")
        frontend = json.loads(protected_file(authority / "broker/frontend.json").read_bytes())
        require(frontend["offer_id"] == offer_id and frontend["release_id"] == binding["release_id"]
                and sha256(protected_file(authority / APPROVAL_FILE).read_bytes()).hexdigest() == offer_id,
                "unexpected_retest_offer")
        entry = journal["offers"].get(f"broker:{offer_id}")
        if entry is not None and entry["state"] == "REJECTED":
            record = records["broker"]
            require(record is None or record["transaction_id_sha256"] != entry["transaction"]
                    or not record["authorization_consumed"], "rejected_retest_consumed_authorization")
            snapshot = host.inspect_v2()
            accepted = read_accepted_release(authority)
            require(accepted["release_id"] == PREDECESSOR and
                    release_runtime_sha256(accepted, snapshot) == PREDECESSOR_RUNTIME,
                    "rejected_retest_baseline_changed")
        elif entry is not None:
            receipt = inspect_broker_upgrade(store, product, host, offer_id=offer_id,
                                             release_id=binding["release_id"], manifest_sha=binding["manifest_sha256"])
            require(receipt["status"] in ("COMMITTED", "ROLLED_BACK"), "retest_not_terminal")
        backup = json.loads(protected_file(authority / "broker/prior-trust-backup.json").read_bytes())["directory"]
        require(re.fullmatch(r"\.s1-06-broker-[a-z0-9_]{8}", backup) is not None, "invalid_trust_backup_path")
        baseline_authority = store.root / backup / "signed-releases"
        for path in (baseline_authority.parent, baseline_authority):
            require_private_release_directory(path)
        require(sha256(protected_file(baseline_authority / APPROVAL_FILE).read_bytes()).hexdigest() == OLD_OFFER,
                "trust_backup_broker_offer_mismatch")
        original = protected_file(baseline_authority / "trust.json").read_bytes()
        saved = json.loads(original)
        require(sha256(trust_key(saved["public_key_der_base64"])).hexdigest() == PUBLIC_KEY_SHA
                and saved["base_url"] == LAB_ORIGIN, "trust_backup_signer_mismatch")
        active = protected_file(authority / "trust.json").read_bytes()
        if active != original:
            current = json.loads(active)
            require(trust_key(current["public_key_der_base64"]) == lab_key
                    and {**current, "public_key_der_base64": saved["public_key_der_base64"]} == saved,
                    "temporary_trust_changed")
            fd, name = tempfile.mkstemp(prefix=".restore-trust-", dir=authority)
            temporary = Path(name)
            try:
                with os.fdopen(fd, "wb") as out:
                    out.write(original)
                    out.flush()
                    os.fsync(out.fileno())
                temporary.replace(authority / "trust.json")
                _sync_directory(authority)
            finally:
                temporary.unlink(missing_ok=True)
        require(protected_file(authority / "trust.json").read_bytes() == original, "trust_restore_readback_failed")
        return {"status": "ORIGINAL_TEST_TRUST_RESTORED", "offer_id": offer_id,
                "trusted_signer_sha256": PUBLIC_KEY_SHA}


def main() -> int:
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--check", action="store_true")
    modes.add_argument("--confirm", choices=[CONFIRMATION, RETEST_CONFIRMATION, LAB_CONFIRMATION])
    modes.add_argument("--restore-trust", nargs=2, metavar=("CONFIRMATION", "OFFER_ID"))
    args = parser.parse_args()
    try:
        require(os.geteuid() == 0 and platform.machine() == "aarch64", "root_arm64_required")
        package = Path(__file__).resolve().parent
        binding = json.loads((package / "binding.json").read_bytes())
        retest = binding.get("scope") == RETEST_SCOPE
        if args.confirm:
            expected = LAB_CONFIRMATION if "temporary_signer_sha256" in binding else (
                RETEST_CONFIRMATION if retest else CONFIRMATION
            )
            require(args.confirm == expected, "confirmation_scope_mismatch")
        if args.restore_trust:
            confirmation, offer_id = args.restore_trust
            require(confirmation == LAB_RESTORE and retest, "confirmation_scope_mismatch")
            result = restore_lab_trust(package, offer_id)
        else:
            result = check_or_stage(package, publish=bool(args.confirm), retest=retest)
    except (RuntimeError, OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as error:
        reason = str(error)
        if re.fullmatch(r"[A-Za-z0-9_.:-]{1,120}", reason) is None:
            reason = type(error).__name__
        result = {"status": "STOP", "reason": reason}
    print(json.dumps(result, sort_keys=True, indent=2))
    return int(result["status"] == "STOP")


if __name__ == "__main__":
    raise SystemExit(main())
