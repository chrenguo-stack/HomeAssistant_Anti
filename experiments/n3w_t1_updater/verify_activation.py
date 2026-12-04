"""Drive the exact Updater and inherited Unix socket in an expendable container."""

import hashlib
import io
import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import time
import types
import zipimport
from contextlib import redirect_stdout
from pathlib import Path


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def private_record(path, document):
    path.write_text(json.dumps(document), encoding="utf-8")
    path.chmod(0o600)


def read(path):
    return json.loads(path.read_bytes())


def run():
    case = sys.argv[1]
    if case not in {"commit", "candidate-missing", "interrupted", "registered-corrupt", "boot-changed", "directory-sync"}:
        raise SystemExit("unknown activation lab case")
    launcher = Path("/opt/n3w-t1-core-updater/ha-recovery.pyz")
    if not Path("/.dockerenv").is_file() or any(
        os.path.lexists(path) for path in (
            launcher.parent, "/var/lib/n3w-t1-core-updater", "/var/lib/n3w-t1-maintenance", "/run/n3w",
        )
    ):
        raise SystemExit("requires an unused disposable Docker container with isolated OTA paths")
    releases = launcher.parent / "releases"
    previous = releases / "0.1.0/ha-recovery.pyz"
    candidate = releases / "0.2.0/ha-recovery.pyz"
    for bundle, path in (
        ("/exact/bootstrap", launcher), ("/previous", previous), ("/exact/recovery", candidate),
    ):
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(Path(bundle) / "ha-recovery.pyz", path)
        path.chmod(0o644)

    sys.path.insert(0, str(launcher))
    b = types.ModuleType("isolated_exact_bootstrap")
    sys.modules[b.__name__] = b
    exec(zipimport.zipimporter(str(launcher)).get_code("__main__"), b.__dict__)
    sys.path.insert(1, str(previous))
    from n3w_t1_core_updater_common import TX_SCHEMA

    state = b.STATE_ROOT
    state.mkdir(mode=0o700)
    old = {"version": "0.1.0", "pyz_sha256": digest(previous)}
    target = {"version": "0.2.0", "pyz_sha256": digest(candidate)}
    activation = state / b.ACTIVATION_RECORD
    installed = state / b.INSTALLED_RECORD
    private_record(activation, {
        "schema": b.ACTIVATION_SCHEMA, "phase": "COMMITTED", "transaction": None, "accepted": old,
    })
    private_record(installed, {
        "schema": b.INSTALLED_SCHEMA, "updater_version": old["version"],
        "updater_pyz_sha256": old["pyz_sha256"], "highest_accepted_version": old["version"],
    })
    legacy = state / "manager-upgrade.json"
    private_record(legacy, {"schema": TX_SCHEMA, "phase": "ROLLBACK_COMPLETE", "status": "ROLLED_BACK"})
    legacy_bytes = legacy.read_bytes()

    if case == "registered-corrupt":
        registry = Path("/var/lib/n3w-t1-maintenance/transactions")
        registry.parent.mkdir(mode=0o700)
        registry.mkdir(mode=0o700)
        private_record(registry / "registered-transaction.json", {})

    b.IPC_SOCKET.parent.mkdir(parents=True)
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(b.IPC_SOCKET))
    os.chown(b.IPC_SOCKET, 0, b.MANAGER_UID)
    b.IPC_SOCKET.chmod(0o660)
    listener.listen()
    child = (
        "import os, sys; os.dup2(int(sys.argv[1]), 3, inheritable=True); "
        "os.environ.update(LISTEN_PID=str(os.getpid()), LISTEN_FDS='1'); "
        "os.execv(sys.executable, (sys.executable, '-I', sys.argv[2], '--serve-ipc'))"
    )

    class LocalSystemd(b.HostRuntime):
        service = None
        starts = 0

        def stop(self):
            if self.service is not None:
                self.service.terminate()
                self.service.wait(timeout=3)

        def _run(self, command, **kwargs):
            if command[0] != "/usr/bin/systemctl":
                return super()._run(command, **kwargs)
            if command[1] == "start":
                assert command[2] == "n3w-t1-ha-ota-ipc.socket"
            elif command[1] == "restart":
                assert command[2] == b.IPC_SERVICE
                self.stop()
                self.service = subprocess.Popen(
                    (sys.executable, "-I", "-c", child, str(listener.fileno()), str(launcher)),
                    pass_fds=(listener.fileno(),),
                )
                self.starts += 1
            else:
                assert command[1:] == ("show", "-p", "MainPID", "--value", b.IPC_SERVICE)
                return str(self.service.pid if self.service and self.service.poll() is None else 0).encode()
            return b""

    runtime = LocalSystemd()
    b.HostRuntime = lambda: runtime
    sys.argv[0] = str(launcher)

    def invoke(flag):
        output = io.StringIO()
        with redirect_stdout(output):
            code = b.main([flag])
        return code, json.loads(output.getvalue())

    class Interrupted(BaseException):
        pass

    try:
        runtime.restart_ipc()
        original_identity = runtime.verify_ipc(previous)
        with b._locked_state(state):
            b.arm_prepared_trial(
                state, releases, b.Slot.read(old), b.Slot.read(target),
                authorization_sha256="a" * 64, manifest_sha256="b" * 64,
                expires_at_unix=int(time.time()) + 120,
            )
        assert invoke(b.CHECK_TRIAL_COMMAND) == (0, {"phase": "TRIAL", **{
            "updater_version": target["version"], "updater_pyz_sha256": target["pyz_sha256"],
        }})
        assert read(installed)["highest_accepted_version"] == "0.2.0"
        if case == "registered-corrupt":
            assert b.main([b.ACTIVATE_COMMAND]) == 1
            assert read(activation)["phase"] == "TRIAL" and runtime.starts == 1
            assert runtime.verify_ipc(previous) == original_identity
            print("registered-corrupt: rejected before launching candidate")
            return
        if case == "candidate-missing":
            candidate.unlink()
            assert invoke(b.ACTIVATE_COMMAND) == (1, {"phase": "ROLLED_BACK", "recovery_required": False})
            assert runtime.starts == 2
        elif case == "boot-changed":
            stale = read(activation)
            stale["transaction"]["boot_sha256"] = "0" * 64
            private_record(activation, stale)
            assert b.main([b.ACTIVATE_COMMAND]) == 1
            assert runtime.starts == 1
            assert invoke(b.RESUME_COMMAND) == (0, {"phase": "ROLLED_BACK", "recovery_required": False})
            assert runtime.starts == 2
        elif case == "directory-sync":
            sync = os.fsync

            def fail_commit_sync(descriptor):
                if stat.S_ISDIR(os.fstat(descriptor).st_mode) and read(activation)["phase"] == "COMMITTED":
                    raise OSError("fixture terminal directory sync failure")
                sync(descriptor)

            b.os.fsync = fail_commit_sync
            try:
                assert b.main([b.ACTIVATE_COMMAND]) == 1
                assert read(activation)["phase"] == "COMMITTED"
                assert runtime.verify_ipc(candidate) != original_identity
                assert b.main([b.RESUME_COMMAND]) == 1
                assert runtime.starts == 2
            finally:
                b.os.fsync = sync
            assert invoke(b.RESUME_COMMAND) == (0, {"phase": "COMMITTED", "recovery_required": False})
            assert runtime.starts == 2
        elif case == "interrupted":
            write = b._write_record
            def interrupt(root, directory, name, document):
                if name == b.ACTIVATION_RECORD and document["phase"] == "COMMITTED":
                    raise Interrupted
                write(root, directory, name, document)
            b._write_record = interrupt
            try:
                b.main([b.ACTIVATE_COMMAND])
                raise AssertionError("missing interruption")
            except Interrupted:
                pass
            finally:
                b._write_record = write
            assert read(activation)["phase"] == "COMMITTING"
            assert read(installed)["updater_version"] == "0.2.0"
            assert runtime.verify_ipc(candidate) != original_identity
            assert invoke(b.RESUME_COMMAND) == (0, {"phase": "ROLLED_BACK", "recovery_required": False})
            assert runtime.starts == 3
        else:
            assert invoke(b.ACTIVATE_COMMAND) == (0, {"phase": "COMMITTED", "recovery_required": False})
            assert runtime.starts == 2
            assert b.main([b.ACTIVATE_COMMAND]) == 1
            assert runtime.starts == 2

        result = read(activation)
        committed = case in {"commit", "directory-sync"}
        active = candidate if committed else previous
        assert result["accepted"] == (target if committed else old)
        assert runtime.verify_ipc(active) != original_identity
        assert read(installed)["highest_accepted_version"] == "0.2.0"
        assert legacy.read_bytes() == legacy_bytes and digest(previous) == old["pyz_sha256"]
        assert runtime.verify_slot(active)["manager"]["transaction_status"] == "ROLLED_BACK"
        print(f"{case}: {result['phase']}, old Manager ledger unchanged, real IPC and PID verified, water retained")
    finally:
        runtime.stop()
        listener.close()


if __name__ == "__main__":
    run()
