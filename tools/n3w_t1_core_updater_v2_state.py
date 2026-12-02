from __future__ import annotations

import fcntl
import json
import os
import stat
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from n3w_t1_core_updater_common import TX_SCHEMA as LEGACY_TX_SCHEMA
from n3w_t1_core_updater_v2_common import (
    TERMINAL_TX_V2,
    TX_SCHEMA_V2,
    UpdaterV2Error,
    canonical,
    sha256_bytes,
)

STATE_ROOT_V2 = Path("/var/lib/n3w-t1-core-updater")
HA_USB_TX_SCHEMA_GUARD = "gh.n3w-t1-core-updater-homeassistant-usb-transaction/1"
HA_USB_ACTIVE_FILE_GUARD = "homeassistant-usb-upgrade.json"
BROKER_TX_SCHEMA_GUARD = "gh.n3w-t1-core-updater-broker-transaction/1"
BROKER_ACTIVE_FILE_GUARD = "broker-upgrade.json"

_MANAGER_PHASES = {
    "v2": {
        "APPLYING": frozenset({
            "AUTHORIZED", "TARGET_IMAGE_READY", "QUIESCING", "QUIESCED", "TARGET_BINDING_PUBLISHED",
            "ACTIVATING", "TARGET_RUNTIME_STARTED", "VERIFYING",
        }),
        "ROLLING_BACK": frozenset({"ROLLBACK_AUTHORIZED", "PREDECESSOR_HEALTH_PENDING"}),
        "FAILED_EMERGENCY": frozenset({"FAILED_EMERGENCY", "ROLLBACK_FAILED"}),
        "COMMITTED": frozenset({"COMMITTED"}),
        "ROLLED_BACK": frozenset({"ROLLED_BACK", "ROLLBACK_COMPLETE"}),
    },
    "legacy": {
        "APPLYING": frozenset({
            "AUTHORIZED", "TARGET_IMAGE_LOADED", "STOPPING_APPLICATION_SERVICES",
            "APPLICATION_SERVICES_STOPPED", "MANAGER_BINDING_PUBLISHED", "TARGET_RUNTIME_STARTED",
        }),
        "ROLLING_BACK": frozenset({"ROLLBACK_AUTHORIZED", "RECOVERY_ROLLBACK_AUTHORIZED"}),
        "FAILED_EMERGENCY": frozenset({"ROLLBACK_FAILED"}),
        "COMMITTED": frozenset({"COMMITTED"}),
        "ROLLED_BACK": frozenset({
            "ROLLBACK_COMPLETE", "ROLLBACK_COMPLETE_PRESTOP", "RECOVERY_COMPLETE_PRESTOP",
            "RECOVERY_COMPLETE_FAILED_EMERGENCY", "RECOVERY_ROLLBACK_COMPLETE",
        }),
    },
}
_ACTIVE_REASONS = {
    "v2": "upgrade_transaction_active",
    "legacy": "legacy_transaction_reconciliation_required",
    "ha": "ha_usb_transaction_active",
    "broker": "broker_transaction_active",
}


def _unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    document = {}
    for key, value in pairs:
        if key in document:
            raise ValueError("duplicate transaction field")
        document[key] = value
    return document


