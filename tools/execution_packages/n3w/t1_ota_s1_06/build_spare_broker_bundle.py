#!/usr/bin/env python3
"""Package the exact, authorized S1-06 spare T1 Broker OTA release."""

from argparse import ArgumentParser
import base64
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import zipfile

from n3w_t1_core_stack_release import canonical, make_release, release_material, validate_release
from n3w_t1_core_updater_release_contract import (
    CHECKER_CAPABILITIES, CHECKER_VERSION, INDEX_SCHEMA, RELEASE_SCHEMA,
    SignedMetadata, verify_component_release,
)
from n3w_t1_core_updater_v2_common import A1_CLASSIFICATION_SHA256, TARGET_SCHEMA_V2, ComponentTarget
from check_spare_broker_upgrade_baseline import EXPECTED
from stage_spare_broker_offer import (
    LAB_KEY_FILE, PREDECESSOR, PREDECESSOR_RUNTIME, RETEST_RECOVERY_SHA, TARGET, TARGET_ARCHIVE_SHA,
    lab_public_key, require,
)
from stage_spare_manager_final import PUBLIC_KEY_SHA

RETEST_HEAD = "0a70f10298f5ed333744d45dabfc0615bba74db7"
RETEST_SCOPE = "s1-06-spare-t1-broker-local-ota-retest"
EXECUTORS = ("stage_spare_broker_offer.py", "stage_spare_manager_final.py", "spare_manager_preflight.py",
             "verify_spare_manager_one_click.py")
PACKAGE_MEMBERS = {
    "binding.json", "broker-arm64.tar", "compatibility.json", "index.json", "index.json.sig",
    "release.json", "release.json.sig", "target.json", *EXECUTORS,
}

tools = Path(__file__).resolve().parent
source_artifact = {
    "artifact_id": 15698835812,
    "artifact_digest_sha256": "9533148f10aa150585df9aafef6db1a29f88e5b637adeadddfff61e41bc4be0b",
    "artifact_name": "n3w-t1-broker-ota-candidate-2.1.2-3184566d",
}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def emit(directory, name, document):
    path = directory / name
    path.write_bytes(canonical(document))
    return path


