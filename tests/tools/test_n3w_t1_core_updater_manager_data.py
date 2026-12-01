from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

import n3w_t1_core_updater_manager_data as data
import n3w_t1_core_updater_ha_recovery_startup as startup
import n3w_t1_core_updater_v2 as updater_module
from n3w_t1_core_updater_ha_usb_state import HaUsbStateStore
from n3w_t1_core_updater_v2_common import (
    APPLY_CONFIRMATION_V2,
    ROLLBACK_CONFIRMATION_V2,
    UpdaterV2Error,
    sha256_file,
)
from n3w_t1_core_updater_v2_state import V2StateStore
from test_n3w_t1_core_updater_a2 import FakeHost, FakePolicy, NEW, OLD, baseline, stub_release_admission, target


class Interrupted(BaseException):
    pass


def _create_uncheckpointed_database(database: Path) -> None:
    script = """
import os, sqlite3, sys
db = sqlite3.connect(sys.argv[1])
db.execute("PRAGMA journal_mode=WAL")
db.execute("PRAGMA wal_autocheckpoint=0")
db.execute("CREATE TABLE readings (value TEXT)")
db.execute("INSERT INTO readings VALUES ('predecessor')")
db.commit()
os._exit(0)
"""
    subprocess.run([sys.executable, "-c", script, str(database)], check=True)
    assert database.with_name(database.name + "-wal").is_file()
    assert database.with_name(database.name + "-shm").is_file()


def _tree_bytes(roots):
    return {
        (role, path.relative_to(root)): path.read_bytes()
        for role, root in roots.items() for path in root.rglob("*") if path.is_file()
    }


@pytest.fixture
def install(tmp_path, monkeypatch):
    store = V2StateStore(tmp_path / "state")
    roots = {role: tmp_path / role for role in ("manager", "n3w")}
    for root in roots.values():
        root.mkdir(mode=0o700)
    _create_uncheckpointed_database(roots["manager"] / "manager-state.sqlite3")
    _create_uncheckpointed_database(roots["n3w"] / "replay.sqlite3")
    key = tmp_path / "fixture.key"
    key.write_bytes(b"x" * 32)
    key.chmod(0o600)
    provider = data.ManagerDataRecovery(store.root, roots, key=key)
    monkeypatch.setattr(updater_module, "os", SimpleNamespace(geteuid=lambda: 0))
    monkeypatch.setattr(updater_module.MultiComponentCoreUpdater, "_recheck_install_admission", stub_release_admission)

    class Host(FakeHost):
        running = True
        fail_target = False
        target_starts = 0
        predecessor_starts = 0

        def manager_data_recovery(self, state_root):
            assert state_root == store.root
            return provider

        def assert_manager_data_quiesced(self):
            assert not self.running

        def observe_state_v2(self):
            if self.running:
                return super().observe_state_v2()
            return {
                "application_state": "stopped",
                "image_bindings": dict(self.bindings),
                "image_binding_modes": {name: "dynamic" for name in self.bindings},
                "health_state": "NOT_RUNNING",
            }

        def quiesce_component(self, component):
            assert self.running
            self.running = False
            super().quiesce_component(component)

        def activate_component(self, component):
            tx = store.read()
            assert startup.main(application_condition=True) == 0
            assert startup.main(application_condition=True) == 1
            self.running = True
            super().activate_component(component)
            if self.bindings["manager"] == NEW["manager"]:
                self.target_starts += 1
                assert tx["manager_data"]["backups"].keys() == roots.keys()
                if self.fail_target:
                    for root in roots.values():
                        (root / "target-writes").write_bytes(b"new data")
                    raise UpdaterV2Error("injected_manager_target_failure")
            else:
                self.predecessor_starts += 1

    host = Host()
    monkeypatch.setattr(startup, "HaUsbStateStore", lambda: HaUsbStateStore(store.root))
    monkeypatch.setattr(startup, "LocalHaPredecessorRuntime", lambda: host)
    updater = updater_module.MultiComponentCoreUpdater(host, store, FakePolicy())
    archive = tmp_path / "manager.tar"
    archive.write_bytes(b"synthetic manager image")

    def apply():
        return updater.apply(
            target("manager", sha256_file(archive)), baseline(), archive,
            authorization_id="N3W_T1_CORE_UPDATER_MANAGER_TEST_01", confirmation=APPLY_CONFIRMATION_V2,
        )

    return SimpleNamespace(
        host=host, store=store, updater=updater, roots=roots, provider=provider, apply=apply,
    )


def test_verified_two_root_backups_are_persisted_before_target_start(install):
    before = _tree_bytes(install.roots)
    assert install.apply()["status"] == "PASS"
    tx = install.store.read()
    assert tx["status"] == "COMMITTED"
    assert tx["manager_data"]["target_writes_possible"]
    assert install.host.target_starts == 1
    assert _tree_bytes(install.roots) == before
    capacity = tx["manager_data"]["capacity"]
    assert {row["operation"] for row in capacity} == {
        "backup", "restore_staging", "sqlite_verification", "restore_verification",
    }
    for role, receipt in tx["manager_data"]["backups"].items():
        row = next(item for item in capacity if item["operation"] == "backup" and item["role"] == role)
        assert row["actual_written_bytes"] == receipt["archive"]["archive_size_bytes"]
        assert row["available_bytes_after"] > 0


