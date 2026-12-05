"""Qualify an exact first migration in a fresh disconnected Docker container."""

import base64
import io
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import types
import zipfile
import zipimport
from pathlib import Path

EXECUTOR = Path("/migration/migration.pyz")
sys.path.insert(0, str(EXECUTOR))

import n3w_t1_core_updater_migration as m
import n3w_t1_core_updater_self_update as update
from n3w_t1_core_updater_common import TX_SCHEMA
from n3w_t1_core_updater_release_contract import TRUST_SCHEMA as BUSINESS_TRUST_SCHEMA
from n3w_t1_core_updater_v2_common import canonical


CASES = {
    "clean", "reject-preflight", "kill-claim", "kill-backup", "kill-slot", "kill-activation",
    "kill-staged-launcher", "kill-launcher", "kill-enable", "kill-ipc", "kill-rollback",
    "sync-failure", "missing-candidate", "interrupted-trial", "interrupted-arm", "slot-sync-retry",
}
UNIT_DIR = Path("/etc/systemd/system")
SYS_STATE = Path("/tmp/migration-systemd.json")
R2 = Path("/r2")
FROZEN = Path("/frozen/recovery.zip")


def put(path, raw, mode=0o644):
    path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    path.write_bytes(raw)
    path.chmod(mode)


def record(path, value):
    put(path, canonical(value), 0o600)


def read(path):
    return json.loads(path.read_bytes())


def expect_rejected(call, reason):
    try:
        call()
    except (m.MigrationError, m.UpdaterV2Error) as error:
        assert str(error) == reason, error
    else:
        raise AssertionError(f"Unexpected acceptance of {reason}")


