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
RECOVERY_COMMAND = "--recover-updater"
ACTIVE_PHASES = {"TRIAL", "RESTORING"}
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


def _read_activation(directory: int) -> dict | None:
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        descriptor = os.open(ACTIVATION_RECORD, flags, dir_fd=directory)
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
    if (
        not isinstance(record, dict)
        or record.keys() != {"schema", "phase", "accepted", "transaction"}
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


def _save_restoring(root: Path, directory: int, record: dict) -> None:
    if not os.path.samestat(os.fstat(directory), root.lstat()):
        raise BootstrapError("updater_activation_directory_changed")
    descriptor, name = tempfile.mkstemp(prefix=".updater-activation-", dir=root)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump({**record, "phase": "RESTORING"}, stream, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(Path(name).name, ACTIVATION_RECORD, src_dir_fd=directory, dst_dir_fd=directory)
        os.fsync(directory)
    finally:
        Path(name).unlink(missing_ok=True)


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
        path = _verified_pyz(releases, Slot.read(record["accepted"]))
        if phase == "TRIAL":
            tx = record["transaction"]
            if (
                restore or (boot_sha256 if boot_sha256 is not None else _boot_sha256()) != tx["boot_sha256"]
                or (now if now is not None else int(time.monotonic())) >= tx["deadline_monotonic"]
            ):
                _save_restoring(state_root, directory, record)
                phase = "RESTORING"
        return path, phase
    finally:
        os.close(directory)


def main(
    argv: list[str] | None = None, *, state_root: Path = STATE_ROOT, releases: Path = RELEASES_ROOT,
) -> int:
    args = sys.argv[1:] if argv is None else argv
    restore = args == [RECOVERY_COMMAND]
    try:
        path, phase = select_updater(state_root, releases, restore=restore)
        if restore:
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
