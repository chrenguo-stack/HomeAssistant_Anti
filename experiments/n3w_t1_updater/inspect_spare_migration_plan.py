"""Record the inner IPC failure of the exact UOTA-06 read-only plan."""

import collections
import hashlib
import json
import os
import platform
import re
import runpy
import stat
import subprocess
import sys
from pathlib import Path

EXECUTOR = "01581b572ca1bdafa18a4ebe031e8dc7998a56ceed6dc3e2cc7567aa50fba5c9"
PACKAGE = "a265568f181c7842bb0e3caceb9cfe17fdc93e1e3c0aa519941e2fe5f5008169"
MANIFEST = "4a2c088876255ca0e8ec740fdf97adc73399a362d97b5e2c407fce57b8632afe"
R2 = "5be82d4e9868fbcfc7ef63c991c06152c43ae6e227b4ce9dc036d25f3e756c28"
ENTRY = Path("/opt/n3w-t1-core-updater/ha-recovery.pyz")
STATE = Path("/var/lib/n3w-t1-core-updater")
FINGERPRINT = b"SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE"
TRACE_FUNCTIONS = {"_running_identity", "require_same_process", "verify_ipc", "_run"}
PROBE_ERRORS = (
    b"updater_ipc_status_invalid", b"updater_ipc_probe_uid_invalid", b"Permission denied",
    b"PermissionError", b"can't open file", b"FileNotFoundError", b"TimeoutError",
    b"ConnectionRefusedError", b"ModuleNotFoundError", b"ImportError", b"can't find '__main__'",
)


def checked(path, digest):
    metadata = path.lstat()
    if (
        path.resolve(strict=True) != path or metadata.st_uid != 0
        or not stat.S_ISREG(metadata.st_mode) or metadata.st_mode & 0o022
        or not 0 < metadata.st_size <= 2 * 1024 * 1024
        or hashlib.sha256(path.read_bytes()).hexdigest() != digest
    ):
        raise RuntimeError("input_binding_mismatch")


def describe(error):
    value = str(error)
    if re.fullmatch(r"updater_[a-z0-9_]{3,96}", value):
        return value
    if isinstance(error, subprocess.CalledProcessError):
        return f"child_exit_{error.returncode}"
    if isinstance(error, OSError):
        return f"{type(error).__name__}_errno_{error.errno}"
    return type(error).__name__


def inspect(report, stage):
    if os.geteuid() != 0 or os.getegid() != 0 or platform.machine() not in {"aarch64", "arm64"}:
        raise RuntimeError("spare_root_arm64_required")
    key = subprocess.check_output(
        ("/usr/bin/ssh-keygen", "-lf", "/etc/ssh/ssh_host_ed25519_key.pub", "-E", "sha256"), timeout=6,
    ).split()
    if len(key) < 2 or key[1] != FINGERPRINT:
        raise RuntimeError("spare_t1_identity_mismatch")
    report["spare_identity"] = "MATCH"
    if not re.fullmatch(r"/var/tmp/n3w-uota06\.[A-Za-z0-9]{8}", str(stage)):
        raise RuntimeError("stage_path_unverified")
    metadata = stage.lstat()
    if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != 0 or metadata.st_mode & 0o022:
        raise RuntimeError("stage_metadata_unverified")
    if (os.path.lexists(STATE / "updater-migration.json")
            or os.path.lexists(stage / "migration-authorization.json")
            or os.path.lexists(ENTRY.parent / "r2-original")):
        raise RuntimeError("migration_state_changed")
    checked(ENTRY, R2)
    executor = stage / "migration.pyz"
    package = stage / "migration.zip"
    checked(executor, EXECUTOR)
    checked(package, PACKAGE)

    for unit in ("n3w-t1-ha-ota-ipc.service", "n3w-t1-ha-ota-ipc.socket"):
        subprocess.run(("/usr/bin/systemctl", "is-active", "--quiet", unit), check=True, timeout=6)

    outcomes = collections.Counter()
    failures = collections.defaultdict(collections.Counter)
    paths = collections.Counter()
    original = subprocess.run

    def record_probe(command, *args, **kwargs):
        if command[-1] != "--probe-updater-ipc":
            return original(command, *args, **kwargs)
        paths["staged_executor" if command[-2] == str(executor) else "other"] += 1
        kwargs["stderr"] = subprocess.PIPE
        try:
            result = original(command, *args, **kwargs)
        except subprocess.CalledProcessError as error:
            data = error.stderr or b""
            labels = [marker.decode() for marker in PROBE_ERRORS if marker in data]
            label = "+".join(labels) if labels else "stderr_sha256_" + hashlib.sha256(data).hexdigest()
            outcomes[f"exit_{error.returncode}:{label}"] += 1
            raise
        except (OSError, subprocess.TimeoutExpired) as error:
            outcomes[describe(error)] += 1
            raise
        outcomes[f"exit_{result.returncode}"] += 1
        return result

    def local_trace(frame, event, value):
        if event == "exception":
            failures[frame.f_code.co_name][describe(value[1])] += 1
        return local_trace

    def trace(frame, event, _):
        if (event == "call" and frame.f_code.co_name in TRACE_FUNCTIONS
                and frame.f_code.co_filename.endswith("/n3w_t1_core_updater_bootstrap.py")):
            return local_trace
        return None

    os.chdir(stage)
    os.umask(0o077)
    sys.argv[:] = [str(executor), "plan", "--package", str(package), "--manifest-sha256", MANIFEST]
    subprocess.run = record_probe
    sys.settrace(trace)
    code = 0
    try:
        runpy.run_path(str(executor), run_name="__main__")
    except SystemExit as error:
        code = error.code
    finally:
        sys.settrace(None)
        subprocess.run = original
        report.update(plan_exit_code=code, ipc_exceptions=failures, probe_paths=paths, probe_outcomes=outcomes)
    return code


if __name__ == "__main__":
    result = {"scope": "exact plan, read-only", "status": "OBSERVED"}
    try:
        exit_status = inspect(result, Path(sys.argv[1]))
    except (RuntimeError, OSError, IndexError, subprocess.SubprocessError) as error:
        result["status"] = "STOP"
        result["reason"] = str(error) if type(error) is RuntimeError else describe(error)
        exit_status = 2
    print(json.dumps(result, sort_keys=True))
    raise SystemExit(exit_status)
