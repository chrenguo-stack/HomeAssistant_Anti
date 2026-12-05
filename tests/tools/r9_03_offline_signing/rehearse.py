"""Rehearse the R9-03 offline handoff with exact inputs and disposable trust."""
import argparse
import base64
import hashlib
import json
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from zipfile import ZipFile

from n3w_t1_core_stack_release import make_release, release_material
from n3w_t1_core_updater_release_contract import (
    CHECKER_CAPABILITIES,
    COMPOSE,
    INDEX_SCHEMA,
    RELEASE_SCHEMA,
    TRUST_SCHEMA,
    UpdaterV2Error,
    check_cached_component_release,
)
from n3w_t1_core_updater_self_update import (
    INSTALLED_RECORD,
    INSTALLED_SCHEMA,
    check_updater_release,
)
from n3w_t1_core_updater_self_update import (
    TRUST_SCHEMA as UPDATER_TRUST_SCHEMA,
)


def digest(content):
    return hashlib.sha256(content).hexdigest()


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def write(path, contents):
    path.write_bytes(contents)
    path.chmod(0o600)


def signer(root, name):
    secret = root / f"{name}.pem"
    subprocess.run(("/usr/bin/openssl", "genpkey", "-algorithm", "ED25519", "-out", str(secret)), check=True)
    key = subprocess.check_output(
        ("/usr/bin/openssl", "pkey", "-in", str(secret), "-pubout", "-outform", "DER")
    )

    def sign(content):
        payload = root / f"{name}.input"
        write(payload, content)
        return subprocess.check_output(
            ("/usr/bin/openssl", "pkeyutl", "-sign", "-rawin", "-inkey", str(secret), "-in", str(payload))
        )

    return base64.b64encode(key).decode(), sign


def rejects(expected, operation):
    try:
        operation()
    except UpdaterV2Error as error:
        assert str(error) == expected, str(error)
        return str(error)
    raise AssertionError(f"The checker accepted a scenario expected to return {expected}")


def business_roundtrip(root, state, repo, inputs, artifacts, key, sign, expiry):
    baseline = release_material(json.loads((repo / "infra/n3w-t1/releases/1.0.0/release.json").read_bytes()))
    baseline["runtime_contract"]["live_compose_path"] = str(COMPOSE)
    baseline["runtime_contract"]["image_binding_modes"] = dict.fromkeys(artifacts, "dynamic")
    predecessor = make_release(baseline)
    repository = json.loads((repo / "infra/n3w-t1/production/t1-core-stack-current.json").read_bytes())
    runtime_ids = {name: repository["current_repository_stack"][name]["image_id"] for name in artifacts}
    trust = state / "signed-releases/trust.json"
    trust.parent.mkdir(mode=0o700)
    trust_document = {"schema": TRUST_SCHEMA, "base_url": "https://r903-rehearsal.invalid/ota",
                      "minimum_index_sequence": 1, "public_key_der_base64": key}
    write(trust, encode(trust_document))

    entries, manifests = [], {}
    for component, archive in artifacts.items():
        facts = inputs[component]
        sha = facts["sha256"]
        tag = facts["tag"]
        assert archive.stat().st_size == facts["size_bytes"]
        target = release_material(predecessor)
        target["stack_version"] = "1.0.1"
        target["product_source_head"] = inputs["product_source_head"]
        target["components"][component] = {
            "image": tag, "platform": "linux/arm64", "identity": {"kind": "tar_sha256", "sha256": sha},
        }
        release = make_release(target)
        manifest = encode({
            "schema": RELEASE_SCHEMA, "component": component, "expires_at_unix": expiry,
            "predecessor": predecessor, "predecessor_runtime_image_ids": runtime_ids, "target": release,
            "archive": {"path": f"{component}/image.tar", "size_bytes": facts["size_bytes"],
                        "sha256": sha, "platform": "linux/arm64"},
            "compatibility_sha256": digest(f"r903-isolated-rehearsal:{component}".encode()),
            "minimum_updater_version": "0.1.0",
            "required_updater_capabilities": sorted(CHECKER_CAPABILITIES),
        })
        manifests[component] = manifest
        entries.append({"component": component, "release_id": release["release_id"],
                        "release_path": f"{component}/release.json", "release_sha256": digest(manifest)})

    index = encode({"schema": INDEX_SCHEMA, "sequence": 1, "expires_at_unix": expiry, "entries": entries})
    index_signature = sign(index)
    verified = {}
    for component, manifest in manifests.items():
        directory = root / component
        directory.mkdir()
        for filename, raw in (
            ("index.json", index), ("index.json.sig", index_signature), ("release.json", manifest),
            ("release.json.sig", sign(manifest)),
        ):
            write(directory / filename, raw)
        verified[component] = check_cached_component_release(trust, directory, artifacts[component])

    broker = root / "broker"

    def verify_broker():
        return check_cached_component_release(trust, broker, artifacts["broker"])

    original_signature = (broker / "release.json.sig").read_bytes()
    write(broker / "release.json.sig", bytes([original_signature[0] ^ 1]) + original_signature[1:])
    bad_signature = rejects("signed_release_signature_invalid", verify_broker)
    write(broker / "release.json.sig", original_signature)
    write(trust, encode({**trust_document, "minimum_index_sequence": 2}))
    lower_sequence = rejects("signed_release_index_sequence_too_old", verify_broker)
    write(trust, encode(trust_document))
    tampered = root / "tampered-broker.tar"
    shutil.copyfile(artifacts["broker"], tampered)
    with tampered.open("r+b") as stream:
        first = stream.read(1)
        stream.seek(0)
        stream.write(bytes([first[0] ^ 1]))
    bad_archive = rejects(
        "signed_release_archive_digest_mismatch",
        lambda: check_cached_component_release(trust, broker, tampered),
    )
    return verified, {"invalid_business_signature": bad_signature, "lower_index_sequence": lower_sequence,
                      "modified_archive": bad_archive}