def prepare(directory, expires, *, ci_directory, manager_manifest, baseline=None):
    retest = baseline is not None
    sequence = 3
    if retest:
        for name, expected in EXPECTED.items():
            runtime = baseline["running"][name]
            require((runtime["image_ref"], runtime["image_id"]) == expected and runtime["platform"] == "linux/arm64",
                    "unexpected_retest_runtime")
        require(baseline["status"] == "BROKER_PREFLIGHT_PASS"
                and baseline["accepted_release_id"] == PREDECESSOR
                and baseline["accepted_runtime_sha256"] == PREDECESSOR_RUNTIME
                and baseline["recovery_pyz_sha256"] == RETEST_RECOVERY_SHA
                and baseline["trusted_signer_sha256"] == PUBLIC_KEY_SHA
                and baseline["active_transaction"] is False and baseline["pending_product_intent"] is False,
                "unexpected_retest_baseline")
        highest = baseline["highest_observed_index_sequence"]
        minimum = baseline["minimum_index_sequence"]
        require(type(highest) is int and highest >= 3 and type(minimum) is int and minimum > 0,
                "invalid_retest_index_sequence")
        sequence = max(highest + 1, minimum)
    directory.mkdir(mode=0o700)
    archive = ci_directory / "broker-arm64.tar"
    ci = json.loads((ci_directory / "binding.json").read_bytes())
    require(ci["broker"]["image"] == TARGET and ci["broker"]["platform"] == "linux/arm64"
            and ci["broker"]["tar_sha256"] == TARGET_ARCHIVE_SHA == digest(archive.read_bytes())
            and ci["broker"]["tar_size_bytes"] == archive.stat().st_size, "ci_broker_archive_mismatch")
    previous_manifest = json.loads(manager_manifest.read_bytes())
    now = int(time.time())
    require(now < expires <= min(now + 48 * 3600, previous_manifest["expires_at_unix"]),
            "test_release_expiry_out_of_range")
    predecessor = validate_release(previous_manifest["target"])
    require(predecessor["release_id"] == PREDECESSOR and predecessor["stack_version"] == "0.0.3",
            "expected_manager_release_not_found")
    material = release_material(predecessor)
    material["stack_version"] = "0.0.5" if retest else "0.0.4"
    material["components"]["broker"].update(image=TARGET, identity={"kind": "tar_sha256", "sha256": TARGET_ARCHIVE_SHA})
    stack = make_release(material)
    review = {
        "schema": "gh.n3w-t1-core-updater-compatibility/1",
        "component": "broker",
        "mutation_profile": "IMAGE_ONLY_V1",
        "peer_contracts_compatible": True,
        "persistent_schema_compatible": True,
        "rollback_compatible": True,
        "database_migration_required": False,
        "config_migration_required": False,
        "runtime_template_change_required": False,
        "scope": "S1-06 spare T1 isolated local Broker one-click acceptance",
        "basis": [
            "V1.3 BOTA-08 demonstrated both directions between Broker 2.1.4 and 2.1.2 on this spare T1.",
            "Verified ARM64 CI artifact 15698835812 binds the 2.1.2 executable image to an exact archive.",
            "Retains the accepted runtime template, persistent volumes, Manager and Home Assistant identities.",
            "The final Manager and HA authenticate to the existing Broker in EV-20261203-039.",
        ],
        "live_peer_trial_required": True,
    }
    if retest:
        review["basis"].append(f"Recovery source {RETEST_HEAD} builds the installed R2 SHA-256 {RETEST_RECOVERY_SHA}.")
    review_sha = digest(canonical(review))
    emit(directory, "compatibility.json", {"payload": review, "canonical_payload_sha256": review_sha,
                                           "canonicalization": "sorted compact UTF-8 JSON"})
    target = ComponentTarget.from_document({
        "schema": TARGET_SCHEMA_V2, "component": "broker", "mutation_profile": "IMAGE_ONLY_V1",
        "target_image_ref": TARGET, "target_platform": "linux/arm64",
        "target_archive_sha256": TARGET_ARCHIVE_SHA,
        "expected_predecessor_image_ref": predecessor["components"]["broker"]["image"],
        "rollback_compatible": True, "a1_classification_sha256": A1_CLASSIFICATION_SHA256,
        "artifact_identity": source_artifact,
        "compatibility_evidence": {
            "schema": review["schema"], "mutation_profile": review["mutation_profile"],
            "peer_contracts_compatible": True, "persistent_schema_compatible": True,
            "review_evidence_sha256": review_sha,
        },
    })
    emit(directory, "target.json", target.public())
    manifest = emit(directory, "release.json", {
        "schema": RELEASE_SCHEMA, "component": "broker", "expires_at_unix": expires,
        "predecessor": predecessor, "predecessor_runtime_image_ids": {name: values[1] for name, values in EXPECTED.items()},
        "target": stack, "archive": {"path": "broker-2.1.2-3184566d/image.tar", "size_bytes": archive.stat().st_size,
                                           "sha256": TARGET_ARCHIVE_SHA, "platform": "linux/arm64"},
        "compatibility_sha256": review_sha, "minimum_updater_version": CHECKER_VERSION,
        "required_updater_capabilities": sorted(CHECKER_CAPABILITIES),
    })
    index = emit(directory, "index.json", {
        "schema": INDEX_SCHEMA, "sequence": sequence, "expires_at_unix": expires,
        "entries": [{"component": "broker", "release_id": stack["release_id"],
                     "release_path": "broker-2.1.2-3184566d/release.json", "release_sha256": digest(manifest.read_bytes())}],
    })
    binding = {"scope": RETEST_SCOPE if retest else "s1-06-spare-t1-broker-local-ota",
               "release_id": stack["release_id"], "manifest_sha256": digest(manifest.read_bytes()),
               "expires_at_unix": expires}
    if retest:
        binding.update(index_sequence=sequence, baseline_sha256=baseline["baseline_sha256"],
                       recovery_source_sha=RETEST_HEAD, recovery_pyz_sha256=RETEST_RECOVERY_SHA)
    emit(directory, "binding.json", binding)
    shutil.copyfile(archive, directory / archive.name)
    for name in EXECUTORS:
        shutil.copyfile(tools / name, directory / name)
    return binding


