#!/usr/bin/env python3
"""One-time S1-06 recovery payload replacement for the bound spare T1."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

TARGET_SOURCE = "592bdeb15b49d45c8181e84972dae7587dad2a75"
TARGET_MANIFEST = "4d8241d71c1b5637c84b19425d001d61a42dffdca6f58b78183b4e27f805e6e8"
TARGET_PYZ = "8de14e2e5a63ce382dfa340e6c3d2196e36a16a64604a50a05dd6301aa50eb99"
HOST_FINGERPRINT = "SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE"
ORIGINAL_DIGESTS = {
    "ha-recovery.pyz": "b314e96c91742e3524ed5fe322722bab0014ef0fdbbc691fb1287c81ecd42733",
    "n3w-t1-ha-recovery-startup.service": "523369521961bdd392c9f0f4c08633967a1ef0c3d99c149c3f332af1db4e6be3",
    "n3w-t1-ha-recovery-retry.service": "8d71ec96b0b25a0236830d1bc14a10ba1d8aa433ea146aa9f365a46f35f6112c",
    "n3w-t1-ha-recovery-retry.timer": "98aa71efe365c5ca87cbe52a587a2e156bb53d41ae9bc9162744028149650b41",
}
EXPECTED_IMAGES = {
    "manager": (
        "local/greenhouse-manager:fresh-1cae18039eee",
        "sha256:c4bcb441de0554ebb20e3feb2b98a65cc435750539a2c951eb7be710ff191221",
        "16f4ce7417c632ebd0e7bb7bfcd50a953d68565bc10c75b91ba5ced7bd0a6b63",
    ),
    "homeassistant": (
        "local/n3w-homeassistant:2026.10.4-5881590f",
        "sha256:31bc185bfa185ed3dddce2f5bab867eb7d4ae96302bfd8b7f839fb0a9d5b7365",
        "f9fe47b63d7c56131e6db9fdfa80a460e3a6766eedb997c9527183cf19aaa1e9",
    ),
    "broker": (
        "local/n3w-mosquitto:2.1.4-5d96ab48",
        "sha256:77c0c69f40d3e57b7f4d964188e4fa8b280af80a7894fbdb3cfeb4b5e7f5657b",
        "b4e002c7eb494812629b1a99d7e53b712d5f2239460c99334556976b6fdad492",
    ),
}
BACKUP_NAME = "s1-06-recovery-predecessor-592bdeb1"
ACTIVE_UNITS = ("n3w-t1-ha-recovery-retry.timer", "n3w-t1-ha-ota-ipc.socket")
WORKER_UNITS = ("n3w-t1-ha-recovery-retry.service", "n3w-t1-ha-ota-ipc.service")
STARTUP_UNIT = "n3w-t1-ha-recovery-startup.service"


class Stop(RuntimeError):
    pass


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise Stop(reason)


def load_package(package: Path):
    pyz = package / "ha-recovery.pyz"
    require(digest(pyz.read_bytes()) == TARGET_PYZ, "candidate_pyz_digest_mismatch")
    sys.path.insert(0, str(pyz.resolve()))
    from n3w_t1_core_updater_ha_recovery_deploy import DESTINATIONS, _verified_package

    head, payload = _verified_package(package, TARGET_MANIFEST)
    require(head == TARGET_SOURCE, "candidate_source_mismatch")
    return DESTINATIONS, payload


def unit_state(unit: str) -> str:
    return subprocess.run(
        ("/usr/bin/systemctl", "show", "--property=ActiveState", "--value", unit),
        capture_output=True, check=True, text=True, timeout=30,
    ).stdout.strip()


def systemctl(*args: str) -> None:
    subprocess.run(("/usr/bin/systemctl", *args), capture_output=True, check=True, timeout=90)


def verify_runtime(store) -> None:
    from n3w_t1_core_updater_host import LocalHost
    from n3w_t1_core_updater_product_intent import ProductIntents

    fingerprint = subprocess.check_output(
        ("/usr/bin/ssh-keygen", "-lf", "/etc/ssh/ssh_host_ed25519_key.pub", "-E", "sha256"),
        text=True, timeout=10,
    ).split()[1]
    require(fingerprint == HOST_FINGERPRINT, "spare_t1_fingerprint_mismatch")
    store.require_idle()
    require(not ProductIntents(store).pending(), "product_intent_pending")
    authority = store.root / "signed-releases"
    require(not authority.is_symlink() and (not authority.exists() or authority.is_dir()), "authority_path_invalid")
    require(
        not any(os.path.lexists(authority / name) for name in ("trust.json", "accepted-release.json"))
        and not list(authority.glob("*-product-approval.json")),
        "signed_authority_already_present",
    )
    observed = LocalHost().inspect_v2()
    for component, expected in EXPECTED_IMAGES.items():
        runtime = observed["runtime"][component]
        actual = (runtime["image_ref"], runtime["image_id"], runtime["runtime_contract_sha256"])
        require(
            actual == expected
            and runtime["platform"] == "linux/arm64"
            and observed["image_binding_modes"][component] == "dynamic",
            f"predecessor_runtime_drift:{component}",
        )


def read_regular(path: Path, mode: int) -> bytes:
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        meta = os.fstat(stream.fileno())
        require(
            stat.S_ISREG(meta.st_mode) and meta.st_uid == os.geteuid()
            and stat.S_IMODE(meta.st_mode) == mode,
            f"unsafe_file_metadata:{path.name}",
        )
        return stream.read()


def measure(root: Path, destinations: dict[str, str], payload: dict[str, bytes]):
    from n3w_t1_core_updater_ha_recovery_deploy import _validate_path

    actual = {}
    content = {}
    for name, relative in destinations.items():
        path = root / relative
        data = read_regular(path, 0o644)
        require(_validate_path(root, path, data), f"installed_file_missing:{name}")
        sha = digest(data)
        content[name] = data
        actual[name] = {
            "actual": sha,
            "predecessor": ORIGINAL_DIGESTS.get(name, digest(payload[name])),
            "target": digest(payload[name]),
        }
    return content, actual


def verify_authorization(path: Path, action: str) -> None:
    require(path.parent == Path("/root") and path.parent.resolve() == Path("/root"), "authorization_must_be_in_root")
    expected = {
        "scope": "spare_t1_s1_06_recovery_replacement",
        "action": action,
        "host_fingerprint": HOST_FINGERPRINT,
        "target_manifest_sha256": TARGET_MANIFEST,
        "predecessor_sha256": ORIGINAL_DIGESTS,
    }
    require(path.name == "s1-06-recovery-authorization.json", "authorization_filename_invalid")
    document = json.loads(read_regular(path, 0o600))
    require(isinstance(document, dict), "authorization_invalid")
    expires_at = document.pop("expires_at_unix", None)
    require(
        document == expected and type(expires_at) is int and time.time() < expires_at,
        "authorization_scope_or_expiry_invalid",
    )


def sync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def write_atomic(path: Path, content: bytes, mode: int) -> None:
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), mode)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        sync_directory(path.parent)
    finally:
        temporary.unlink(missing_ok=True)


def backup_originals(backup: Path, originals: dict[str, bytes]) -> None:
    require(not os.path.lexists(backup), "replacement_already_claimed")
    with tempfile.TemporaryDirectory(prefix=".s1-06-recovery-", dir=backup.parent) as staging:
        work = Path(staging) / BACKUP_NAME
        work.mkdir(mode=0o700)
        for name, sha in ORIGINAL_DIGESTS.items():
            require(digest(originals[name]) == sha, f"backup_source_drift:{name}")
            write_atomic(work / name, originals[name], 0o600)
        require(load_backup(work) == {name: originals[name] for name in ORIGINAL_DIGESTS}, "backup_readback_failed")
        os.rename(work, backup)
        sync_directory(backup.parent)


def load_backup(backup: Path) -> dict[str, bytes]:
    meta = backup.lstat()
    require(
        stat.S_ISDIR(meta.st_mode) and stat.S_IMODE(meta.st_mode) == 0o700
        and meta.st_uid == os.geteuid(),
        "backup_directory_invalid",
    )
    content = {name: read_regular(backup / name, 0o600) for name in ORIGINAL_DIGESTS}
    require({name: digest(data) for name, data in content.items()} == ORIGINAL_DIGESTS, "backup_digest_mismatch")
    return content


def publish(root: Path, destinations: dict[str, str], files: dict[str, bytes]) -> None:
    for name in ORIGINAL_DIGESTS:
        write_atomic(root / destinations[name], files[name], 0o644)
    require(
        all(read_regular(root / destinations[name], 0o644) == files[name] for name in ORIGINAL_DIGESTS),
        "post_write_readback_failed",
    )


def replace_or_restore(action: str, root: Path, store, destinations, payload, authorization: Path) -> dict:
    backup = store.root / BACKUP_NAME
    with store.lock():
        verify_authorization(authorization, action)
        verify_runtime(store)
        require(unit_state(STARTUP_UNIT) == "inactive", "startup_worker_active")
        originals, measured = measure(root, destinations, payload)
        if action == "apply":
            require(all(item["actual"] == item["predecessor"] for item in measured.values()), "installed_predecessor_drift")
            require(all(unit_state(unit) == "active" for unit in ACTIVE_UNITS), "control_units_not_active")
            backup_originals(backup, originals)
        else:
            require(
                all(item["actual"] in (item["predecessor"], item["target"]) for item in measured.values()),
                "installed_recovery_unknown_version",
            )
        rollback = load_backup(backup)
        try:
            systemctl("stop", *ACTIVE_UNITS)
            systemctl("stop", *WORKER_UNITS)
            require(all(unit_state(unit) == "inactive" for unit in (*ACTIVE_UNITS, *WORKER_UNITS)), "control_worker_not_quiesced")
            store.require_idle()
            publish(root, destinations, payload if action == "apply" else rollback)
            systemctl("daemon-reload")
            verify_runtime(store)
            systemctl("start", *ACTIVE_UNITS)
            require(all(unit_state(unit) == "active" for unit in ACTIVE_UNITS), "control_units_not_restored")
        except Exception:
            try:
                systemctl("stop", *ACTIVE_UNITS, *WORKER_UNITS)
                require(
                    all(unit_state(unit) == "inactive" for unit in (*ACTIVE_UNITS, *WORKER_UNITS)),
                    "control_worker_not_quiesced",
                )
                store.require_idle()
                publish(root, destinations, rollback)
                systemctl("daemon-reload")
                systemctl("start", *ACTIVE_UNITS)
                require(all(unit_state(unit) == "active" for unit in ACTIVE_UNITS), "control_units_not_restored")
            except Exception as error:
                raise Stop("recovery_file_rollback_requires_operator_review") from error
            raise Stop("replacement_stopped_predecessor_restored") from None
    return {"status": "APPLIED" if action == "apply" else "RESTORED", "backup": str(backup)}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("check", "apply", "restore"))
    parser.add_argument("--recovery-dir", type=Path, required=True)
    parser.add_argument("--authorization-file", type=Path)
    args = parser.parse_args()
    try:
        require(os.geteuid() == 0, "root_required")
        destinations, payload = load_package(args.recovery_dir.resolve())
        from n3w_t1_core_updater_v2_state import V2StateStore

        store = V2StateStore()
        require(store.root.is_dir(), "installed_state_root_missing")
        if args.action == "check":
            verify_runtime(store)
            _, measured = measure(Path("/"), destinations, payload)
            ready = all(item["actual"] == item["predecessor"] for item in measured.values())
            result = {
                "status": "PREDECESSOR_MATCH" if ready else "PREDECESSOR_DRIFT",
                "files": measured,
                "unit_active_states": {unit: unit_state(unit) for unit in (*ACTIVE_UNITS, STARTUP_UNIT)},
            }
        else:
            require(args.authorization_file is not None, "authorization_file_required")
            result = replace_or_restore(args.action, Path("/"), store, destinations, payload, args.authorization_file)
    except (OSError, RuntimeError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as error:
        reason = str(error) if isinstance(error, Stop) else type(error).__name__
        print(json.dumps({"status": "STOP", "reason": reason}, sort_keys=True))
        return 1
    print(json.dumps(result, sort_keys=True, indent=2))
    return int(result["status"] == "PREDECESSOR_DRIFT")


if __name__ == "__main__":
    raise SystemExit(main())
