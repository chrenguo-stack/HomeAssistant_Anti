from __future__ import annotations

import fcntl
import json
import os
import re
import stat
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from n3w_t1_core_updater_broker import BrokerOtaEngine
from n3w_t1_core_updater_broker_state import B3, BrokerStateStore
from n3w_t1_core_updater_common import UpdaterError
from n3w_t1_core_updater_ha_ipc import read_local_release_input, reject_duplicate_fields
from n3w_t1_core_updater_release_contract import (
    LocalComponentInstall, ReleasePin, frontend_install_authority, verified_local_component_offer,
)
from n3w_t1_core_updater_v2 import MultiComponentCoreUpdater
from n3w_t1_core_updater_v2_common import (
    APPLY_CONFIRMATION_V2, AUTHORIZATION_ID, IMAGE_PREFIXES, SHA256, ComponentTarget,
    UpgradeBaseline, UpdaterV2Error, canonical, sha256_bytes,
)
from n3w_t1_core_updater_v2_state import V2StateStore

REQUEST_SCHEMA = "gh.n3w-t1-ota-product-intent-request/1"
RESPONSE_SCHEMA = "gh.n3w-t1-ota-product-intent/1"
OFFER_SCHEMA = "gh.n3w-t1-ota-frontend-offer/1"
GRANT_SCHEMA = "gh.n3w-t1-ota-frontend-install/1"
JOURNAL_SCHEMA = "gh.n3w-t1-ota-product-intent-journal/1"
JOURNAL_FILE = "product-user-intent.json"
COMPONENTS = ("manager", "broker")
ACTIONS = ("CHECK", "PREPARE", "INSTALL")
STATES = ("QUEUED", "RUNNING", "CHECKED", "PREPARED", "COMMITTED", "ROLLED_BACK", "NEEDS_RECOVERY",
          "REJECTED", "OUTCOME_UNKNOWN")
MAX_OFFERS = 128
_INPUT_ERRORS = (UpdaterV2Error, UpdaterError, OSError, ValueError, TypeError, RecursionError, subprocess.SubprocessError)


def _read(path: Path, limit: int) -> tuple[dict[str, Any], str]:
    raw = read_local_release_input(path, limit=limit, private=True)
    document = json.loads(raw, object_pairs_hook=reject_duplicate_fields)
    if not isinstance(document, dict):
        raise UpdaterV2Error("product_intent_document_invalid")
    return document, sha256_bytes(raw)


def _sha(value: object) -> bool:
    return isinstance(value, str) and SHA256.fullmatch(value) is not None


def _current_expiry(value: object) -> bool:
    return type(value) is int and value > time.time()


@dataclass(frozen=True)
class Offer:
    offer_id: str
    digest: str
    directory: Path
    target: ComponentTarget
    baseline: UpgradeBaseline
    pin: ReleasePin

    @property
    def key(self) -> str:
        return f"{self.target.component}:{self.offer_id}"