def validate_package(directory, public_key, expected_key_sha):
    binding = json.loads((directory / "binding.json").read_bytes())
    lab_key = lab_public_key(directory, binding)
    members = PACKAGE_MEMBERS | ({LAB_KEY_FILE} if lab_key is not None else set())
    require(lab_key is None or lab_key == public_key, "temporary_signer_binding_mismatch")
    require({path.name for path in directory.iterdir()} == members
            and all(path.is_file() and not path.is_symlink() for path in directory.iterdir()),
            "unexpected_package_members")
    require(all((directory / name).read_bytes() == (tools / name).read_bytes() for name in EXECUTORS),
            "package_executor_drift")
    require(digest(public_key) == expected_key_sha, "spare_test_signer_mismatch")
    index, manifest = directory / "index.json", directory / "release.json"
    archive = directory / "broker-arm64.tar"
    metadata = SignedMetadata(index.read_bytes(), (directory / "index.json.sig").read_bytes(),
                              manifest.read_bytes(), (directory / "release.json.sig").read_bytes())
    release = verify_component_release(metadata, key=public_key, minimum_sequence=2,
                                       updater_version=CHECKER_VERSION, updater_capabilities=CHECKER_CAPABILITIES)
    require(release.predecessor_runtime_sha256 == PREDECESSOR_RUNTIME, "accepted_runtime_binding_mismatch")
    require(release.pin.release_id == binding["release_id"]
            and release.pin.manifest_sha256 == binding["manifest_sha256"]
            and release.expires_at_unix == binding["expires_at_unix"], "candidate_manifest_binding_mismatch")
    if binding["scope"] == RETEST_SCOPE:
        require(binding["index_sequence"] == release.pin.index_sequence
                and binding["recovery_source_sha"] == RETEST_HEAD
                and binding["recovery_pyz_sha256"] == RETEST_RECOVERY_SHA,
                "retest_package_binding_mismatch")
    target = ComponentTarget.load(directory / "target.json")
    require(release.target_image == target.target_image_ref == TARGET
            and release.archive_sha256 == target.target_archive_sha256 == TARGET_ARCHIVE_SHA,
            "candidate_target_binding_mismatch")
    from n3w_t1_core_updater_release_contract import local_compatibility_sha256
    from n3w_t1_portable_image_identity import parse_verified_load_archive

    require(local_compatibility_sha256(directory, target) == release.compatibility_sha256,
            "compatibility_binding_mismatch")
    with archive.open("rb") as stream:
        release.verify_archive(stream)
        stream.seek(0)
        identity = parse_verified_load_archive(
            stream, archive_sha256=release.archive_sha256, archive_size_bytes=release.archive_size,
            expected_tag=TARGET,
        )
        require((identity.os, identity.architecture) == ("linux", "arm64"), "candidate_archive_platform_mismatch")
    return binding


def build(directory, key_path, expires, expected_key_sha, *, ci_directory, manager_manifest, baseline=None):
    require(key_path.is_file() and not key_path.is_symlink() and key_path.stat().st_mode & 0o077 == 0,
            "signing_key_file_insecure")
    public_key = subprocess.check_output(["/usr/bin/openssl", "pkey", "-in", str(key_path),
                                          "-pubout", "-outform", "DER"])
    require(digest(public_key) == expected_key_sha, "spare_test_signer_mismatch")
    prepare(directory, expires, ci_directory=ci_directory, manager_manifest=manager_manifest, baseline=baseline)
    for name in ("index.json", "release.json"):
        item = directory / name
        subprocess.run(["/usr/bin/openssl", "pkeyutl", "-sign", "-rawin", "-inkey", str(key_path),
                        "-in", str(item), "-out", str(item) + ".sig"], check=True)
    return validate_package(directory, public_key, expected_key_sha)


def sign_temporary_package(directory):
    binding = json.loads((directory / "binding.json").read_bytes())
    require(binding["scope"] == RETEST_SCOPE and binding["index_sequence"] == 4
            and not any((directory / name).exists() for name in ("index.json.sig", "release.json.sig", LAB_KEY_FILE)),
            "temporary_signing_requires_unsigned_retest_sequence_four")
    with tempfile.TemporaryDirectory(prefix="spare-broker-test-key-") as key_directory:
        key_path = Path(key_directory) / "key.pem"
        subprocess.run(["/usr/bin/openssl", "genpkey", "-algorithm", "ED25519", "-out", str(key_path)], check=True)
        require(key_path.stat().st_mode & 0o077 == 0, "signing_key_file_insecure")
        public = subprocess.check_output(["/usr/bin/openssl", "pkey", "-in", str(key_path), "-pubout", "-outform", "DER"])
        signer = digest(public)
        require(signer != PUBLIC_KEY_SHA, "temporary_signer_matches_prior_key")
        emit(directory, LAB_KEY_FILE, {"public_key_der_base64": base64.b64encode(public).decode()})
        emit(directory, "binding.json", {**binding, "temporary_signer_sha256": signer})
        for name in ("index.json", "release.json"):
            item = directory / name
            subprocess.run(["/usr/bin/openssl", "pkeyutl", "-sign", "-rawin", "-inkey", str(key_path),
                            "-in", str(item), "-out", str(item) + ".sig"], check=True)
        return validate_package(directory, public, signer)


