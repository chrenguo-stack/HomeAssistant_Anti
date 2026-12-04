#!/usr/bin/env python3
"""Perform the one-time R2 to slot-based Updater migration and recover an interrupted attempt."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import platform
import re
import stat
import sys
import time
import zipfile
from pathlib import Path

import n3w_t1_core_updater_bootstrap as bootstrap
from n3w_t1_core_updater_common import UpdaterError
from n3w_t1_core_updater_ha_ipc import IPC_SERVICE_UNIT, IPC_SOCKET_UNIT, read_local_release_input
from n3w_t1_core_updater_ha_recovery_deploy import (
    ARCHIVE, BOOTSTRAP_INSTALL_SCHEMA, BOOTSTRAP_UNITS, DESTINATIONS, MANIFEST, SCHEMA, _sync_directory,
)
from n3w_t1_core_updater_ha_recovery_startup import RECOVERY_STARTUP_UNIT, RECOVERY_TIMER
from n3w_t1_core_updater_host import LocalHost
from n3w_t1_core_updater_product_intent import ProductIntents
from n3w_t1_core_updater_v2_common import UpdaterV2Error, canonical, safe_error_code
from n3w_t1_core_updater_v2_state import (
    UPDATER_MIGRATION_FIELDS, UPDATER_MIGRATION_RECORD, UPDATER_MIGRATION_SCHEMA, V2StateStore,
)

PACKAGE_SCHEMA = "gh.n3w-t1-updater-first-migration-package/1"
AUTH_SCHEMA = "gh.n3w-t1-updater-first-migration-authorization/1"
R2_SHA = "5be82d4e9868fbcfc7ef63c991c06152c43ae6e227b4ce9dc036d25f3e756c28"
FROZEN_HEAD = "80e45af247bf260c2bd54e51acb7689a93d7bdeb"
FROZEN_ARTIFACT = 15860198124
CANDIDATE_SHA = "3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05"
BOOTSTRAP_SHA = "83a469085a263adbba3f178932e3ade4fbafd26609f7b9ccf8aabb77fee9a9c2"
SPARE_FINGERPRINT = b"SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE"
ENTRY = Path("/") / DESTINATIONS[ARCHIVE]
BACKUP = ENTRY.parent / "r2-original" / ARCHIVE
BRIDGE_VERSION = "0.1.0"
BOOTSTRAP_RECORD = "updater-bootstrap.json"
TRIAL_FILES = ("updater-trust.json", "updater-trial-authorization.json")
RECOVERY_SERVICE, RECOVERY_TIMER_INDEPENDENT = BOOTSTRAP_UNITS
SIZE_LIMIT = 8 * 1024 * 1024
PHASES = {"PENDING", "ROLLING_BACK", "ROLLED_BACK", "COMMITTED"}
AUTH_FIELDS = {"schema", "manifest_sha256", "boot_sha256", "device_sha256", "baseline_sha256", "expires_at_unix"}


class MigrationError(RuntimeError):
    """The migration cannot certify its requested state."""


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise MigrationError(reason)


def document(raw: bytes) -> dict:
    data = json.loads(raw, object_pairs_hook=bootstrap._unique_fields)
    require(isinstance(data, dict), "migration_document_invalid")
    return data


def members(raw: bytes, names: set[str]) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        entries = archive.infolist()
        require(
            len(entries) == len(names) and set(archive.namelist()) == names
            and all(entry.filename == entry.orig_filename and not entry.is_dir() for entry in entries)
            and sum(entry.file_size for entry in entries) <= SIZE_LIMIT,
            "migration_archive_members_invalid",
        )
        return {name: archive.read(name) for name in names}


def package_files(raw: bytes, names: set[str], schema: str, source: str) -> dict[str, bytes]:
    files = members(raw, names | {MANIFEST})
    manifest = document(files[MANIFEST])
    require(
        manifest == {"schema": schema, "source_head": source, "files": {name: digest(files[name]) for name in names}},
        "migration_payload_manifest_mismatch",
    )
    return files


def read_exact(path: Path, mode: int, *, absent=False) -> bytes | None:
    try:
        path.lstat()
    except FileNotFoundError:
        if absent:
            return None
        raise
    check_parents(path)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        metadata = os.fstat(stream.fileno())
        require(
            stat.S_ISREG(metadata.st_mode) and metadata.st_uid == 0 and metadata.st_gid == 0
            and stat.S_IMODE(metadata.st_mode) == mode and metadata.st_nlink == 1
            and 0 < metadata.st_size <= SIZE_LIMIT,
            "migration_file_untrusted",
        )
        raw = stream.read(SIZE_LIMIT + 1)
        require(len(raw) == metadata.st_size, "migration_file_changed")
        return raw


def check_parents(path: Path) -> None:
    for parent in path.parents:
        metadata = parent.lstat()
        require(
            stat.S_ISDIR(metadata.st_mode) and metadata.st_uid == 0 and not metadata.st_mode & 0o022,
            "migration_directory_untrusted",
        )


def staging(path: Path) -> Path:
    temporary = path.with_name(f".{path.name}.migration-part")
    try:
        metadata = temporary.lstat()
    except FileNotFoundError:
        return temporary
    require(stat.S_ISREG(metadata.st_mode) and metadata.st_uid == 0 and metadata.st_gid == 0
            and metadata.st_nlink == 1 and stat.S_IMODE(metadata.st_mode) in (0o600, 0o644),
            "migration_staging_file_untrusted")
    temporary.unlink()
    return temporary


def publish(path: Path, raw: bytes, mode: int) -> None:
    """Make the data and its final directory entry durable before proceeding."""
    check_parents(path)
    temporary = staging(path)
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), mode)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        _sync_directory(path.parent)
        require(read_exact(path, mode) == raw, "migration_write_readback_failed")
    finally:
        temporary.unlink(missing_ok=True)


def directory(path: Path, mode: int) -> None:
    check_parents(path)
    path.mkdir(mode=mode, exist_ok=True)
    metadata = path.lstat()
    require(
        stat.S_ISDIR(metadata.st_mode) and metadata.st_uid == 0 and metadata.st_gid == 0
        and stat.S_IMODE(metadata.st_mode) == mode,
        "migration_directory_untrusted",
    )
    _sync_directory(path.parent)


class Package:
    def __init__(self, raw: bytes, expected: str, executor: bytes):
        archive = members(raw, {MANIFEST, "bridge.zip", "bootstrap.zip"})
        manifest = document(archive[MANIFEST])
        source = manifest.get("source_head")
        require(
            digest(archive[MANIFEST]) == expected and isinstance(source, str)
            and re.fullmatch(r"[a-f0-9]{40}", source) is not None,
            "migration_package_binding_invalid",
        )
        require(manifest == {
            "schema": PACKAGE_SCHEMA, "source_head": source, "executor_sha256": digest(executor),
            "r2_sha256": R2_SHA, "candidate_source_head": FROZEN_HEAD, "candidate_artifact_id": FROZEN_ARTIFACT,
            "candidate_pyz_sha256": CANDIDATE_SHA, "bootstrap_zip_sha256": BOOTSTRAP_SHA,
            "bridge_version": BRIDGE_VERSION, "bridge_zip_sha256": digest(archive["bridge.zip"]),
        } and digest(archive["bootstrap.zip"]) == BOOTSTRAP_SHA, "migration_package_binding_invalid")
        self.digest = expected
        self.bridge = package_files(archive["bridge.zip"], set(DESTINATIONS), SCHEMA, source)
        self.base = package_files(archive["bootstrap.zip"], {ARCHIVE, *BOOTSTRAP_UNITS}, BOOTSTRAP_INSTALL_SCHEMA, FROZEN_HEAD)
        self.slot = bootstrap.Slot(BRIDGE_VERSION, digest(self.bridge[ARCHIVE]))
        require(self.slot.pyz_sha256 not in {R2_SHA, CANDIDATE_SHA}, "migration_bridge_identity_invalid")


class Runtime(bootstrap.HostRuntime):
    def unit(self, name: str, property_name: str) -> str:
        return self._run(("/usr/bin/systemctl", "show", "-p", property_name, "--value", name)).decode()

    def control(self, *args: str) -> None:
        self._run(("/usr/bin/systemctl", *args), timeout=30)

    def device(self) -> str:
        require(platform.system() == "Linux" and platform.machine() in ("aarch64", "arm64"), "migration_spare_required")
        fields = self._run((
            "/usr/bin/ssh-keygen", "-lf", "/etc/ssh/ssh_host_ed25519_key.pub", "-E", "sha256",
        )).split()
        require(len(fields) > 1 and fields[1] == SPARE_FINGERPRINT, "migration_spare_identity_mismatch")
        return digest(fields[1])

    def boot(self) -> str:
        return bootstrap._boot_sha256()

    def images(self) -> dict:
        runtime = LocalHost()._observe_runtime_bindings_v2()["runtime"]
        return {
            key: {field: value[field] for field in ("image_id", "image_ref", "platform")}
            for key, value in runtime.items()
        }

    def verify_r2(self) -> None:
        command = (sys.executable, "-I", str(ENTRY))
        require(
            self._run((*command, "--manager-recovery-capability")) == b"MANAGER_RECOVERY_GUARD_V2",
            "migration_r2_recovery_unavailable",
        )
        for option in bootstrap._SLOT_GUARDS:
            self._run((*command, option))


def clear(path: Path, content: bytes, mode: int) -> None:
    existing = read_exact(path, mode, absent=True)
    if existing is not None:
        require(existing == content, "migration_owned_file_drift")
        path.unlink()
    if path.parent.is_dir():
        check_parents(path)
        staging(path)
        _sync_directory(path.parent)


class Migration:
    def __init__(self, package: Package, runtime: Runtime):
        self.package = package
        self.runtime = runtime
        self.store = V2StateStore()
        self.state = self.store.root
        self.journal = self.state / UPDATER_MIGRATION_RECORD
        self.slot = bootstrap.RELEASES_ROOT / package.slot.version / ARCHIVE
        self.units = {name: Path("/etc/systemd/system") / name for name in BOOTSTRAP_UNITS}
        accepted = {"version": package.slot.version, "pyz_sha256": package.slot.pyz_sha256}
        self.data = {
            self.state / bootstrap.INSTALLED_RECORD: canonical({
                "schema": bootstrap.INSTALLED_SCHEMA, "updater_version": package.slot.version,
                "updater_pyz_sha256": package.slot.pyz_sha256, "highest_accepted_version": package.slot.version,
            }),
            self.state / bootstrap.ACTIVATION_RECORD: canonical({
                "schema": bootstrap.ACTIVATION_SCHEMA, "phase": "COMMITTED", "accepted": accepted, "transaction": None,
            }),
            self.state / BOOTSTRAP_RECORD: package.base[MANIFEST],
        }

    def read_journal(self) -> dict | None:
        raw = read_exact(self.journal, 0o600, absent=True)
        if raw is None:
            return None
        record = document(raw)
        require(
            record.keys() == UPDATER_MIGRATION_FIELDS and record["schema"] == UPDATER_MIGRATION_SCHEMA
            and isinstance(record["phase"], str) and record["phase"] in PHASES
            and all(isinstance(record[key], str) and re.fullmatch(r"[a-f0-9]{64}", record[key])
                    for key in UPDATER_MIGRATION_FIELDS - {"schema", "phase"})
            and record["manifest_sha256"] == self.package.digest
            and record["device_sha256"] == self.runtime.device(),
            "migration_journal_binding_invalid",
        )
        return record

    def record(self, entry: dict, phase: str) -> dict:
        entry = {**entry, "phase": phase}
        publish(self.journal, canonical(entry), 0o600)
        return entry

    def read_entry(self) -> bytes:
        return read_exact(ENTRY, 0o644)

    def baseline(self) -> str:
        _, active = self.store.read_transaction_snapshot()
        require(active is None and not ProductIntents(self.store).pending(), "migration_business_activity")
        ledger_paths = (self.store.path, self.store.legacy_path, self.store.broker_path, self.store.ha_usb_path)
        ledgers = {}
        for path in ledger_paths:
            raw = read_exact(path, 0o600, absent=True)
            ledgers[path.name] = digest(raw) if raw is not None else None
        for name, relative in DESTINATIONS.items():
            if name != ARCHIVE:
                require(read_exact(Path("/") / relative, 0o644) == self.package.bridge[name],
                        "migration_legacy_payload_drift")
        require(
            all(self.runtime.unit(unit, "UnitFileState") == "enabled"
                for unit in (IPC_SOCKET_UNIT, RECOVERY_STARTUP_UNIT, RECOVERY_TIMER))
            and self.runtime.unit(RECOVERY_TIMER, "ActiveState") == "active",
            "migration_legacy_services_drift",
        )
        return digest(canonical({"ledgers": ledgers, "images": self.runtime.images()}))

    def check_original(self) -> dict:
        entry = self.read_entry()
        require(digest(entry) == R2_SHA, "migration_r2_binding_mismatch")
        require(self.read_journal() is None, "migration_authorization_already_claimed")
        require(
            not any(os.path.lexists(path) for path in (
                BACKUP.parent, bootstrap.RELEASES_ROOT, *self.units.values(), *self.data,
                *(self.state / name for name in TRIAL_FILES),
            )),
            "migration_existing_enrollment",
        )
        require(all(self.runtime.unit(unit, "LoadState") == "not-found" for unit in self.units),
                "migration_existing_recovery_units")
        self.runtime.verify_r2()
        self.runtime.verify_ipc(ENTRY)
        return {"schema": AUTH_SCHEMA, "manifest_sha256": self.package.digest,
                "boot_sha256": self.runtime.boot(), "device_sha256": self.runtime.device(),
                "baseline_sha256": self.baseline()}

    def plan(self) -> dict:
        os.close(bootstrap._private_directory(self.state))
        with self.store.lock():
            return self.check_original()

    def authorize(self, raw: bytes, observed: dict) -> dict:
        auth = document(raw)
        require(
            auth.keys() == AUTH_FIELDS and all(auth[key] == value for key, value in observed.items())
            and type(auth["expires_at_unix"]) is int and 0 < auth["expires_at_unix"] - time.time() <= 3600,
            "migration_authorization_invalid",
        )
        return {"schema": UPDATER_MIGRATION_SCHEMA, "authorization_sha256": digest(raw),
                **{key: observed[key] for key in ("manifest_sha256", "boot_sha256", "device_sha256", "baseline_sha256")}}

    def preserve_r2(self) -> bytes:
        directory(BACKUP.parent, 0o700)
        original = read_exact(BACKUP, 0o600, absent=True)
        if original is None:
            original = self.read_entry()
            require(digest(original) == R2_SHA, "migration_r2_backup_unavailable")
            publish(BACKUP, original, 0o600)
        require(digest(original) == R2_SHA, "migration_r2_backup_mismatch")
        _sync_directory(BACKUP.parent)
        return original

    def stop_ipc(self) -> None:
        self.runtime.control("stop", IPC_SOCKET_UNIT, IPC_SERVICE_UNIT)
        require(all(self.runtime.unit(unit, "ActiveState") == "inactive" for unit in (IPC_SOCKET_UNIT, IPC_SERVICE_UNIT)),
                "migration_ipc_quiesce_unverified")

    def sync_enablement(self) -> None:
        etc = self.units[RECOVERY_SERVICE].parent
        for parent in (etc / "multi-user.target.wants", etc / "timers.target.wants", etc):
            if parent.is_dir():
                require(parent.resolve() == parent, "migration_unit_directory_untrusted")
                _sync_directory(parent)

    def install(self, record: dict) -> None:
        # Hold the host lock through publication. Release it before IPC resolves its new slot.
        with self.store.lock():
            require(self.baseline() == record["baseline_sha256"], "migration_baseline_changed")
            self.preserve_r2()
            directory(bootstrap.RELEASES_ROOT, 0o755)
            directory(self.slot.parent, 0o755)
            publish(self.slot, self.package.bridge[ARCHIVE], 0o644)
            for path, raw in self.data.items():
                publish(path, raw, 0o600)
            for name, path in self.units.items():
                publish(path, self.package.base[name], 0o644)
            require(self.runtime.boot() == record["boot_sha256"], "migration_boot_changed")
            self.stop_ipc()
            publish(ENTRY, self.package.base[ARCHIVE], 0o644)
        self.runtime.control("--no-reload", "enable", *BOOTSTRAP_UNITS)
        self.sync_enablement()
        self.runtime.control("daemon-reload")
        self.runtime.restart_ipc()
        self.runtime.control("start", RECOVERY_TIMER_INDEPENDENT)
        identity = self.verify_selected()
        with self.store.lock():
            require(self.baseline() == record["baseline_sha256"], "migration_business_changed")
            self.runtime.require_same_process(self.slot, identity)
            self.record(record, "COMMITTED")

    def verify_selected(self) -> tuple[int, bytes]:
        require(self.read_entry() == self.package.base[ARCHIVE], "migration_launcher_readback_failed")
        require(bootstrap._verified_pyz(bootstrap.RELEASES_ROOT, self.package.slot) == self.slot,
                "migration_slot_readback_failed")
        for name, path in self.units.items():
            require(read_exact(path, 0o644) == self.package.base[name]
                    and self.runtime.unit(name, "UnitFileState") == "enabled", "migration_recovery_unit_unverified")
        require(self.runtime.unit(RECOVERY_TIMER_INDEPENDENT, "ActiveState") == "active",
                "migration_recovery_timer_inactive")
        expected = self.runtime.verify_slot(self.slot)
        require(self.runtime.verify_slot(ENTRY) == expected, "migration_launcher_dispatch_mismatch")
        return self.runtime.verify_ipc(self.slot)

    def restore(self, record: dict) -> None:
        require(record["phase"] in {"PENDING", "ROLLING_BACK"}, "migration_rollback_not_authorized")
        with self.store.lock():
            self.record(record, "ROLLING_BACK")
            require(self.baseline() == record["baseline_sha256"], "migration_baseline_changed")
            original = self.preserve_r2()
            require(self.read_entry() in (original, self.package.base[ARCHIVE]), "migration_fixed_entry_drift")
            for path, content in self.data.items():
                require(read_exact(path, 0o600, absent=True) in (None, content), "migration_owned_file_drift")
            require(not any(os.path.lexists(self.state / name) for name in TRIAL_FILES),
                    "migration_trial_enrollment_exists")
            for name, path in self.units.items():
                require(read_exact(path, 0o644, absent=True) in (None, self.package.base[name]),
                        "migration_owned_file_drift")
            for unit in reversed(BOOTSTRAP_UNITS):
                if self.runtime.unit(unit, "ActiveState") == "active":
                    self.runtime.control("stop", unit)
            self.stop_ipc()
            publish(ENTRY, original, 0o644)
            for name, path in self.units.items():
                if self.runtime.unit(name, "UnitFileState") == "enabled":
                    self.runtime.control("--no-reload", "disable", name)
                clear(path, self.package.base[name], 0o644)
            self.sync_enablement()
            for path, content in self.data.items():
                clear(path, content, 0o600)
            clear(self.slot, self.package.bridge[ARCHIVE], 0o644)
        self.runtime.control("daemon-reload")
        self.runtime.restart_ipc()
        self.runtime.verify_r2()
        identity = self.runtime.verify_ipc(ENTRY)
        require(
            digest(self.read_entry()) == R2_SHA
            and all(self.runtime.unit(unit, "LoadState") == "not-found" for unit in self.units),
            "migration_r2_restore_unverified",
        )
        with self.store.lock():
            require(self.baseline() == record["baseline_sha256"], "migration_business_changed")
            self.runtime.require_same_process(ENTRY, identity)
            self.record(record, "ROLLED_BACK")

    def run(self, *, rollback: bool, authorization: bytes | None) -> dict:
        # This lock also serializes the independent recovery timer. IPC uses the separate host lock.
        with bootstrap._controller(self.state), bootstrap.registered_maintenance_idle(Path("/")):
            with self.store.lock():
                record = self.read_journal()
                if record is None:
                    require(not rollback and authorization is not None, "migration_authorization_required")
                    record = self.record(self.authorize(authorization, self.check_original()), "PENDING")
                    fresh = True
                else:
                    fresh = False
                _sync_directory(self.state)
            if rollback:
                if record["phase"] == "ROLLED_BACK":
                    require(digest(self.read_entry()) == R2_SHA and self.read_entry() == read_exact(BACKUP, 0o600),
                            "migration_r2_restore_unverified")
                    self.runtime.verify_r2()
                    self.runtime.verify_ipc(ENTRY)
                else:
                    self.restore(record)
                return {"phase": "ROLLED_BACK", "r2_pyz_sha256": R2_SHA}
            if not fresh:
                require(record["phase"] == "COMMITTED", "migration_claimed_use_rollback")
                require(digest(read_exact(BACKUP, 0o600)) == R2_SHA, "migration_r2_backup_mismatch")
                self.verify_selected()
                return {"phase": "COMMITTED", "bridge_pyz_sha256": self.package.slot.pyz_sha256}
            try:
                self.install(record)
            except (MigrationError, OSError, UpdaterError, ValueError, bootstrap.BootstrapError, UpdaterV2Error):
                # A visible committed rename may only be confirmed by a new sync and readback.
                current = self.read_journal()
                if current is not None and current["phase"] == "PENDING":
                    self.restore(current)
                raise
            return {"phase": "COMMITTED", "bridge_pyz_sha256": self.package.slot.pyz_sha256}


def main() -> int:
    if sys.argv[1:] == ["--probe-updater-ipc"]:
        bootstrap._read_ipc_status()
        return 0
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan", "apply", "rollback"))
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--manifest-sha256", required=True)
    parser.add_argument("--authorization", type=Path)
    args = parser.parse_args()
    try:
        require(os.geteuid() == 0 and os.getegid() == 0, "migration_root_required")
        runtime = Runtime()
        runtime.device()
        for name in ("DOCKER_CONTEXT", "DOCKER_TLS", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH"):
            os.environ.pop(name, None)
        os.environ["DOCKER_HOST"] = "unix:///var/run/docker.sock"
        raw = read_local_release_input(args.package.absolute(), limit=SIZE_LIMIT, private=False)
        executable = read_local_release_input(Path(sys.argv[0]).absolute(), limit=SIZE_LIMIT, private=False)
        package = Package(raw, args.manifest_sha256, executable)
        migration = Migration(package, runtime)
        if args.action == "plan":
            result = migration.plan()
        else:
            auth = (read_local_release_input(args.authorization.absolute(), limit=8192, private=True)
                    if args.authorization is not None and args.action == "apply" else None)
            result = migration.run(rollback=args.action == "rollback", authorization=auth)
    except (MigrationError, OSError, UpdaterError, ValueError, bootstrap.BootstrapError, UpdaterV2Error, zipfile.BadZipFile) as error:
        print(json.dumps({"phase": "FAILED", "reason": safe_error_code(error)}, sort_keys=True))
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0
