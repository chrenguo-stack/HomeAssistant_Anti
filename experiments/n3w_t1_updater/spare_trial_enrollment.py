"""Bind a signed UOTA-06 field offer to the migrated spare and record its result."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import platform
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ENTRY = Path("/opt/n3w-t1-core-updater/ha-recovery.pyz")
RELEASES = ENTRY.parent / "releases"
BRIDGE = RELEASES / "0.1.0" / ENTRY.name
CANDIDATE = RELEASES / "0.2.0" / ENTRY.name
BACKUP = ENTRY.parent / "r2-original" / ENTRY.name
STATE = Path("/var/lib/n3w-t1-core-updater")
BRIDGE_SHA = "4ee7ae91f7d08012d9f164e7982da1403d57354e8b40b5da2b87f6553e628c4c"
LAUNCHER_SHA = "5be405c104cd1c72aaf21ab788666ceec77b10eca15fbe29d8776bb2e8b09e26"
R2_SHA = "5be82d4e9868fbcfc7ef63c991c06152c43ae6e227b4ce9dc036d25f3e756c28"
CANDIDATE_SHA = "3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05"
FIXED_FIELDS_SHA = "8dd31b01acd33fe3114f8d5d333f672e69dadd009eb6aa8666bfdd5af4b816fd"
SPARE_FINGERPRINT = b"SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE"
MIGRATION_MANIFEST = "73d8a7c2ddb44c28d7b991ebab7be755ca324869a4fd40544066964f95659d1c"
MIGRATION_CLAIM = "20b57bc2c2881910a2835dbcb0e704509d7e7aca3e0a99e8a0a60e28170d7fe6"
TRUST = "updater-trust.json"
AUTHORIZATION = "updater-trial-authorization.json"
PREPARATION = "trial-preparation.json"


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise RuntimeError(reason)


def canonical(document: dict) -> bytes:
    return json.dumps(document, sort_keys=True, separators=(",", ":")).encode()


def file_bytes(path: Path, limit: int, expected: str | None = None) -> bytes:
    metadata = path.lstat()
    require(
        path.resolve(strict=True) == path and stat.S_ISREG(metadata.st_mode) and metadata.st_uid == 0
        and not metadata.st_mode & 0o022 and 0 < metadata.st_size <= limit,
        "trial_input_metadata_invalid",
    )
    raw = path.read_bytes()
    require(len(raw) == metadata.st_size and (expected is None or sha(raw) == expected), "trial_input_digest_mismatch")
    return raw


def verify_device() -> None:
    require(os.geteuid() == os.getegid() == 0 and platform.machine() in {"aarch64", "arm64"},
            "spare_root_arm64_required")
    fields = subprocess.check_output(
        ("/usr/bin/ssh-keygen", "-lf", "/etc/ssh/ssh_host_ed25519_key.pub", "-E", "sha256"), timeout=6,
    ).split()
    require(len(fields) > 1 and fields[1] == SPARE_FINGERPRINT, "spare_t1_identity_mismatch")


def checked_stage(stage: Path) -> None:
    directory = stage.lstat()
    require(stage.parent == Path("/var/tmp") and stage.name.startswith("n3w-uota06-trial.")
            and stage.resolve(strict=True) == stage and stat.S_ISDIR(directory.st_mode)
            and directory.st_uid == 0 and stat.S_IMODE(directory.st_mode) == 0o700, "trial_stage_invalid")


def checked_migration(bootstrap, fd: int) -> None:
    journal = bootstrap._read_record(fd, "updater-migration.json")
    require(isinstance(journal, dict) and all(journal.get(key) == value for key, value in {
        "schema": "gh.n3w-t1-updater-migration/1", "phase": "COMMITTED", "device_sha256": sha(SPARE_FINGERPRINT),
        "manifest_sha256": MIGRATION_MANIFEST, "authorization_sha256": MIGRATION_CLAIM,
    }.items()), "first_migration_binding_mismatch")


def snapshot(store) -> str:
    from n3w_t1_core_updater_host import LocalHost
    from n3w_t1_core_updater_product_intent import ProductIntents

    _, active = store.read_transaction_snapshot()
    require(active is None and not ProductIntents(store).pending(), "trial_business_activity")
    ledgers = {}
    for path in (store.path, store.legacy_path, store.broker_path, store.ha_usb_path):
        ledgers[path.name] = sha(file_bytes(path, 8 * 1024 * 1024)) if os.path.lexists(path) else None
    images = {
        name: {field: item[field] for field in ("image_id", "image_ref", "platform")}
        for name, item in LocalHost()._observe_runtime_bindings_v2()["runtime"].items()
    }
    return sha(canonical({"ledgers": ledgers, "images": images}))


def verify_offer(stage, trial, installed, policy, signature):
    from n3w_t1_core_updater_v2_common import UpdaterV2Error

    with tempfile.TemporaryDirectory(prefix="verify-", dir=stage) as temporary:
        temp_root = Path(temporary)
        test_state = temp_root / "state"
        test_state.mkdir(mode=0o700)
        for name, value in ((TRUST, policy), ("updater-installed.json", installed)):
            path = test_state / name
            path.write_bytes(canonical(value))
            path.chmod(0o600)
        accepted = trial.verify_local_updater_release(stage, state_root=test_state, installed_pyz=BRIDGE)
        require(accepted.updater_pyz_sha256 == CANDIDATE_SHA, "signed_candidate_mismatch")
        bad = temp_root / "bad-signature"
        bad.mkdir(mode=0o700)
        for name in ("manifest.json", "recovery.zip"):
            shutil.copyfile(stage / name, bad / name)
        (bad / "manifest.sig").write_bytes(bytes((signature[0] ^ 1,)) + signature[1:])
        try:
            trial.verify_local_updater_release(bad, state_root=test_state, installed_pyz=BRIDGE)
        except UpdaterV2Error as error:
            require(str(error) == "signed_release_signature_invalid", "bad_signature_wrong_rejection")
        else:
            raise RuntimeError("bad_signature_accepted")


def prepare(stage: Path, manifest_sha: str, signature_sha: str, public_sha: str) -> dict:
    import n3w_t1_core_updater_bootstrap as bootstrap
    import n3w_t1_core_updater_self_update as trial
    from n3w_t1_core_updater_signed_release import _distribution_policy
    from n3w_t1_core_updater_v2_state import V2StateStore

    raw = file_bytes(stage / "manifest.json", 64 * 1024, manifest_sha)
    signature = file_bytes(stage / "manifest.sig", 64, signature_sha)
    require(len(signature) == 64, "trial_signature_size_invalid")
    public = file_bytes(stage / "updater-public.der", 128, public_sha)
    manifest = json.loads(raw, object_pairs_hook=bootstrap._unique_fields)
    release_state, expires = manifest.pop("release_state"), manifest.pop("expires_at_unix")
    require(release_state == "APPROVED" and type(expires) is int and expires > time.time()
            and sha(canonical(manifest)) == FIXED_FIELDS_SHA, "trial_manifest_fields_invalid")

    policy = {"schema": trial.TRUST_SCHEMA, "public_key_der_base64": base64.b64encode(public).decode()}
    store = V2StateStore(STATE)
    with bootstrap.registered_maintenance_idle(Path("/")), store.lock():
        store.require_idle_for_updater()
        fd = bootstrap._private_directory(STATE)
        try:
            checked_migration(bootstrap, fd)
            slot, path = bootstrap.read_accepted_slot(STATE, RELEASES)
            require(path == BRIDGE and slot.version == "0.1.0" and slot.pyz_sha256 == BRIDGE_SHA,
                    "trial_predecessor_binding_mismatch")
            installed = bootstrap._read_installed(fd, slot)
            require(installed["highest_accepted_version"] == "0.1.0", "trial_version_already_claimed")
            require(bootstrap._read_record(fd, AUTHORIZATION) is None, "existing_trial_authorization")
            current = bootstrap._read_record(fd, TRUST)
            require(current is None or current == policy, "existing_updater_trust_differs")
            business = STATE / "signed-releases/trust.json"
            if os.path.lexists(business):
                _, _, _, business_key = _distribution_policy(business, private=True)
                require(public != business_key, "updater_release_shared_business_key")
            trial._verify_bootstrap_enrollment(STATE, Path("/"))
            verify_offer(stage, trial, installed, policy, signature)
            baseline = snapshot(store)
            authority = {
                "schema": trial.TRIAL_AUTHORIZATION_SCHEMA,
                "manifest_sha256": manifest_sha,
                "predecessor_pyz_sha256": BRIDGE_SHA,
                "expires_at_unix": min(expires, int(time.time()) + 600),
            }
            require(authority["expires_at_unix"] > time.time(), "trial_authorization_expired")
            authorization_sha = sha((json.dumps(authority, sort_keys=True) + "\n").encode())
            result = {"phase": "TRIAL_PREPARED", "manifest_sha256": manifest_sha, "updater_key_sha256": public_sha,
                      "authorization_sha256": authorization_sha, "baseline_sha256": baseline,
                      "boot_sha256": bootstrap._boot_sha256(), "bad_signature": "REJECTED"}
            with (stage / PREPARATION).open("xb") as file:
                file.write(canonical(result))
            if current is None:
                bootstrap._write_record(STATE, fd, TRUST, policy)
            bootstrap._write_record(STATE, fd, AUTHORIZATION, authority)
            file_bytes(STATE / AUTHORIZATION, 8192, authorization_sha)
        finally:
            os.close(fd)
    return result


def report(stage: Path, require_committed: bool) -> dict:
    import n3w_t1_core_updater_bootstrap as bootstrap
    from n3w_t1_core_updater_v2_state import V2StateStore

    fd = bootstrap._private_directory(STATE)
    try:
        activation = bootstrap._read_activation(fd)
        installed = bootstrap._read_record(fd, bootstrap.INSTALLED_RECORD)
    finally:
        os.close(fd)
    prepared = json.loads(file_bytes(stage / PREPARATION, 8192))
    result = {"activation": activation, "installed": installed, "preparation": prepared}
    print(json.dumps(result, sort_keys=True), flush=True)
    if not require_committed:
        return result

    require(activation is not None and activation["phase"] == "COMMITTED"
            and activation["accepted"] == {"version": "0.2.0", "pyz_sha256": CANDIDATE_SHA}
            and activation["transaction"]["manifest_sha256"] == prepared["manifest_sha256"]
            and activation["transaction"]["authorization_sha256"] == prepared["authorization_sha256"]
            and activation["transaction"]["boot_sha256"] == prepared["boot_sha256"]
            and installed["updater_version"] == installed["highest_accepted_version"] == "0.2.0"
            and installed["updater_pyz_sha256"] == CANDIDATE_SHA, "trial_terminal_readback_mismatch")
    file_bytes(CANDIDATE, 8 * 1024 * 1024, CANDIDATE_SHA)
    sys.argv[0] = str(ENTRY)
    runtime = bootstrap.HostRuntime()
    identity = runtime.verify_ipc(CANDIDATE)
    store = V2StateStore(STATE)
    with store.lock():
        require(snapshot(store) == prepared["baseline_sha256"], "trial_business_baseline_changed")
        runtime.require_same_process(CANDIDATE, identity)
    return {"phase": "VERIFIED_COMMITTED", "ipc": "MATCH", "business_baseline": "MATCH"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "report", "audit"))
    parser.add_argument("stage", type=Path)
    parser.add_argument("digests", nargs="*")
    args = parser.parse_args()
    try:
        verify_device()
        checked_stage(args.stage)
        for parent in BRIDGE.parents:
            metadata = parent.lstat()
            require(stat.S_ISDIR(metadata.st_mode) and metadata.st_uid == 0 and not metadata.st_mode & 0o022,
                    "trial_predecessor_directory_invalid")
        for path, digest in ((ENTRY, LAUNCHER_SHA), (BRIDGE, BRIDGE_SHA), (BACKUP, R2_SHA)):
            file_bytes(path, 8 * 1024 * 1024, digest)
        sys.path.insert(0, str(BRIDGE))
        from n3w_t1_core_updater_bootstrap import _private_directory

        os.close(_private_directory(STATE))
        for name in ("DOCKER_CONTEXT", "DOCKER_TLS", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH"):
            os.environ.pop(name, None)
        os.environ["DOCKER_HOST"] = "unix:///var/run/docker.sock"
        if args.action == "prepare":
            require(len(args.digests) == 3, "trial_binding_arguments_invalid")
            result = prepare(args.stage, *args.digests)
        else:
            result = report(args.stage, args.action == "audit")
        print(json.dumps(result, sort_keys=True))
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        print(json.dumps({"phase": "STOP", "reason": str(error) if str(error).isascii()
                          and str(error).replace("_", "").isalnum() else type(error).__name__}, sort_keys=True))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
