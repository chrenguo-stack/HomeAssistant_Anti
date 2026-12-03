from __future__ import annotations

from contextlib import contextmanager

import pytest

import spare_recovery_replacement as replacement


class Store:
    def __init__(self, root):
        self.root = root
        self.locked = False

    @contextmanager
    def lock(self):
        assert not self.locked
        self.locked = True
        try:
            yield
        finally:
            self.locked = False

    def require_idle(self):
        assert self.locked


@pytest.fixture
def lab(tmp_path, monkeypatch):
    names = tuple(replacement.ORIGINAL_DIGESTS)
    originals = {name: f"original:{name}".encode() for name in names}
    expected = {name: replacement.digest(data) for name, data in originals.items()}
    monkeypatch.setattr(replacement, "ORIGINAL_DIGESTS", expected)
    root = tmp_path / "host"
    root.mkdir()
    store = Store(root / "state")
    store.root.mkdir(mode=0o700)
    destinations = {name: name for name in names}
    payload = {name: f"candidate:{name}".encode() for name in names}
    for name, old in originals.items():
        path = root / name
        path.write_bytes(old)
        path.chmod(0o644)
    states = {unit: "active" for unit in replacement.ACTIVE_UNITS}
    calls = []

    def simulate_systemctl(action, *units):
        assert store.locked
        calls.append(action)
        if action in ("stop", "start"):
            for unit in units:
                states[unit] = "inactive" if action == "stop" else "active"

    def verify_scope(_authorization_file, action):
        assert store.locked
        assert action in ("apply", "restore")

    def inspect_host(selected_store):
        assert selected_store is store
        assert store.locked

    monkeypatch.setattr(replacement, "verify_authorization", verify_scope)
    monkeypatch.setattr(replacement, "verify_runtime", inspect_host)
    monkeypatch.setattr(replacement, "systemctl", simulate_systemctl)
    monkeypatch.setattr(replacement, "unit_state", lambda unit: states.get(unit, "inactive"))
    return root, store, destinations, originals, payload, calls


def execute(lab, action):
    root, store, destinations, _, payload, _ = lab
    return replacement.replace_or_restore(action, root, store, destinations, payload, root / "approved.json")


def test_apply_and_explicit_restore_preserve_exact_originals(lab):
    root, store, _, originals, payload, calls = lab
    assert execute(lab, "apply")["status"] == "APPLIED"
    assert {name: (root / name).read_bytes() for name in payload} == payload
    assert replacement.load_backup(store.root / replacement.BACKUP_NAME) == originals
    assert calls == ["stop", "stop", "daemon-reload", "start"]
    assert execute(lab, "restore")["status"] == "RESTORED"
    assert {name: (root / name).read_bytes() for name in originals} == originals
    with pytest.raises(replacement.Stop, match="replacement_already_claimed"):
        execute(lab, "apply")


def test_drift_stops_before_service_or_file_changes(lab):
    root, store, _, originals, payload, calls = lab
    name = next(iter(originals))
    (root / name).write_bytes(b"unexpected existing updater data")
    with pytest.raises(replacement.Stop, match="installed_predecessor_drift"):
        execute(lab, "apply")
    assert not calls
    assert not (store.root / replacement.BACKUP_NAME).exists()
    assert (root / name).read_bytes() != payload[name]


def test_mid_publish_failure_restores_all_originals(lab, monkeypatch):
    root, _, _, originals, payload, calls = lab
    fail_at = next(iter(payload))
    publish_file = replacement.write_atomic
    failed = False

    def fail_once(path, content, mode):
        nonlocal failed
        publish_file(path, content, mode)
        if not failed and path == root / fail_at and content == payload[fail_at]:
            failed = True
            raise OSError("simulated write-path failure")

    monkeypatch.setattr(replacement, "write_atomic", fail_once)
    with pytest.raises(replacement.Stop, match="replacement_stopped_predecessor_restored"):
        execute(lab, "apply")
    assert failed
    assert {name: (root / name).read_bytes() for name in originals} == originals
    assert calls[-2:] == ["daemon-reload", "start"]


def test_restore_refuses_unknown_content(lab):
    root, _, _, originals, _, calls = lab
    execute(lab, "apply")
    previous_calls = calls.copy()
    name = next(iter(originals))
    (root / name).write_bytes(b"unknown payload")
    with pytest.raises(replacement.Stop, match="installed_recovery_unknown_version"):
        execute(lab, "restore")
    assert calls == previous_calls
    assert (root / name).read_bytes() == b"unknown payload"


def test_recovery_after_interruption_accepts_a_mix_of_bound_versions(lab):
    root, store, _, originals, payload, _ = lab
    replacement.backup_originals(store.root / replacement.BACKUP_NAME, originals)
    for name in list(payload)[:2]:
        (root / name).write_bytes(payload[name])
    assert execute(lab, "restore")["status"] == "RESTORED"
    assert {name: (root / name).read_bytes() for name in originals} == originals