def zip_package(directory, destination):
    temporary_signer = (directory / LAB_KEY_FILE).is_file()
    members = PACKAGE_MEMBERS | ({LAB_KEY_FILE} if temporary_signer else set())
    compression = zipfile.ZIP_STORED if temporary_signer else zipfile.ZIP_DEFLATED
    with tempfile.TemporaryDirectory(prefix=".broker-ota-", dir=destination.parent) as scratch:
        staging = Path(scratch) / "broker-ota.zip"
        with zipfile.ZipFile(staging, "x", compression=compression, compresslevel=9) as bundle:
            for path in sorted(directory.iterdir()):
                info = zipfile.ZipInfo(path.name)
                info.compress_type = compression
                info.external_attr = 0o100600 << 16
                bundle.writestr(info, path.read_bytes(), compresslevel=9)
        with zipfile.ZipFile(staging) as bundle:
            names = bundle.namelist()
            require(len(names) == len(members) and set(names) == members
                    and bundle.testzip() is None, "packaged_zip_invalid")
            require(all(digest(bundle.read(name)) == digest((directory / name).read_bytes()) for name in names),
                    "packaged_zip_member_drift")
        os.link(staging, destination)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--ci-directory", type=Path)
    parser.add_argument("--manager-manifest", type=Path)
    parser.add_argument("--baseline", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--signing-key", type=Path)
    mode.add_argument("--prepare", action="store_true")
    mode.add_argument("--signed-directory", type=Path)
    mode.add_argument("--temporary-signing-directory", type=Path)
    trust_input = parser.add_mutually_exclusive_group()
    trust_input.add_argument("--public-trust", type=Path)
    trust_input.add_argument("--temporary-signer-sha")
    parser.add_argument("--expires", help="ISO 8601 date and time with UTC offset.")
    args = parser.parse_args()
    os.umask(0o077)
    if args.temporary_signing_directory:
        binding = sign_temporary_package(args.temporary_signing_directory)
        zip_package(args.temporary_signing_directory, args.destination)
    elif args.signed_directory:
        if args.public_trust is not None:
            trust = json.loads(args.public_trust.read_bytes())
            key = base64.b64decode(trust["public_key_der_base64"], validate=True)
            expected_key = PUBLIC_KEY_SHA
        elif args.temporary_signer_sha:
            candidate_binding = json.loads((args.signed_directory / "binding.json").read_bytes())
            key = lab_public_key(args.signed_directory, candidate_binding)
            require(key is not None, "temporary_signer_required")
            expected_key = args.temporary_signer_sha
        else:
            parser.error("--signed-directory requires a public trust policy or a pinned temporary signer SHA-256")
        binding = validate_package(args.signed_directory, key, expected_key)
        zip_package(args.signed_directory, args.destination)
    else:
        if not (args.ci_directory and args.manager_manifest and args.expires):
            parser.error("preparing a candidate requires --ci-directory, --manager-manifest and --expires")
        until = datetime.fromisoformat(args.expires)
        if until.utcoffset() is None:
            parser.error("--expires requires a UTC offset")
        baseline = json.loads(args.baseline.read_bytes()) if args.baseline else None
        inputs = {"ci_directory": args.ci_directory, "manager_manifest": args.manager_manifest, "baseline": baseline}
        if args.prepare:
            binding = prepare(args.destination, int(until.timestamp()), **inputs)
            print(json.dumps(binding))
            raise SystemExit
        with tempfile.TemporaryDirectory(prefix=".broker-signing-", dir=args.destination.parent) as scratch:
            package = Path(scratch) / "broker-signed"
            binding = build(package, args.signing_key, int(until.timestamp()), PUBLIC_KEY_SHA, **inputs)
            zip_package(package, args.destination)
    print(json.dumps({**binding, "zip_sha256": digest(args.destination.read_bytes()),
                      "zip_bytes": args.destination.stat().st_size}))