class ProductIntents:
    def __init__(self, store: V2StateStore) -> None:
        self.store = store
        self.path = store.root / JOURNAL_FILE

    def _offer(self, component: str) -> Offer:
        directory = self.store.root / "signed-releases" / component
        document, digest = _read(directory / "frontend.json", 16384)
        if (
            set(document) != {"schema", "offer_id", "expires_at_unix", "release_id", "target", "baseline"}
            or document["schema"] != OFFER_SCHEMA or not _sha(document["offer_id"])
            or not _sha(document["release_id"]) or not _current_expiry(document["expires_at_unix"])
        ):
            raise UpdaterV2Error("product_intent_offer_unavailable")
        target = ComponentTarget.from_document(document["target"])
        baseline = UpgradeBaseline.from_document(document["baseline"])
        if target.component != component:
            raise UpdaterV2Error("product_intent_offer_unavailable")
        release = verified_local_component_offer(self.store.root, target, sha256_bytes(canonical(baseline.public())))
        if release.pin.release_id != document["release_id"]:
            raise UpdaterV2Error("product_intent_offer_unavailable")
        return Offer(document["offer_id"], digest, directory, target, baseline, release.pin)

    def _journal(self) -> dict[str, Any]:
        if not self.path.exists() and not self.path.is_symlink():
            return {"schema": JOURNAL_SCHEMA, "active": None, "offers": {}}
        self.store._validate_private_dir(self.store.root)
        journal, _ = _read(self.path, 131072)
        active = journal.get("active")
        offers = journal.get("offers")
        if (
            set(journal) != {"schema", "active", "offers"} or journal["schema"] != JOURNAL_SCHEMA
            or not isinstance(offers, dict) or len(offers) > MAX_OFFERS
            or active is not None and (not isinstance(active, str) or active not in offers)
        ):
            raise UpdaterV2Error("product_intent_journal_invalid")
        for key, entry in offers.items():
            if (
                re.fullmatch(r"(manager|broker):[0-9a-f]{64}", key) is None
                or not isinstance(entry, dict) or set(entry) != {"digest", "action", "state", "transaction"}
                or not _sha(entry["digest"]) or entry["action"] not in ACTIONS or entry["state"] not in STATES
                or entry["transaction"] is not None and not _sha(entry["transaction"])
                or (entry["state"] in ("QUEUED", "RUNNING")) != (key == active)
            ):
                raise UpdaterV2Error("product_intent_journal_invalid")
        return journal

    def pending(self) -> bool:
        return self._journal()["active"] is not None

    def _write(self, journal: dict[str, Any]) -> None:
        descriptor, name = tempfile.mkstemp(prefix=".product-intent-", dir=self.store.root)
        temp = Path(name)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(canonical(journal))
                stream.flush()
                os.fsync(stream.fileno())
            temp.replace(self.path)
            parent = os.open(self.store.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fsync(parent)
            finally:
                os.close(parent)
        finally:
            temp.unlink(missing_ok=True)

    def _install_authorization(self, offer: Offer, transaction: str | None) -> str:
        grant, _ = _read(offer.directory / "frontend-install.json", 4096)
        if (
            set(grant) != {"schema", "offer_sha256", "authorization_id", "expires_at_unix"}
            or grant["schema"] != GRANT_SCHEMA or grant["offer_sha256"] != offer.digest
            or not isinstance(grant["authorization_id"], str)
            or AUTHORIZATION_ID.fullmatch(grant["authorization_id"]) is None
            or not _current_expiry(grant["expires_at_unix"])
        ):
            raise UpdaterV2Error("product_intent_install_not_authorized")
        if offer.target.component == "broker":
            prepared = self.store.read_broker_guard()
            if (
                transaction is None or prepared is None or prepared["phase"] != B3
                or prepared["transaction_id_sha256"] != transaction
                or prepared.get("signed_release", {}).get("release_id") != offer.pin.release_id
            ):
                raise UpdaterV2Error("product_intent_broker_preparation_changed")
        frontend_install_authority(offer.directory, offer.pin, grant["authorization_id"], transaction)
        return grant["authorization_id"]

    def _next(self, offer: Offer, journal: dict[str, Any], owner: str | None) -> str | None:
        entry = journal["offers"].get(offer.key)
        if journal["active"] is not None or (entry is not None and entry["digest"] != offer.digest):
            return None
        state = entry["state"] if entry is not None else None
        if state == "PREPARED":
            allowed_owner = "broker" if offer.target.component == "broker" else None
            if owner != allowed_owner:
                return None
            try:
                self._install_authorization(offer, entry["transaction"])
            except _INPUT_ERRORS:
                return None
            return "INSTALL"
        if owner is not None:
            return None
        if state == "CHECKED":
            return "PREPARE"
        if state is None and len(journal["offers"]) < MAX_OFFERS:
            return "CHECK"
        return None

    def panel(self) -> dict[str, Any]:
        from n3w_t1_core_updater_ha_eject import read_eject_state

        offers = {}
        try:
            before = self._journal()
            _, owner = self.store.read_transaction_snapshot()
            for component in COMPONENTS:
                try:
                    offer = self._offer(component)
                    entry = before["offers"].get(offer.key)
                    if entry is not None and entry["digest"] != offer.digest:
                        continue
                    action = self._next(offer, before, owner)
                    offers[component] = {
                        "offer_id": offer.offer_id, "release_id": offer.pin.release_id,
                        "target_tag": offer.target.target_image_ref.removeprefix(IMAGE_PREFIXES[component]),
                        "next_action": action, "last_result": entry["state"] if entry else None,
                    }
                except _INPUT_ERRORS:
                    continue
            if before != self._journal() or owner != self.store.read_transaction_snapshot()[1]:
                offers = {}
        except _INPUT_ERRORS:
            offers = {}
        return {"schema": RESPONSE_SCHEMA, "offers": offers, "usb_eject_state": read_eject_state(self.store)}

    def handle(self, document: dict[str, Any]) -> dict[str, Any]:
        if document == {"schema": REQUEST_SCHEMA, "operation": "offers"}:
            return self.panel()
        if (
            set(document) != {"schema", "operation", "component", "offer_id", "action"}
            or document["schema"] != REQUEST_SCHEMA or document["operation"] != "submit" or document["component"] not in COMPONENTS
            or document["action"] not in ACTIONS or not _sha(document["offer_id"])
        ):
            raise UpdaterV2Error("product_intent_fields_invalid")
        with self.store.lock():
            offer = self._offer(document["component"])
            journal = self._journal()
            _, owner = self.store.read_transaction_snapshot()
            if offer.offer_id != document["offer_id"] or self._next(offer, journal, owner) != document["action"]:
                raise UpdaterV2Error("product_intent_not_admitted")
            previous = journal["offers"].get(offer.key)
            journal["offers"][offer.key] = {
                "digest": offer.digest, "action": document["action"], "state": "QUEUED",
                "transaction": previous["transaction"] if previous else None,
            }
            journal["active"] = offer.key
            self._write(journal)
        return {"schema": RESPONSE_SCHEMA, "accepted": True}

    def _execute(self, offer: Offer, entry: dict[str, Any], host: Any) -> tuple[str, str | None]:
        target, baseline = offer.target, offer.baseline
        archive = offer.directory / "archive.tar"
        action = entry["action"]
        transaction = entry["transaction"]
        if target.component == "broker":
            engine = BrokerOtaEngine(host=host, store=BrokerStateStore(self.store.root))
            if action == "CHECK":
                result = engine.check_candidate(target, baseline, archive)
                return ("CHECKED" if result == offer.pin.release_id else "REJECTED"), None
            if action == "PREPARE":
                result = engine.prepare(target, baseline, archive, expected_release_id=offer.pin.release_id)
                transaction = result.get("transaction_id_sha256")
                if result["phase"] == B3 and _sha(transaction):
                    return "PREPARED", transaction
                return "REJECTED", None
            result = engine.install(
                authorization_id=self._install_authorization(offer, transaction), confirmation=APPLY_CONFIRMATION_V2,
                expected_transaction_id=transaction,
            )
        else:
            manager = MultiComponentCoreUpdater(host, self.store)
            if action != "INSTALL":
                plan = manager.plan(target, baseline, archive)
                admission = LocalComponentInstall.read(
                    self.store.root, target, sha256_bytes(canonical(baseline.public())), host.inspect_v2(),
                )
                release = admission.verify_prepare(target, archive, lambda size: (
                    plan["target_image_prestate"] == "PRESENT_AND_EXACT" or host.image_storage_available_bytes() >= size
                ))
                if release.pin != offer.pin:
                    return "REJECTED", None
                return ("CHECKED" if action == "CHECK" else "PREPARED"), None
            result = manager.apply(
                target, baseline, archive, authorization_id=self._install_authorization(offer, transaction),
                confirmation=APPLY_CONFIRMATION_V2, expected_release_id=offer.pin.release_id,
            )
        outcome = result.get("transaction_status", result["status"])
        return (outcome if outcome in ("COMMITTED", "ROLLED_BACK") else "NEEDS_RECOVERY"), transaction

    def dispatch(self, host: Any) -> str:
        if not self.path.exists() and not self.path.is_symlink():
            return "NO_PENDING_RECOVERY"
        self.store._validate_private_dir(self.store.root)
        worker = os.open(self.store.root / ".product-intent-worker", os.O_CREAT | os.O_RDONLY | os.O_NOFOLLOW, 0o600)
        try:
            metadata = os.fstat(worker)
            if not stat.S_ISREG(metadata.st_mode) or stat.S_IMODE(metadata.st_mode) != 0o600 or metadata.st_uid != os.getuid():
                raise UpdaterV2Error("product_intent_worker_invalid")
            try:
                fcntl.flock(worker, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return "NO_PENDING_RECOVERY"
            with self.store.lock():
                journal = self._journal()
                key = journal["active"]
                if key is None:
                    return "NO_PENDING_RECOVERY"
                entry = journal["offers"][key]
                if entry["state"] == "RUNNING":
                    entry["state"] = "OUTCOME_UNKNOWN"
                    journal["active"] = None
                    self._write(journal)
                    return "PRODUCT_INTENT_OUTCOME_UNKNOWN"
                entry["state"] = "RUNNING"
                self._write(journal)
            try:
                offer = self._offer(key.split(":", 1)[0])
                if offer.key != key or offer.digest != entry["digest"]:
                    raise UpdaterV2Error("product_intent_offer_changed")
                state, transaction = self._execute(offer, entry, host)
            except _INPUT_ERRORS:
                # An install exception can follow durable acceptance. The ledger, not the UI journal,
                # owns recovery and will be serviced first on the next timer tick.
                state = "OUTCOME_UNKNOWN" if entry["action"] == "INSTALL" else "REJECTED"
                transaction = entry["transaction"]
            with self.store.lock():
                entry.update(state=state, transaction=transaction)
                journal["active"] = None
                self._write(journal)
            return f"PRODUCT_INTENT_{state}"
        finally:
            os.close(worker)