def child_status(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_bytes().rpartition(b") ")[2].split()[0]
    except FileNotFoundError:
        return None


def wait_dead(pid):
    deadline = time.monotonic() + 3
    while child_status(pid) not in (None, b"Z"):
        assert time.monotonic() < deadline
        time.sleep(0.02)
    try:
        os.waitpid(pid, os.WNOHANG)
    except ChildProcessError:
        pass


class LabRuntime(m.Runtime):
    """Model systemd's commands. IPC process, credentials and listener are real."""

    boot_id = "b" * 64
    child = (
        "import os, sys; os.dup2(int(sys.argv[1]), 3, inheritable=True); "
        "os.environ.update(LISTEN_PID=str(os.getpid()), LISTEN_FDS='1'); "
        "os.execv(sys.executable, (sys.executable, '-I', sys.argv[2], '--serve-ipc'))"
    )

    def __init__(self):
        m.bootstrap.IPC_SOCKET.parent.mkdir(parents=True)
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.listener.bind(str(m.bootstrap.IPC_SOCKET))
        os.chown(m.bootstrap.IPC_SOCKET, 0, m.bootstrap.MANAGER_UID)
        m.bootstrap.IPC_SOCKET.chmod(0o660)
        self.listener.listen()
        record(SYS_STATE, {"pid": 0, "socket": True, "timer": False})

    def device(self):
        return "a" * 64

    def boot(self):
        return self.boot_id

    def images(self):
        return {name: {"image_id": f"lab-{name}", "image_ref": f"{name}:lab", "platform": "linux/amd64"}
                for name in ("manager", "homeassistant", "broker")}

    def unit(self, name, property_name):
        state = read(SYS_STATE)
        if property_name == "LoadState":
            return "loaded" if (UNIT_DIR / name).exists() else "not-found"
        if property_name == "UnitFileState":
            if name in (m.IPC_SOCKET_UNIT, m.RECOVERY_TIMER, m.RECOVERY_STARTUP_UNIT):
                return "enabled"
            wants = "timers.target.wants" if name.endswith(".timer") else "multi-user.target.wants"
            return "enabled" if (UNIT_DIR / wants / name).is_symlink() else "disabled"
        active = {
            m.IPC_SOCKET_UNIT: state["socket"], m.IPC_SERVICE_UNIT: bool(state["pid"]),
            m.RECOVERY_TIMER_INDEPENDENT: state["timer"], m.RECOVERY_TIMER: True, m.RECOVERY_SERVICE: False,
        }
        assert property_name == "ActiveState"
        return "active" if active[name] else "inactive"

    def stop_service(self, state):
        if state["pid"]:
            if child_status(state["pid"]) not in (None, b"Z"):
                os.kill(state["pid"], signal.SIGTERM)
            wait_dead(state["pid"])
            state["pid"] = 0

    def control(self, *args):
        state = read(SYS_STATE)
        if args[:1] == ("--no-reload",):
            operation, *units = args[1:]
            for name in units:
                wants = UNIT_DIR / ("timers.target.wants" if name.endswith(".timer") else "multi-user.target.wants")
                wants.mkdir(exist_ok=True)
                target = wants / name
                if operation == "enable":
                    assert (UNIT_DIR / name).is_file()
                    if not target.is_symlink():
                        target.symlink_to(UNIT_DIR / name)
                else:
                    assert operation == "disable"
                    target.unlink(missing_ok=True)
        elif args[0] == "restart":
            assert args[1:] == (m.IPC_SERVICE_UNIT,) and state["socket"]
            self.stop_service(state)
            fd = self.listener.fileno()
            proc = subprocess.Popen(
                (sys.executable, "-I", "-c", self.child, str(fd), str(m.ENTRY)), pass_fds=(fd,),
            )
            state["pid"] = proc.pid
        elif args[0] == "stop":
            if m.IPC_SERVICE_UNIT in args:
                self.stop_service(state)
            if m.IPC_SOCKET_UNIT in args:
                state["socket"] = False
            if m.RECOVERY_TIMER_INDEPENDENT in args:
                state["timer"] = False
        elif args[0] == "start":
            if m.IPC_SOCKET_UNIT in args:
                state["socket"] = True
            if m.RECOVERY_TIMER_INDEPENDENT in args:
                state["timer"] = True
        else:
            assert args == ("daemon-reload",)
        record(SYS_STATE, state)

    def _run(self, command, **kwargs):
        if command[0] != "/usr/bin/systemctl":
            return super()._run(command, **kwargs)
        args = command[1:]
        if args == ("show", "-p", "MainPID", "--value", m.IPC_SERVICE_UNIT):
            return str(read(SYS_STATE)["pid"]).encode()
        self.control(*args)
        return b""


def make_offer(root, migration):
    with zipfile.ZipFile(FROZEN) as candidate_zip:
        candidate_bytes = candidate_zip.read(m.ARCHIVE)
    assert m.digest(candidate_bytes) == m.CANDIDATE_SHA
    manifest = read(Path("/receipt/lab-manifest.json"))
    manifest["expires_at_unix"] = int(time.time()) + 600
    manifest["predecessor"] = {
        "updater_version": migration.package.slot.version, "updater_pyz_sha256": migration.package.slot.pyz_sha256,
    }
    for key in ("updater", "business"):
        secret = root / f"{key}.pem"
        subprocess.run(("openssl", "genpkey", "-algorithm", "ED25519", "-out", str(secret)), check=True)
        der = subprocess.check_output(("openssl", "pkey", "-in", str(secret), "-pubout", "-outform", "DER"))
        encoded = base64.b64encode(der).decode()
        if key == "updater":
            updater_policy = {"schema": update.TRUST_SCHEMA, "public_key_der_base64": encoded}
        else:
            business_policy = {
                "schema": BUSINESS_TRUST_SCHEMA, "base_url": "https://releases.example.invalid",
                "minimum_index_sequence": 1, "public_key_der_base64": encoded,
            }
    offer = root / "offer"
    put(offer / update.RECOVERY_PACKAGE, FROZEN.read_bytes())
    put(offer / update.RELEASE_MANIFEST, canonical(manifest))
    subprocess.run(
        ("openssl", "pkeyutl", "-sign", "-rawin", "-inkey", str(root / "updater.pem"),
         "-in", str(offer / update.RELEASE_MANIFEST), "-out", str(offer / update.RELEASE_SIGNATURE)), check=True,
    )
    authorization = {
        "schema": update.TRIAL_AUTHORIZATION_SCHEMA, "manifest_sha256": m.digest(canonical(manifest)),
        "predecessor_pyz_sha256": migration.package.slot.pyz_sha256, "expires_at_unix": manifest["expires_at_unix"],
    }
    record(migration.state / "updater-trust.json", updater_policy)
    (migration.state / "signed-releases").mkdir(mode=0o700)
    business = migration.state / "signed-releases/trust.json"
    record(business, {**business_policy, "public_key_der_base64": updater_policy["public_key_der_base64"]})
    record(migration.state / "updater-trial-authorization.json", authorization)
    return offer, business, business_policy, m.digest(canonical(authorization))


def fork_kill(work):
    pid = os.fork()
    if not pid:
        try:
            work()
        finally:
            os._exit(81)
    _, status = os.waitpid(pid, 0)
    assert os.WIFSIGNALED(status) and os.WTERMSIG(status) == signal.SIGKILL, status


def kill_self():
    os.kill(os.getpid(), signal.SIGKILL)


def trial(case, migration, runtime):
    exact = types.ModuleType("exact_frozen_bootstrap")
    sys.modules[exact.__name__] = exact
    exec(zipimport.zipimporter(str(m.ENTRY)).get_code("__main__"), exact.__dict__)
    exact.HostRuntime = lambda: runtime
    # Verify the production command path on the exact launcher while the bridge owns the slot.
    assert subprocess.run((sys.executable, "-I", str(m.ENTRY), exact.RESUME_COMMAND), check=True).returncode == 0
    with tempfile.TemporaryDirectory() as scratch:
        offer, business, business_policy, auth_hash = make_offer(Path(scratch), migration)
        command = (sys.executable, "-I", str(m.ENTRY), "arm-updater-trial", "--package", str(offer))
        same_key = subprocess.run(command, capture_output=True, check=False)
        assert same_key.returncode == 1 and b"business" in same_key.stdout, same_key.stdout
        for invalid in ({"base_url": "http://releases.example.invalid"}, {"minimum_index_sequence": 0}):
            record(business, {**business_policy, **invalid})
            result = subprocess.run(command, capture_output=True, check=False)
            assert result.returncode == 1 and b"REJECTED" in result.stdout
        record(business, business_policy)
        assert read(migration.state / exact.INSTALLED_RECORD)["highest_accepted_version"] == "0.1.0"
        if case == "slot-sync-retry":
            import n3w_t1_core_updater_ha_recovery_deploy as deploy

            sync = deploy._sync_directory
            attempts = []

            def fail_slot_sync(path):
                if path == exact.RELEASES_ROOT and (path / "0.2.0" / m.ARCHIVE).is_file():
                    attempts.append(path)
                    raise OSError("injected candidate directory sync failure")
                sync(path)

            deploy._sync_directory = fail_slot_sync
            try:
                for _ in range(2):
                    try:
                        update.arm_local_updater_trial(offer, state_root=migration.state, releases=exact.RELEASES_ROOT)
                    except OSError:
                        assert read(migration.state / exact.ACTIVATION_RECORD)["phase"] == "COMMITTED"
                        assert read(migration.state / exact.INSTALLED_RECORD)["highest_accepted_version"] == "0.1.0"
                    else:
                        raise AssertionError("Unsynced candidate slot admitted a trial")
            finally:
                deploy._sync_directory = sync
            assert len(attempts) == 2
        if case == "interrupted-arm":
            def interrupt_arm():
                original = m.bootstrap._write_record

                def arm_record(root, directory, name, value):
                    original(root, directory, name, value)
                    if value.get("phase") == "ARMING":
                        kill_self()

                m.bootstrap._write_record = arm_record
                update.arm_local_updater_trial(offer, state_root=migration.state, releases=exact.RELEASES_ROOT)

            fork_kill(interrupt_arm)
            assert read(migration.state / exact.ACTIVATION_RECORD)["phase"] == "ARMING"
        else:
            assert json.loads(subprocess.check_output(command))["status"] == "TRIAL_ARMED"
            assert read(migration.state / exact.INSTALLED_RECORD)["highest_accepted_version"] == "0.2.0"
        tx = read(migration.state / exact.ACTIVATION_RECORD)["transaction"]
        assert tx["authorization_sha256"] == auth_hash
        target = exact.RELEASES_ROOT / "0.2.0" / m.ARCHIVE
        if case == "missing-candidate":
            target.unlink()
            assert exact.main([exact.ACTIVATE_COMMAND]) == 1
        else:
            if case == "interrupted-trial":
                def interrupt_trial():
                    original = exact._write_record

                    def trial_record(root, directory, name, value):
                        original(root, directory, name, value)
                        if value.get("phase") == "SWITCHING":
                            kill_self()

                    exact._write_record = trial_record
                    exact.main([exact.ACTIVATE_COMMAND])

                fork_kill(interrupt_trial)
                assert read(migration.state / exact.ACTIVATION_RECORD)["phase"] == "SWITCHING"
            exact._boot_sha256 = lambda: "c" * 64
            assert exact.main([exact.RESUME_COMMAND]) == 0
        state = read(migration.state / exact.ACTIVATION_RECORD)
        assert state["phase"] == "ROLLED_BACK" and state["transaction"] == tx
        assert read(migration.state / exact.INSTALLED_RECORD)["highest_accepted_version"] == "0.2.0"
        assert read(migration.state / exact.INSTALLED_RECORD)["updater_pyz_sha256"] == migration.package.slot.pyz_sha256
        assert m.digest(m.BACKUP.read_bytes()) == m.R2_SHA
        runtime.verify_ipc(migration.slot)
        assert subprocess.run(command, capture_output=True, check=False).returncode == 1


def run(case):
    assert case in CASES and Path("/.dockerenv").is_file() and os.geteuid() == 0
    assert not any(os.path.lexists(path) for path in (m.ENTRY.parent, m.bootstrap.STATE_ROOT, Path("/run/n3w")))
    sys.argv[0] = str(EXECUTOR)
    manifest = (EXECUTOR.parent / m.MANIFEST).read_bytes()
    package = m.Package((EXECUTOR.parent / "migration.zip").read_bytes(), m.digest(manifest), EXECUTOR.read_bytes())
    for name, relative in m.DESTINATIONS.items():
        raw = (R2 / name).read_bytes()
        assert m.digest(raw) == m.R2_SHA if name == m.ARCHIVE else raw == package.bridge[name]
        put(Path("/") / relative, raw)
    state = m.bootstrap.STATE_ROOT
    state.mkdir(mode=0o700)
    legacy = state / "manager-upgrade.json"
    record(legacy, {"schema": TX_SCHEMA, "phase": "ROLLBACK_COMPLETE", "status": "ROLLED_BACK"})
    legacy_bytes = legacy.read_bytes()

    runtime = LabRuntime()
    runtime.restart_ipc()
    migration = m.Migration(package, runtime)
    baseline = migration.plan()
    assert not migration.journal.exists() and not m.BACKUP.exists()
    auth = canonical({**baseline, "expires_at_unix": int(time.time()) + 600})
    apply = lambda: migration.run(rollback=False, authorization=auth)
    rollback = lambda: migration.run(rollback=True, authorization=None)
    try:
        if case == "clean":
            with migration.store.lock():
                probe = subprocess.run(
                    (sys.executable, "-I", "-X", "importtime", str(EXECUTOR), "--probe-updater-ipc"),
                    capture_output=True, check=True, timeout=4, user=m.bootstrap.MANAGER_UID,
                    group=m.bootstrap.MANAGER_UID, extra_groups=(),
                )
            modules = {
                line.rsplit(b"|", 1)[-1].strip() for line in probe.stderr.splitlines()
                if line.startswith(b"import time:")
            }
            assert b"n3w_t1_core_updater_bootstrap" in modules
            assert b"n3w_t1_core_updater_migration" not in modules, "IPC probe loaded the migration engine"
        if case == "reject-preflight":
            bad = canonical({**baseline, "boot_sha256": "0" * 64, "expires_at_unix": int(time.time()) + 600})
            expect_rejected(lambda: migration.run(rollback=False, authorization=bad), "migration_authorization_invalid")
            remaining = Path("/") / m.DESTINATIONS["ha-ota-monitoring.py"]
            initial = remaining.read_bytes()
            put(remaining, initial + b"\n")
            expect_rejected(apply, "migration_legacy_payload_drift")
            put(remaining, initial)
            assert not migration.journal.exists() and not m.BACKUP.exists()
            runtime.verify_ipc(m.ENTRY)
        elif case.startswith("kill-"):
            anchors = {
                "kill-claim": migration.journal, "kill-backup": m.BACKUP, "kill-slot": migration.slot,
                "kill-activation": state / m.bootstrap.ACTIVATION_RECORD, "kill-launcher": m.ENTRY,
                "kill-rollback": m.ENTRY,
            }

            def interrupt_apply():
                original_publish = m.publish
                original_replace = os.replace
                original_control = runtime.control

                def publish(path, raw, mode):
                    original_publish(path, raw, mode)
                    if path == anchors.get(case):
                        kill_self()

                def replace(source, target, **kwargs):
                    if target == m.ENTRY:
                        kill_self()
                    return original_replace(source, target, **kwargs)

                def control(*args):
                    original_control(*args)
                    if (case == "kill-enable" and args[:2] == ("--no-reload", "enable")
                            or case == "kill-ipc" and args == ("restart", m.IPC_SERVICE_UNIT)):
                        kill_self()

                m.publish = publish
                runtime.control = control
                if case == "kill-staged-launcher":
                    os.replace = replace
                apply()

            fork_kill(interrupt_apply)
            assert migration.read_journal()["phase"] == "PENDING"
            assert migration.read_entry() in ((R2 / m.ARCHIVE).read_bytes(), package.base[m.ARCHIVE])
            if migration.read_entry() == package.base[m.ARCHIVE]:
                expect_rejected(migration.store.require_updater_idle, "updater_first_migration_pending")
                # A new IPC process can select the durable bridge while business writes remain fenced.
                runtime.restart_ipc()
                runtime.verify_ipc(migration.slot)
            runtime.boot_id = "c" * 64
            expect_rejected(apply, "migration_claimed_use_rollback")
            if case == "kill-rollback":
                def interrupt_restore():
                    original = m.publish

                    def publish(path, raw, mode):
                        original(path, raw, mode)
                        if path == m.ENTRY:
                            kill_self()

                    m.publish = publish
                    rollback()

                fork_kill(interrupt_restore)
                assert migration.read_journal()["phase"] == "ROLLING_BACK"
            assert rollback()["phase"] == "ROLLED_BACK"
            assert rollback()["phase"] == "ROLLED_BACK"
            expect_rejected(apply, "migration_claimed_use_rollback")
            assert migration.read_entry() == m.BACKUP.read_bytes() == (R2 / m.ARCHIVE).read_bytes()
            assert not any(os.path.lexists(path) for path in (*migration.data, *migration.units.values(), migration.slot))
            assert not list(m.ENTRY.parent.rglob("*.migration-part"))
        elif case == "sync-failure":
            sync = m._sync_directory
            failures = []

            def fail(path):
                if path == m.ENTRY.parent and migration.read_entry() == package.base[m.ARCHIVE] and not failures:
                    failures.append(path)
                    raise OSError("injected launcher-directory sync failure")
                sync(path)

            m._sync_directory = fail
            try:
                apply()
            except OSError:
                assert len(failures) == 1 and migration.read_journal()["phase"] == "ROLLED_BACK"
            else:
                raise AssertionError("Failed durability must not report migration success")
            assert migration.read_entry() == m.BACKUP.read_bytes() == (R2 / m.ARCHIVE).read_bytes()
            runtime.verify_ipc(m.ENTRY)
        else:
            assert apply()["phase"] == "COMMITTED"
            assert apply()["phase"] == "COMMITTED"
            assert m.digest(m.BACKUP.read_bytes()) == m.R2_SHA
            assert not any((state / name).exists() for name in m.TRIAL_FILES)
            assert len(package.bridge) == 14 and len(package.base) == 4
            if case != "clean":
                trial(case, migration, runtime)
            else:
                expect_rejected(rollback, "migration_rollback_not_authorized")
        assert legacy.read_bytes() == legacy_bytes
        assert migration.baseline() == baseline["baseline_sha256"]
        for name, relative in m.DESTINATIONS.items():
            if name != m.ARCHIVE:
                assert (Path("/") / relative).read_bytes() == (R2 / name).read_bytes()
        print(json.dumps({"case": case, "result": "PASS", "migration": migration.read_journal()}), flush=True)
    finally:
        runtime.control("stop", m.IPC_SERVICE_UNIT, m.IPC_SOCKET_UNIT)
        runtime.listener.close()


if __name__ == "__main__":
    run(sys.argv[1])
