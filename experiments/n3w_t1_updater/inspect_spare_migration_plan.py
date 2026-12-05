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
import time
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
PROFILE = """import sys, time

def stamp(phase):
    print(phase, time.monotonic_ns(), flush=True)

stamp('python_started')
sys.path.insert(0, sys.argv[1])
if sys.argv[2] == 'full':
    from n3w_t1_core_updater_migration import bootstrap
else:
    import n3w_t1_core_updater_bootstrap as bootstrap
stamp('imports_ready')
bootstrap._read_ipc_status()
stamp('status_read')
"""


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


def verified_inputs(report, stage):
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

    os.chdir(stage)
    os.umask(0o077)
    return executor, package


def inspect(report, stage):
    executor, package = verified_inputs(report, stage)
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


def timed_probe(command, timeout):
    start = time.monotonic_ns()
    try:
        child = subprocess.run(
            command, timeout=timeout, check=False, user=999, group=999, extra_groups=(),
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"},
        )
        output, error = child.stdout, child.stderr
        result = {"exit_code": child.returncode}
    except subprocess.TimeoutExpired as failure:
        output, error = failure.stdout or b"", failure.stderr or b""
        result = {"timeout": True}
    result["elapsed_ms"] = (time.monotonic_ns() - start) // 1000000
    result["markers_ms"] = {}
    for line in output.splitlines():
        match = re.fullmatch(rb"(python_started|imports_ready|status_read) ([0-9]{1,20})", line)
        if match is not None:
            key, moment = match.groups()
            result["markers_ms"][key.decode()] = (int(moment) - start) // 1000000
    if error:
        labels = [marker.decode() for marker in PROBE_ERRORS if marker in error]
        result["error"] = labels or ["stderr_sha256_" + hashlib.sha256(error).hexdigest()]
    return result


def measure(report, stage):
    executor, _ = verified_inputs(report, stage)
    sys.path.insert(0, str(executor))
    from n3w_t1_core_updater_bootstrap import HostRuntime, _private_directory
    from n3w_t1_core_updater_v2_state import V2StateStore

    # Match the plan's existing-root and writer-lock checks, then keep the lock only for the comparison.
    os.close(_private_directory(STATE))
    runtime = HostRuntime()
    identity = runtime._running_identity(ENTRY)
    python = (sys.executable, "-I")
    report["unlocked_exact"] = timed_probe((*python, str(executor), "--probe-updater-ipc"), 6)
    with V2StateStore(STATE).lock():
        command = (*python, "-c", PROFILE, str(executor))
        report["locked_full"] = timed_probe((*command, "full"), 6)
        report["locked_bootstrap_only"] = timed_probe((*command, "bootstrap_only"), 4)
    runtime.require_same_process(ENTRY, identity)
    report["ipc_process_unchanged"] = True
    return 0


if __name__ == "__main__":
    timing = sys.argv[2:] == ["--measure"]
    result = {"scope": "probe timing, read-only" if timing else "exact plan, read-only", "status": "OBSERVED"}
    try:
        exit_status = (measure if timing else inspect)(result, Path(sys.argv[1]))
    except (RuntimeError, OSError, IndexError, subprocess.SubprocessError) as error:
        result["status"] = "STOP"
        result["reason"] = str(error) if type(error) is RuntimeError else describe(error)
        exit_status = 2
    print(json.dumps(result, sort_keys=True))
    raise SystemExit(exit_status)
