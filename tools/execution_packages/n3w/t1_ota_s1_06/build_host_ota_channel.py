"""Build offline-signed web files for the first V1.4.1 host OTA test channel."""

import hashlib
import json
import shutil
import subprocess
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory

from n3w_t1_core_stack_release import canonical
from n3w_t1_core_updater_ha_ipc import read_local_release_input
from n3w_t1_core_updater_release_contract import (
    CHECKER_CAPABILITIES,
    CHECKER_VERSION,
    INDEX_SCHEMA,
    RELEASE_LIMIT,
    RELEASE_SCHEMA,
    SignedMetadata,
    local_compatibility_sha256,
    require_unexpired,
    signed_object,
    verify_component_release,
)
from n3w_t1_core_updater_signed_release import _distribution_policy
from n3w_t1_core_updater_v2_common import ComponentTarget, UpdaterV2Error

MANIFEST_FIELDS = {
    "component", "expires_at_unix", "predecessor", "predecessor_runtime_image_ids",
    "target", "archive", "compatibility_sha256", "minimum_updater_version",
    "required_updater_capabilities",
}


def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def sign_file(path, private_key):
    destination = path.with_suffix(path.suffix + ".sig")
    subprocess.run(
        ["/usr/bin/openssl", "pkeyutl", "-sign", "-rawin", "-inkey", str(private_key),
         "-in", str(path), "-out", str(destination)],
        check=True,
    )
    return destination.read_bytes()


def build(args):
    host, prefix, minimum, public_key = _distribution_policy(args.trust_policy, private=False)
    if sha256(public_key) != args.signer_sha256:
        raise UpdaterV2Error("host_ota_enrollment_fingerprint_mismatch")
    if args.highest_observed < 0 or args.sequence <= args.highest_observed or args.sequence < minimum:
        raise UpdaterV2Error("host_ota_publish_sequence_not_new")
    if args.private_key.is_symlink() or not args.private_key.is_file() or args.private_key.stat().st_mode & 0o077:
        raise UpdaterV2Error("host_ota_private_key_permissions")

    raw = read_local_release_input(args.candidate / "release.json", limit=RELEASE_LIMIT, private=False)
    manifest = signed_object(raw, RELEASE_SCHEMA, MANIFEST_FIELDS)
    expires_at_unix = require_unexpired(manifest["expires_at_unix"])
    target = ComponentTarget.load(args.candidate / "target.json")
    manifest_digest = sha256(raw)
    release_path = f"releases/{manifest_digest}/release.json"
    index = canonical({
        "schema": INDEX_SCHEMA,
        "sequence": args.sequence,
        "expires_at_unix": expires_at_unix,
        "entries": [{
            "component": manifest["component"],
            "release_id": manifest["target"]["release_id"],
            "release_path": release_path,
            "release_sha256": manifest_digest,
        }],
    })

    with TemporaryDirectory(prefix=".host-ota-", dir=args.output.parent) as temporary:
        stage = Path(temporary)
        manifest_path = stage / release_path
        manifest_path.parent.mkdir(parents=True)
        manifest_path.write_bytes(raw)
        review = stage / "compatibility.json"
        review.touch(mode=0o600)
        review.write_bytes(read_local_release_input(
            args.candidate / "compatibility.json", limit=RELEASE_LIMIT, private=False,
        ))
        if local_compatibility_sha256(stage, target) != manifest["compatibility_sha256"]:
            raise UpdaterV2Error("host_ota_publish_compatibility_mismatch")
        review.rename(manifest_path.with_suffix(".json.compatibility.json"))
        index_path = stage / "index.json"
        index_path.write_bytes(index)
        release = verify_component_release(
            SignedMetadata(index, sign_file(index_path, args.private_key), raw, sign_file(manifest_path, args.private_key)),
            key=public_key, minimum_sequence=minimum,
            updater_version=CHECKER_VERSION, updater_capabilities=CHECKER_CAPABILITIES,
        )
        if (target.component, target.target_image_ref, target.target_archive_sha256, target.target_platform) != (
            release.component, release.target_image, release.archive_sha256, release.platform,
        ):
            raise UpdaterV2Error("host_ota_publish_target_mismatch")
        archive_path = stage / release.archive_path
        archive_path.parent.mkdir(parents=True, exist_ok=True)
        with args.image_tar.open("rb") as source, archive_path.open("xb") as destination:
            shutil.copyfileobj(source, destination)
        with archive_path.open("rb") as image:
            release.verify_archive(image)
        args.output.mkdir(mode=0o700)
        try:
            for entry in stage.iterdir():
                entry.rename(args.output / entry.name)
        except OSError:
            shutil.rmtree(args.output)
            raise

    return {
        "status": "HOST_OTA_CHANNEL_SIGNED",
        "base_url": f"https://{host}{prefix}",
        "index_sequence": release.pin.index_sequence,
        "index_sha256": release.pin.index_sha256,
        "manifest_sha256": release.pin.manifest_sha256,
        "release_id": release.pin.release_id,
        "archive_path": release.archive_path,
        "archive_sha256": release.archive_sha256,
        "signer_sha256": args.signer_sha256,
        "expires_at_unix": release.expires_at_unix,
    }


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--trust-policy", type=Path, required=True)
    parser.add_argument("--signer-sha256", required=True)
    parser.add_argument("--private-key", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--image-tar", type=Path, required=True)
    parser.add_argument("--sequence", type=int, required=True)
    parser.add_argument("--highest-observed", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    try:
        result = build(parser.parse_args())
    except (UpdaterV2Error, OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError) as error:
        parser.exit(1, f"Host OTA channel rejected: {error}\n")
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
