#!/usr/bin/env python3
"""Package the exact, authorized S1-06 spare T1 Broker OTA release."""

from argparse import ArgumentParser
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
from stage_spare_broker_offer import PREDECESSOR, PREDECESSOR_RUNTIME, TARGET, TARGET_ARCHIVE_SHA, require
from stage_spare_manager_final import PUBLIC_KEY_SHA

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


def build(directory, key_path, expires, expected_key_sha, *, ci_directory, manager_manifest):
    require(key_path.is_file() and not key_path.is_symlink() and key_path.stat().st_mode & 0o077 == 0,
            "signing_key_file_insecure")
    public_key = subprocess.check_output(["/usr/bin/openssl", "pkey", "-in", str(key_path),
                                          "-pubout", "-outform", "DER"])
    require(digest(public_key) == expected_key_sha, "spare_test_signer_mismatch")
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
    material["stack_version"] = "0.0.4"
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
        "schema": INDEX_SCHEMA, "sequence": 3, "expires_at_unix": expires,
        "entries": [{"component": "broker", "release_id": stack["release_id"],
                     "release_path": "broker-2.1.2-3184566d/release.json", "release_sha256": digest(manifest.read_bytes())}],
    })
    for item in (index, manifest):
        subprocess.run(["/usr/bin/openssl", "pkeyutl", "-sign", "-rawin", "-inkey", str(key_path),
                        "-in", str(item), "-out", str(item) + ".sig"], check=True)
    metadata = SignedMetadata(index.read_bytes(), (directory / "index.json.sig").read_bytes(),
                              manifest.read_bytes(), (directory / "release.json.sig").read_bytes())
    release = verify_component_release(metadata, key=public_key, minimum_sequence=2,
                                       updater_version=CHECKER_VERSION, updater_capabilities=CHECKER_CAPABILITIES)
    require(release.predecessor_runtime_sha256 == PREDECESSOR_RUNTIME, "accepted_runtime_binding_mismatch")
    with archive.open("rb") as stream:
        release.verify_archive(stream)
    binding = {"scope": "s1-06-spare-t1-broker-local-ota", "release_id": release.pin.release_id,
               "manifest_sha256": release.pin.manifest_sha256, "expires_at_unix": release.expires_at_unix}
    emit(directory, "binding.json", binding)
    shutil.copyfile(archive, directory / archive.name)
    for name in ("stage_spare_broker_offer.py", "stage_spare_manager_final.py", "spare_manager_preflight.py"):
        shutil.copyfile(tools / name, directory / name)
    return binding


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--ci-directory", type=Path, required=True)
    parser.add_argument("--manager-manifest", type=Path, required=True)
    parser.add_argument("--signing-key", type=Path, required=True)
    parser.add_argument("--expires", required=True, help="ISO 8601 date and time with UTC offset.")
    args = parser.parse_args()
    os.umask(0o077)
    until = datetime.fromisoformat(args.expires)
    if until.utcoffset() is None:
        parser.error("--expires requires a UTC offset")
    with tempfile.TemporaryDirectory(prefix=".broker-signing-", dir=args.destination.parent) as scratch:
        package = Path(scratch) / "broker-signed"
        binding = build(package, args.signing_key, int(until.timestamp()), PUBLIC_KEY_SHA,
                        ci_directory=args.ci_directory, manager_manifest=args.manager_manifest)
        staging = Path(scratch) / "broker-ota.zip"
        with zipfile.ZipFile(staging, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as bundle:
            for path in sorted(package.iterdir()):
                info = zipfile.ZipInfo(path.name)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o100600 << 16
                bundle.writestr(info, path.read_bytes(), compresslevel=9)
        os.link(staging, args.destination)
    print(json.dumps({**binding, "zip_sha256": digest(args.destination.read_bytes()),
                      "zip_bytes": args.destination.stat().st_size}))