class V2StateStore:
    def __init__(self, root: Path = STATE_ROOT_V2) -> None:
        self.root = root
        self.path = root / "upgrade.json"
        self.legacy_path = root / "manager-upgrade.json"
        self.ha_usb_path = root / HA_USB_ACTIVE_FILE_GUARD
        self.broker_path = root / BROKER_ACTIVE_FILE_GUARD
        self.history = root / "history"

    def _validate_private_dir(self, path: Path) -> None:
        if path.is_symlink() or not path.is_dir():
            raise UpdaterV2Error("transaction_directory_invalid")
        metadata = path.stat()
        if stat.S_IMODE(metadata.st_mode) & 0o077:
            raise UpdaterV2Error("transaction_directory_not_private")
        if metadata.st_uid != os.getuid():
            raise UpdaterV2Error("transaction_directory_owner_invalid")

    def _existing_root(self) -> bool:
        if self.root.is_symlink():
            raise UpdaterV2Error("transaction_root_symlink")
        if not self.root.exists():
            return False
        self._validate_private_dir(self.root)
        return True

    def _ensure_root(self) -> None:
        if not self._existing_root():
            self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._validate_private_dir(self.root)

    @contextmanager
    def lock(self) -> Iterator[None]:
        self._ensure_root()
        descriptor = os.open(
            self.root,
            os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
        )
        try:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise UpdaterV2Error("upgrade_transaction_busy") from error
            if not os.path.samestat(os.fstat(descriptor), self.root.lstat()):
                raise UpdaterV2Error("transaction_root_changed")
            self._ledger_snapshot()
            yield
        finally:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_UN)
            except OSError:
                pass
            os.close(descriptor)

    def _read_path(self, path: Path, schema: str) -> dict[str, Any] | None:
        if not self._existing_root():
            return None
        if path.is_symlink():
            raise UpdaterV2Error("transaction_invalid")
        if not path.exists():
            return None
        if not path.is_file():
            raise UpdaterV2Error("transaction_invalid")
        metadata = path.stat()
        if stat.S_IMODE(metadata.st_mode) != 0o600:
            raise UpdaterV2Error("transaction_metadata_invalid")
        if metadata.st_uid != os.getuid():
            raise UpdaterV2Error("transaction_owner_invalid")
        try:
            document = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_fields)
        except (OSError, ValueError) as error:
            raise UpdaterV2Error("transaction_invalid") from error
        if not isinstance(document, dict) or document.get("schema") != schema:
            raise UpdaterV2Error("transaction_schema_invalid")
        return document

    def read(self) -> dict[str, Any] | None:
        return self._read_path(self.path, TX_SCHEMA_V2)

    def read_legacy(self) -> dict[str, Any] | None:
        return self._read_path(self.legacy_path, LEGACY_TX_SCHEMA)

    def read_ha_usb_guard(self) -> dict[str, Any] | None:
        document = self._read_path(self.ha_usb_path, HA_USB_TX_SCHEMA_GUARD)
        if document is None:
            return None
        from n3w_t1_core_updater_ha_usb_state import validate_transaction_document

        return validate_transaction_document(document)

    def read_broker_guard(self) -> dict[str, Any] | None:
        document = self._read_path(self.broker_path, BROKER_TX_SCHEMA_GUARD)
        if document is None:
            return None
        from n3w_t1_core_updater_broker_state import validate_broker_transaction

        return validate_broker_transaction(document)

    def _ledger_snapshot(self) -> tuple[dict[str, dict[str, Any] | None], str | None]:
        records = {
            "v2": self.read(),
            "legacy": self.read_legacy(),
            "ha": self.read_ha_usb_guard(),
            "broker": self.read_broker_guard(),
        }
        active = []
        for owner, record in records.items():
            if record is None:
                continue
            if owner == "v2" and "manager_data" in record:
                from n3w_t1_core_updater_manager_data import validate_manager_data

                validate_manager_data(record)
            status = record.get("status")
            if owner in _MANAGER_PHASES:
                phase = record.get("phase")
                if (
                    not isinstance(status, str) or not isinstance(phase, str)
                    or phase not in _MANAGER_PHASES[owner].get(status, ())
                ):
                    raise UpdaterV2Error("transaction_status_phase_invalid")
            terminal_statuses = TERMINAL_TX_V2
            if owner == "broker":
                from n3w_t1_core_updater_broker_state import BROKER_TERMINAL_STATUSES

                terminal_statuses = BROKER_TERMINAL_STATUSES
            if status in terminal_statuses:
                if record.get("recovery_required", False) is not False:
                    raise UpdaterV2Error("terminal_transaction_recovery_required")
            else:
                active.append(owner)
        if len(active) > 1:
            raise UpdaterV2Error("multiple_active_transactions")
        return records, active[0] if active else None

    def require_idle(
        self, *, allow_active: str | None = None, active_reason: str | None = None,
    ) -> dict[str, dict[str, Any] | None]:
        """Validate all four ledgers before claiming a new or replaceable transaction."""
        records, active = self._ledger_snapshot()
        if active is not None and active != allow_active:
            raise UpdaterV2Error(active_reason or _ACTIVE_REASONS[active])
        return records

    def read_transaction_snapshot(self) -> tuple[dict[str, dict[str, Any] | None], str | None]:
        """Read validated ledgers while an installer or recovery worker holds the writer lock."""
        return self._ledger_snapshot()

    def was_authorization_consumed(self, authorization_sha256: str) -> bool:
        paths = [self.path]
        if self.history.exists() or self.history.is_symlink():
            self._validate_private_dir(self.history)
            paths.extend(self.history.glob("*-v2-*.json"))
        for path in paths:
            recorded = self._read_path(path, TX_SCHEMA_V2)
            if (
                recorded is not None and recorded.get("authorization_consumed") is True
                and recorded.get("authorization_id_sha256") == authorization_sha256
            ):
                return True
        return False

    def _ensure_history(self) -> None:
        if self.history.is_symlink():
            raise UpdaterV2Error("transaction_history_symlink")
        if not self.history.exists():
            self.history.mkdir(mode=0o700)
        self._validate_private_dir(self.history)

    def _archive_path(self, source: Path, document: dict[str, Any], prefix: str) -> None:
        self._ensure_history()
        digest = sha256_bytes(canonical(document))[:16]
        destination = self.history / f"{int(time.time())}-{prefix}-{digest}.json"
        if destination.exists() or destination.is_symlink():
            raise UpdaterV2Error("transaction_history_collision")
        os.replace(source, destination)
        os.chmod(destination, 0o600)
        for path in (self.history, self.root):
            descriptor = os.open(
                path,
                os.O_RDONLY | getattr(os, "O_DIRECTORY", 0),
            )
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)

    def prepare_new(self) -> None:
        self._ensure_root()

        records = self.require_idle()
        current, legacy = records["v2"], records["legacy"]
        if current is not None:
            self._archive_path(self.path, current, "v2")
        if legacy is not None:
            self._archive_path(self.legacy_path, legacy, "legacy-v1")

    def write(self, document: dict[str, Any]) -> None:
        if document.get("schema") != TX_SCHEMA_V2:
            raise UpdaterV2Error("transaction_schema_invalid")
        self._ensure_root()
        payload = json.dumps(document, sort_keys=True, indent=2) + "\n"
        fd, raw = tempfile.mkstemp(prefix=f".{self.path.name}.", dir=self.root)
        temporary = Path(raw)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
            descriptor = os.open(
                self.root,
                os.O_RDONLY | getattr(os, "O_DIRECTORY", 0),
            )
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
        finally:
            temporary.unlink(missing_ok=True)
