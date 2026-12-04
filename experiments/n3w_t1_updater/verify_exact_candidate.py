"""Build and verify a CI-only signed Updater candidate against a pinned predecessor."""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

import n3w_t1_core_updater_bootstrap as bootstrap
import n3w_t1_core_updater_ha_recovery_deploy as deploy
import n3w_t1_core_updater_self_update as update
from n3w_t1_core_updater_release_contract import TRUST_SCHEMA as BUSINESS_TRUST_SCHEMA
from n3w_t1_core_updater_v2_common import canonical

REPO = Path(__file__).resolve().parents[2]
ARTIFACT_NAME = "n3w-t1-updater-lab"
TRANSPORT_FILES = {"recovery.zip", "bootstrap.zip", "binding.json"}
PREDECESSOR_DIGEST = "7108e9b7c6a7017d38f18e1cc9645f9fd5d26bf83b8081e585253043fe606663"


def digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def put(path: Path, content: bytes, *, private: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    path.chmod(0o600 if private else 0o644)


def answer(path: Path, document: dict) -> None:
    put(path, canonical(document), private=True)


def deterministic_zip(root: Path) -> bytes:
    result = io.BytesIO()
    with zipfile.ZipFile(result, "w") as archive:
        for item in sorted(root.iterdir()):
            archive.writestr(zipfile.ZipInfo(item.name), item.read_bytes())
    return result.getvalue()


def source_binding(source: str) -> dict:
    observed = subprocess.check_output(("git", "rev-parse", "HEAD"), cwd=REPO, text=True).strip()
    if observed != source:
        raise RuntimeError("Checkout does not match the CI source head")
    tree = subprocess.check_output(("git", "rev-parse", "HEAD^{tree}"), cwd=REPO, text=True).strip()
    return {"source_head": source, "source_tree": tree}


def build(destination: Path, source: str) -> None:
    binding = source_binding(source)
    destination.mkdir()
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        for name, builder in (("recovery", deploy.build), ("bootstrap", deploy.build_updater_bootstrap)):
            for build_root in (root / name, root / f"{name}-repeat"):
                builder(REPO, source, build_root)
            archive = deterministic_zip(root / name)
            if archive != deterministic_zip(root / f"{name}-repeat"):
                raise RuntimeError(f"{name} is not reproducible")
            put(destination / f"{name}.zip", archive)
            binding[f"{name}_zip_sha256"] = digest(archive)
    put(destination / "binding.json", canonical(binding))


def members(raw: bytes, expected: set[str]) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        entries = archive.infolist()
        if (
            len(entries) != len(expected) or set(archive.namelist()) != expected
            or any(info.filename != info.orig_filename for info in entries)
            or sum(info.file_size for info in entries) > update.MAX_PAYLOAD_BYTES
        ):
            raise RuntimeError("Unexpected archive members")
        return {name: archive.read(name) for name in expected}


def public_key(private: Path) -> bytes:
    subprocess.run(
        ("openssl", "genpkey", "-algorithm", "ED25519", "-out", str(private)), check=True,
    )
    return subprocess.check_output(("openssl", "pkey", "-in", str(private), "-pubout", "-outform", "DER"))


def build_predecessor(root: Path, source: str) -> Path:
    checkout = root / "predecessor-source"
    package = root / "predecessor"
    subprocess.run(("git", "worktree", "add", "--quiet", "--detach", str(checkout), source), cwd=REPO, check=True)
    try:
        subprocess.run(
            (sys.executable, "tools/n3w_t1_core_updater_ha_recovery_deploy.py",
             "--source-head", source, "--destination", str(package)), cwd=checkout, check=True,
            stdout=subprocess.DEVNULL,
        )
    finally:
        subprocess.run(("git", "worktree", "remove", "--force", str(checkout)), cwd=REPO, check=True)
    return package


def verify(
    source: str, predecessor_head: str, artifact_id: int, raw_archive: Path,
    metadata_path: Path, expected_digest: str, receipt: Path,
) -> None:
    git = source_binding(source)
    metadata = json.loads(metadata_path.read_bytes())
    if (
        metadata["id"] != artifact_id or metadata["name"] != ARTIFACT_NAME or metadata["expired"]
        or metadata["workflow_run"]["head_sha"] != source
        or metadata["digest"] != f"sha256:{expected_digest}"
        or raw_archive.stat().st_size != metadata["size_in_bytes"]
        or raw_archive.stat().st_size > update.MAX_ARCHIVE_BYTES
    ):
        raise RuntimeError("GitHub artifact identity does not match the build job")
    transport = raw_archive.read_bytes()
    if digest(transport) != expected_digest:
        raise RuntimeError("Downloaded GitHub ZIP digest does not match the upload")
    payload = members(transport, TRANSPORT_FILES)

    receipt.mkdir()
    with tempfile.TemporaryDirectory(prefix="n3w-updater-ci-") as scratch:
        root = Path(scratch)
        rebuild = root / "rebuild"
        build(rebuild, source)
        for name, raw in payload.items():
            if raw != (rebuild / name).read_bytes():
                raise RuntimeError(f"{name} differs from the independent rebuild")

        recovery = members(payload["recovery.zip"], {*deploy.DESTINATIONS, deploy.MANIFEST})
        base = members(payload["bootstrap.zip"], {deploy.ARCHIVE, *deploy.BOOTSTRAP_UNITS, deploy.MANIFEST})
        predecessor = build_predecessor(root, predecessor_head)
        previous = (predecessor / deploy.ARCHIVE).read_bytes()
        if digest(previous) != PREDECESSOR_DIGEST:
            raise RuntimeError("Unexpected frozen laboratory predecessor")
        for name in deploy.DESTINATIONS.keys() - {deploy.ARCHIVE}:
            if recovery[name] != (predecessor / name).read_bytes():
                raise RuntimeError(f"Unexpected immutable host member change: {name}")

        package = root / "offer"
        put(package / update.RECOVERY_PACKAGE, payload["recovery.zip"])
        prior = {"version": "0.1.0", "pyz_sha256": PREDECESSOR_DIGEST}
        with zipfile.ZipFile(io.BytesIO(recovery[deploy.ARCHIVE])) as candidate:
            checker_digest = digest(candidate.read(update.CHECKER_MEMBER))
        release = {
            "schema": update.RELEASE_SCHEMA, "updater_version": "0.2.0", "source_head": source,
            "updater_pyz_sha256": digest(recovery[deploy.ARCHIVE]),
            "checker_version": "0.1.0", "checker_sha256": checker_digest,
            "artifact_id": artifact_id, "artifact_name": ARTIFACT_NAME,
            "artifact_digest_sha256": digest(payload["recovery.zip"]),
            "artifact_size_bytes": len(payload["recovery.zip"]),
            "recovery_manifest_sha256": digest(recovery[deploy.MANIFEST]),
            "supported_target_schemas": sorted(update.REQUIRED_TARGET_SCHEMAS),
            "supported_transaction_schemas": sorted(update.REQUIRED_TRANSACTION_SCHEMAS),
            "supported_stack_release_schemas": sorted(update.REQUIRED_STACK_RELEASE_SCHEMAS),
            "capabilities": sorted(update.REQUIRED_CAPABILITIES), "release_state": "APPROVED",
            "expires_at_unix": int(time.time()) + 3600,
            "predecessor": {"updater_version": prior["version"], "updater_pyz_sha256": prior["pyz_sha256"]},
        }
        private = root / "lab-updater.pem"
        updater_key = public_key(private)
        business_key = public_key(root / "lab-business.pem")
        manifest = package / update.RELEASE_MANIFEST
        signature = package / update.RELEASE_SIGNATURE
        put(manifest, canonical(release))
        subprocess.run(
            ("openssl", "pkeyutl", "-sign", "-rawin", "-inkey", str(private),
             "-in", str(manifest), "-out", str(signature)), check=True,
        )

        state = root / "state"
        state.mkdir(mode=0o700)
        (state / "signed-releases").mkdir(mode=0o700)
        answer(state / "updater-trust.json", {
            "schema": update.TRUST_SCHEMA, "public_key_der_base64": base64.b64encode(updater_key).decode(),
        })
        answer(state / "signed-releases/trust.json", {
            "schema": BUSINESS_TRUST_SCHEMA, "base_url": "https://releases.example.invalid",
            "minimum_index_sequence": 1, "public_key_der_base64": base64.b64encode(business_key).decode(),
        })
        answer(state / bootstrap.INSTALLED_RECORD, {
            **release["predecessor"], "schema": bootstrap.INSTALLED_SCHEMA,
            "highest_accepted_version": prior["version"],
        })
        answer(state / bootstrap.ACTIVATION_RECORD, {
            "schema": bootstrap.ACTIVATION_SCHEMA, "phase": "COMMITTED", "accepted": prior, "transaction": None,
        })
        answer(state / "updater-trial-authorization.json", {
            "schema": update.TRIAL_AUTHORIZATION_SCHEMA, "manifest_sha256": digest(manifest.read_bytes()),
            "predecessor_pyz_sha256": PREDECESSOR_DIGEST, "expires_at_unix": release["expires_at_unix"],
        })
        put(state / "updater-bootstrap.json", base[deploy.MANIFEST], private=True)
        host = root / "host"
        install_path = host / deploy.DESTINATIONS[deploy.ARCHIVE]
        releases = install_path.parent / "releases"
        previous_path = releases / prior["version"] / deploy.ARCHIVE
        put(install_path, base[deploy.ARCHIVE])
        put(previous_path, previous)
        for name in deploy.BOOTSTRAP_UNITS:
            put(host / "etc/systemd/system" / name, base[name])
        for name, relative in deploy.DESTINATIONS.items():
            if name != deploy.ARCHIVE:
                put(host / relative, recovery[name])

        checked = update.verify_local_updater_release(package, state_root=state, installed_pyz=previous_path)
        armed = update.arm_local_updater_trial(package, state_root=state, releases=releases, host_root=host)
        trial = bootstrap.check_trial_slot(state, releases)
        if (
            armed["status"] != "TRIAL_ARMED" or trial["updater_pyz_sha256"] != release["updater_pyz_sha256"]
            or install_path.read_bytes() != base[deploy.ARCHIVE] or previous_path.read_bytes() != previous
        ):
            raise RuntimeError("Downloaded candidate failed isolated signed arming")
        put(receipt / "lab-manifest.json", manifest.read_bytes())
        put(receipt / "lab-manifest.sig", signature.read_bytes())
        put(receipt / "lab-updater-public-key.der", updater_key)
        result = {
            **git, **checked.public(), **json.loads(payload["binding.json"]),
            "github_zip_sha256": expected_digest, "github_zip_bytes": len(transport),
            "source_run_id": metadata["workflow_run"]["id"], "signing_scope": "ephemeral-ci-only",
            "baseline_source_head": predecessor_head, "baseline_pyz_sha256": PREDECESSOR_DIGEST,
            "bootstrap_manifest_sha256": digest(base[deploy.MANIFEST]),
            "bootstrap_pyz_sha256": digest(base[deploy.ARCHIVE]),
            "recovery_manifest_sha256": digest(recovery[deploy.MANIFEST]),
            "lab_authorization_sha256": digest((state / "updater-trial-authorization.json").read_bytes()),
            "trial": trial,
        }
        put(receipt / "verification.json", canonical(result))
        print(json.dumps(result, sort_keys=True))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    build_parser = commands.add_parser("build")
    build_parser.add_argument("source")
    build_parser.add_argument("destination", type=Path)
    verify_parser = commands.add_parser("verify")
    verify_parser.add_argument("source")
    verify_parser.add_argument("predecessor")
    verify_parser.add_argument("artifact_id", type=int)
    verify_parser.add_argument("archive", type=Path)
    verify_parser.add_argument("metadata", type=Path)
    verify_parser.add_argument("sha256")
    verify_parser.add_argument("receipt", type=Path)
    args = parser.parse_args()
    if args.command == "build":
        build(args.destination, args.source)
    else:
        verify(args.source, args.predecessor, args.artifact_id, args.archive, args.metadata, args.sha256, args.receipt)


if __name__ == "__main__":
    main()
