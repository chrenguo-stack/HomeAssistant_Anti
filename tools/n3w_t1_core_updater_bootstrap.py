#!/usr/bin/env python3
"""Stable host entry for selecting a verified Updater slot without importing it."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

STATE_ROOT = Path("/var/lib/n3w-t1-core-updater")
RELEASES_ROOT = Path("/opt/n3w-t1-core-updater/releases")
ACTIVATION_RECORD = "updater-activation.json"
ACTIVATION_SCHEMA = "gh.n3w-t1-core-updater-activation/1"
INSTALLED_RECORD = "updater-installed.json"
INSTALLED_SCHEMA = "gh.n3w-t1-core-updater-installed/1"
RECOVERY_COMMAND = "--recover-updater"
RESUME_COMMAND = "--resume-updater-recovery"
CHECK_TRIAL_COMMAND = "--check-updater-trial"
ACTIVE_PHASES = {"ARMING", "TRIAL", "RESTORING"}
TERMINAL_PHASES = {"COMMITTED", "ROLLED_BACK"}
_SHA256 = re.compile(r"[a-f0-9]{64}")
_VERSION = re.compile(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}")
_BOOT_ID = re.compile(rb"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_RECORD_LIMIT = 8192
_PYZ_LIMIT = 32 * 1024 * 1024


class BootstrapError(RuntimeError):
    """An unavailable or untrusted activation fact."""


@dataclass(frozen=True)
class Slot:
    version: str
    pyz_sha256: str

    @classmethod
    def read(cls, value: object) -> Slot:
        if not isinstance(value, dict) or value.keys() != {"version", "pyz_sha256"}:
            raise BootstrapError("updater_slot_invalid")
        version = value["version"]
        if not isinstance(version, str) or len(version) > 64 or _VERSION.fullmatch(version) is None:
            raise BootstrapError("updater_slot_invalid")
        return cls(version, _digest(value["pyz_sha256"]))


def _digest(value: object) -> str:
    if not isinstance(value, str) or _SHA256.fullmatch(value) is None:
        raise BootstrapError("updater_activation_digest_invalid")
    return value


def _unique_fields(fields: list[tuple]) -> dict:
    result = {}
    for name, value in fields:
        if name in result:
            raise BootstrapError("updater_activation_duplicate_field")
        result[name] = value
    return result


def _private_directory(root: Path) -> int:
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(root, flags)
    try:
        entry = os.fstat(directory)
        if (
            root.resolve(strict=True) != root
            or not os.path.samestat(entry, root.lstat())
            or entry.st_uid != os.geteuid()
            or entry.st_mode & 0o077
        ):
            raise BootstrapError("updater_activation_directory_invalid")
    except BaseException:
        os.close(directory)
        raise
    return directory


def _read_record(directory: int, name: str) -> dict | None:
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        descriptor = os.open(name, flags, dir_fd=directory)
    except FileNotFoundError:
        return None
    with os.fdopen(descriptor, "rb") as stream:
        entry = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(entry.st_mode) or stat.S_IMODE(entry.st_mode) != 0o600
            or entry.st_uid != os.geteuid() or entry.st_nlink != 1
            or not 0 < entry.st_size <= _RECORD_LIMIT
        ):
            raise BootstrapError("updater_activation_file_invalid")
        raw = stream.read(_RECORD_LIMIT + 1)
    if not 0 < len(raw) <= _RECORD_LIMIT:
        raise BootstrapError("updater_activation_file_invalid")
    try:
        record = json.loads(raw, object_pairs_hook=_unique_fields)
    except (ValueError, RecursionError) as error:
        raise BootstrapError("updater_activation_record_invalid") from error
    if not isinstance(record, dict):
        raise BootstrapError("updater_activation_record_invalid")
    return record


def _read_activation(directory: int) -> dict | None:
    record = _read_record(directory, ACTIVATION_RECORD)
    if record is None:
        return None
    if (
        record.keys() != {"schema", "phase", "accepted", "transaction"}
        or record["schema"] != ACTIVATION_SCHEMA
        or not isinstance(record["phase"], str)
        or record["phase"] not in ACTIVE_PHASES | TERMINAL_PHASES
    ):
        raise BootstrapError("updater_activation_record_invalid")
    accepted = Slot.read(record["accepted"])
    tx = record["transaction"]
    if tx is None and record["phase"] == "COMMITTED":
        return record
    if not isinstance(tx, dict) or tx.keys() != {
        "candidate", "authorization_sha256", "manifest_sha256", "boot_sha256", "deadline_monotonic",
    }:
        raise BootstrapError("updater_activation_transaction_invalid")
    candidate = Slot.read(tx["candidate"])
    if (
        type(tx["deadline_monotonic"]) is not int or tx["deadline_monotonic"] <= 0
        or (record["phase"] == "COMMITTED") != (candidate == accepted)
        or (candidate.version == accepted.version and candidate != accepted)
    ):
        raise BootstrapError("updater_activation_transaction_invalid")
    for name in ("authorization_sha256", "manifest_sha256", "boot_sha256"):
        _digest(tx[name])
    return record


def require_updater_idle(root: Path) -> None:
    """Called with the existing host lock before allowing a new business write."""
    directory = _private_directory(root)
    try:
        record = _read_activation(directory)
        if record is not None and record["phase"] in ACTIVE_PHASES:
            raise BootstrapError("updater_maintenance_active")
    finally:
        os.close(directory)


def _verified_pyz(releases: Path, slot: Slot) -> Path:
    path = releases / slot.version / "ha-recovery.pyz"
    if path.resolve(strict=True) != path:
        raise BootstrapError("updater_slot_path_invalid")
    for directory in (releases, path.parent):
        entry = directory.lstat()
        if not stat.S_ISDIR(entry.st_mode) or entry.st_uid != os.geteuid() or entry.st_mode & 0o022:
            raise BootstrapError("updater_slot_path_invalid")
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        entry = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(entry.st_mode) or entry.st_uid != os.geteuid()
            or entry.st_mode & 0o022 or not 0 < entry.st_size <= _PYZ_LIMIT
        ):
            raise BootstrapError("updater_slot_file_invalid")
        raw = stream.read(_PYZ_LIMIT + 1)
    if len(raw) != entry.st_size or hashlib.sha256(raw).hexdigest() != slot.pyz_sha256:
        raise BootstrapError("updater_slot_digest_mismatch")
    return path


def _boot_sha256() -> str:
    value = Path("/proc/sys/kernel/random/boot_id").read_bytes().strip()
    if _BOOT_ID.fullmatch(value) is None:
        raise BootstrapError("updater_boot_identity_unavailable")
    return hashlib.sha256(value).hexdigest()


def _write_record(root: Path, directory: int, name: str, record: dict) -> None:
    if not os.path.samestat(os.fstat(directory), root.lstat()):
        raise BootstrapError("updater_activation_directory_changed")
    descriptor, temporary = tempfile.mkstemp(prefix=".updater-activation-", dir=root)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(record, stream, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(Path(temporary).name, name, src_dir_fd=directory, dst_dir_fd=directory)
        os.fsync(directory)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _version(value: object) -> tuple[int, ...]:
    if not isinstance(value, str) or len(value) > 64 or _VERSION.fullmatch(value) is None:
        raise BootstrapError("updater_slot_invalid")
    return tuple(int(part) for part in value.split("."))


def _read_installed(directory: int, accepted: Slot) -> dict:
    installed = _read_record(directory, INSTALLED_RECORD)
    if (
        installed is None
        or installed.keys() != {"schema", "updater_version", "updater_pyz_sha256", "highest_accepted_version"}
        or installed["schema"] != INSTALLED_SCHEMA
        or installed["updater_version"] != accepted.version
        or installed["updater_pyz_sha256"] != accepted.pyz_sha256
        or _version(installed["highest_accepted_version"]) < _version(accepted.version)
    ):
        raise BootstrapError("updater_installed_slot_mismatch")
    return installed


def _raise_watermark(root: Path, directory: int, installed: dict, target: Slot) -> None:
    if _version(installed["highest_accepted_version"]) < _version(target.version):
        _write_record(root, directory, INSTALLED_RECORD, {**installed, "highest_accepted_version": target.version})


def read_accepted_slot(state_root: Path, releases: Path) -> tuple[Slot, Path]:
    """Inspect the selected predecessor while the maintenance caller holds the host lock."""
    directory = _private_directory(state_root)
    try:
        record = _read_activation(directory)
        if record is None or record["phase"] not in TERMINAL_PHASES:
            raise BootstrapError("updater_accepted_slot_unavailable")
        accepted = Slot.read(record["accepted"])
        _read_installed(directory, accepted)
        return accepted, _verified_pyz(releases, accepted)
    finally:
        os.close(directory)


def arm_prepared_trial(
    root: Path, releases: Path, accepted: Slot, target: Slot, *,
    authorization_sha256: str, manifest_sha256: str, expires_at_unix: int,
) -> None:
    """Persist the consumed version and recovery responsibility before enabling a trial."""
    directory = _private_directory(root)
    try:
        record = _read_activation(directory)
        if record is None or record["phase"] not in TERMINAL_PHASES or Slot.read(record["accepted"]) != accepted:
            raise BootstrapError("updater_accepted_slot_unavailable")
        installed = _read_installed(directory, accepted)
        if _version(target.version) <= _version(installed["highest_accepted_version"]):
            raise BootstrapError("updater_release_replay_or_downgrade")
        _verified_pyz(releases, accepted)
        _verified_pyz(releases, target)
        lifetime = min(300, expires_at_unix - time.time())
        if lifetime < 1:
            raise BootstrapError("updater_trial_authorization_expired")
        trial = {
            **record,
            "phase": "ARMING",
            "transaction": {
                "candidate": {"version": target.version, "pyz_sha256": target.pyz_sha256},
                "authorization_sha256": _digest(authorization_sha256),
                "manifest_sha256": _digest(manifest_sha256),
                "boot_sha256": _boot_sha256(),
                "deadline_monotonic": int(time.monotonic() + lifetime),
            },
        }
        _write_record(root, directory, ACTIVATION_RECORD, trial)
        _raise_watermark(root, directory, installed, target)
        _write_record(root, directory, ACTIVATION_RECORD, {**trial, "phase": "TRIAL"})
    finally:
        os.close(directory)


def select_updater(
    state_root: Path, releases: Path, *, restore: bool = False,
    boot_sha256: str | None = None, now: int | None = None,
) -> tuple[Path, str]:
    """Select the accepted slot and record unfinished rollback when a trial cannot continue."""
    directory = _private_directory(state_root)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        record = _read_activation(directory)
        if record is None:
            raise BootstrapError("updater_activation_record_missing")
        phase = record["phase"]
        accepted = Slot.read(record["accepted"])
        path = _verified_pyz(releases, accepted)
        if phase in {"ARMING", "TRIAL"}:
            tx = record["transaction"]
            if (
                phase == "ARMING" or restore
                or (boot_sha256 if boot_sha256 is not None else _boot_sha256()) != tx["boot_sha256"]
                or (now if now is not None else int(time.monotonic())) >= tx["deadline_monotonic"]
            ):
                installed = _read_installed(directory, accepted)
                _raise_watermark(state_root, directory, installed, Slot.read(tx["candidate"]))
                _write_record(state_root, directory, ACTIVATION_RECORD, {**record, "phase": "RESTORING"})
                phase = "RESTORING"
        return path, phase
    finally:
        os.close(directory)


def check_trial_slot(state_root: Path, releases: Path) -> dict:
    """Check that the armed candidate is eligible to start without launching it."""
    directory = _private_directory(state_root)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        record = _read_activation(directory)
        if record is None or record["phase"] != "TRIAL":
            raise BootstrapError("updater_trial_not_armed")
        tx = record["transaction"]
        if tx["boot_sha256"] != _boot_sha256() or int(time.monotonic()) >= tx["deadline_monotonic"]:
            raise BootstrapError("updater_trial_expired")
        target = Slot.read(tx["candidate"])
        installed = _read_installed(directory, Slot.read(record["accepted"]))
        if installed["highest_accepted_version"] != target.version:
            raise BootstrapError("updater_trial_watermark_not_durable")
        _verified_pyz(releases, target)
        return {"phase": "TRIAL", "updater_version": target.version, "updater_pyz_sha256": target.pyz_sha256}
    finally:
        os.close(directory)


def main(
    argv: list[str] | None = None, *, state_root: Path = STATE_ROOT, releases: Path = RELEASES_ROOT,
) -> int:
    args = sys.argv[1:] if argv is None else argv
    restore = args == [RECOVERY_COMMAND]
    try:
        if args == [CHECK_TRIAL_COMMAND]:
            print(json.dumps(check_trial_slot(state_root, releases), sort_keys=True))
            return 0
        path, phase = select_updater(state_root, releases, restore=restore)
        if restore or args == [RESUME_COMMAND]:
            print(json.dumps({"phase": phase, "recovery_required": phase in ACTIVE_PHASES}, sort_keys=True))
            return 0
        os.execv(sys.executable, (sys.executable, "-I", str(path), *args))
    except BootstrapError as error:
        print(str(error), file=sys.stderr)
        return 1
    except OSError:
        print("updater_bootstrap_io_unavailable", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