def test_missing_loaded_guard_rejects_before_claim(install, monkeypatch):
    def unavailable():
        raise UpdaterV2Error("manager_recovery_guard_not_loaded")

    monkeypatch.setattr(install.host, "require_manager_recovery_guard", unavailable)
    with pytest.raises(UpdaterV2Error, match="manager_recovery_guard_not_loaded"):
        install.apply()
    assert install.store.read() is None
    assert install.host.events == ["release-guard"]


@pytest.mark.parametrize("operation", ["backup", "sqlite_verification", "restore_staging", "restore_verification"])
def test_capacity_shortfall_after_quiesce_resumes_predecessor(install, monkeypatch, operation):
    capacity = data._capacity

    def capacity_check(path, step, role, needed, record):
        if step == operation:
            with monkeypatch.context() as limited:
                limited.setattr(data, "_available_bytes", lambda _: 0)
                return capacity(path, step, role, needed, record)
        return capacity(path, step, role, needed, record)

    monkeypatch.setattr(data, "_capacity", capacity_check)
    previous = _tree_bytes(install.roots)
    with pytest.raises(UpdaterV2Error, match=f"manager_{operation}_space_insufficient"):
        install.apply()
    tx = install.store.read()
    assert tx["status"] == "ROLLED_BACK"
    assert tx["authorization_consumed"]
    assert not tx["manager_data"]["target_writes_possible"]
    assert any(row["operation"] == operation and not row["capacity_pass"] for row in tx["manager_data"]["capacity"])
    assert install.host.predecessor_starts == 1 and install.host.target_starts == 0
    assert install.host.events.count("quiesce:manager") == 1
    assert _tree_bytes(install.roots) == previous


def test_process_interruption_during_backup_blocks_start_and_rolls_back_without_replay(install, monkeypatch):
    create = data._ProtectedManagerRoot.create

    def interrupted(provider, *args):
        if provider.role == "n3w":
            raise Interrupted
        return create(provider, *args)

    monkeypatch.setattr(data._ProtectedManagerRoot, "create", interrupted)
    before = _tree_bytes(install.roots)
    with pytest.raises(Interrupted):
        install.apply()
    tx = install.store.read()
    assert tx["phase"] == "QUIESCED"
    assert "backups" not in tx["manager_data"]
    assert not data.check_manager_start(install.store.root, tx, install.host)
    assert install.updater.rollback(confirmation=ROLLBACK_CONFIRMATION_V2)["status"] == "PASS"
    assert install.store.read()["status"] == "ROLLED_BACK"
    assert install.host.events.count("quiesce:manager") == 1
    assert install.host.predecessor_starts == 1 and install.host.target_starts == 0
    assert _tree_bytes(install.roots) == before


@pytest.mark.parametrize("interrupt", [False, True])
def test_failed_target_restores_both_roots_and_reconciles_exchange_interrupt(install, monkeypatch, interrupt):
    before = _tree_bytes(install.roots)
    install.host.fail_target = True
    if interrupt:
        exchange = data._exchange_directories

        def exchanged_then_killed(*args):
            exchange(*args)
            raise Interrupted

        with monkeypatch.context() as injected:
            injected.setattr(data, "_exchange_directories", exchanged_then_killed)
            with pytest.raises(Interrupted):
                install.apply()
        tx = install.store.read()
        assert tx["phase"] == "ROLLBACK_AUTHORIZED"
        assert tx["manager_data"]["restore"]["manager"]["step"] == "STAGED"
        assert not data.check_manager_start(install.store.root, tx, install.host)
        published_inode = install.roots["manager"].stat().st_ino
        assert install.updater.rollback(confirmation=ROLLBACK_CONFIRMATION_V2)["status"] == "PASS"
        assert install.roots["manager"].stat().st_ino == published_inode
    else:
        with pytest.raises(UpdaterV2Error, match="injected_manager_target_failure"):
            install.apply()
    tx = install.store.read()
    assert tx["status"] == "ROLLED_BACK"
    assert all(step["step"] == "PUBLISHED" for step in tx["manager_data"]["restore"].values())
    assert _tree_bytes(install.roots) == before
    assert install.host.bindings == OLD
    assert install.host.target_starts == install.host.predecessor_starts == 1
    for role, filename in (("manager", "manager-state.sqlite3"), ("n3w", "replay.sqlite3")):
        with closing(sqlite3.connect(install.roots[role] / filename)) as connection:
            assert connection.execute("SELECT value FROM readings").fetchall() == [("predecessor",)]


def test_changed_archive_prevents_starting_predecessor_on_target_data(install, monkeypatch):
    install.host.fail_target = True
    activate = install.host.activate_component

    def corrupt_archive(component):
        try:
            activate(component)
        except UpdaterV2Error:
            archive = next((install.store.root / "manager-backups").glob("*/manager/*.enc"))
            payload = archive.read_bytes()
            archive.write_bytes(payload[:-1] + bytes([payload[-1] ^ 1]))
            raise

    monkeypatch.setattr(install.host, "activate_component", corrupt_archive)
    with pytest.raises(UpdaterV2Error, match="automatic_rollback_failed"):
        install.apply()
    assert install.store.read()["status"] == "FAILED_EMERGENCY"
    assert install.host.predecessor_starts == 0
    assert not install.host.running