def updater_roundtrip(root, state, repo, recovery, bridge, key, sign, business_key, expiry):
    package = root / "updater"
    package.mkdir()
    shutil.copyfile(recovery, package / "recovery.zip")
    with ZipFile(bridge) as archive:
        installed = archive.read("ha-recovery.pyz")
    installed_pyz = root / "installed.pyz"
    write(installed_pyz, installed)
    historical = repo / "docs/test-evidence/t1-ota-v1.4-s2/artifacts/uota06-spare-signed-trial/manifest.json"
    manifest = json.loads(historical.read_bytes())
    assert manifest["predecessor"]["updater_pyz_sha256"] == digest(installed)
    manifest["expires_at_unix"] = expiry
    raw = encode(manifest)
    write(package / "manifest.json", raw)
    write(package / "manifest.sig", sign(raw))
    trust = state / "updater-trust.json"
    write(trust, encode({"schema": UPDATER_TRUST_SCHEMA, "public_key_der_base64": key}))
    installed_record = {"schema": INSTALLED_SCHEMA, **manifest["predecessor"], "highest_accepted_version": "0.1.0"}
    write(state / INSTALLED_RECORD, encode(installed_record))

    def verify():
        return check_updater_release(package, state_root=state, installed_pyz=installed_pyz)

    verified = verify()
    write(trust, encode({"schema": UPDATER_TRUST_SCHEMA, "public_key_der_base64": business_key}))
    shared_root = rejects("updater_release_shared_business_key", verify)
    write(trust, encode({"schema": UPDATER_TRUST_SCHEMA, "public_key_der_base64": key}))
    write(state / INSTALLED_RECORD, encode({**installed_record, "highest_accepted_version": "0.2.0"}))
    replay = rejects("updater_release_replay_or_downgrade", verify)
    return verified, {"shared_business_and_updater_key": shared_root, "already_accepted_updater_version": replay}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("repo", "manager", "homeassistant", "broker", "recovery", "bridge", "status-package"):
        parser.add_argument(f"--{name}", required=True, type=Path)
    args = parser.parse_args()
    source = args.repo / "docs/test-evidence/t1-ota-v1.4-s3/artifacts/r9-03/signing-input-audit.json"
    inputs = json.loads(source.read_bytes())
    assert file_digest(args.status_package) == inputs["host_status"]["deb_sha256"]
    assert args.manager.stat().st_size == inputs["manager"]["transport"]["size_in_bytes"]
    assert f"sha256:{file_digest(args.manager)}" == inputs["manager"]["transport"]["digest"]

    with tempfile.TemporaryDirectory(prefix="r903-signed-rehearsal-") as temp:
        root = Path(temp)
        state = root / "state"
        state.mkdir(mode=0o700)
        manager_archive = root / "manager-arm64.tar"
        with ZipFile(args.manager) as bundle:
            assert bundle.testzip() is None
            with bundle.open("manager-arm64.tar") as stream, manager_archive.open("xb") as output:
                shutil.copyfileobj(stream, output)
        artifacts = {"manager": manager_archive, "homeassistant": args.homeassistant, "broker": args.broker}
        business_key, sign_business = signer(root, "business")
        updater_key, sign_updater = signer(root, "updater")
        assert business_key != updater_key
        expiry = int(time.time()) + 1800
        business, business_rejections = business_roundtrip(
            root, state, args.repo, inputs, artifacts, business_key, sign_business, expiry,
        )
        updater, updater_rejections = updater_roundtrip(
            root, state, args.repo, args.recovery, args.bridge, updater_key, sign_updater, business_key, expiry,
        )
    print(json.dumps({
        "scope": "offline_rehearsal_with_disposable_keys",
        "business": business, "updater": updater,
        "negative_cases": {**business_rejections, **updater_rejections},
        "status_package_sha256": inputs["host_status"]["deb_sha256"],
        "formal_candidate_frozen": False,
    }, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
