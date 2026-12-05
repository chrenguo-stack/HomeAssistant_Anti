"""Read the stopped UOTA-06 preflight's listener identity and status response."""

import hashlib
import json
import os
import platform
import re
import stat
import subprocess
import sys
from pathlib import Path

FINGERPRINT = "SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE"
EXECUTOR = "01581b572ca1bdafa18a4ebe031e8dc7998a56ceed6dc3e2cc7567aa50fba5c9"
R2 = "5be82d4e9868fbcfc7ef63c991c06152c43ae6e227b4ce9dc036d25f3e756c28"
ENTRY = Path("/opt/n3w-t1-core-updater/ha-recovery.pyz")
STATE = Path("/var/lib/n3w-t1-core-updater")
IPC_SERVICE = "n3w-t1-ha-ota-ipc.service"
IPC_SOCKET_UNIT = "n3w-t1-ha-ota-ipc.socket"
IPC = Path("/run/n3w/t1-ota/ha-ota.sock")
PYTHON = "/usr/bin/python3"
PEER = """import json, os, re, socket, sys
result = {"effective_uid": os.geteuid(), "effective_gid": os.getegid(),
          "executor_readable": os.access(sys.argv[1], os.R_OK)}
where = "connect"
try:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(2)
        client.connect(sys.argv[2])
        where = "status_io"
        client.sendall(b'{"schema":"gh.n3w-t1-ha-ota-ipc-request/1","operation":"status"}\\n')
        client.shutdown(socket.SHUT_WR)
        with client.makefile("rb") as reply:
            raw = reply.read(8193)
    where = "status_decode"
    doc = json.loads(raw)
    names = {"schema", "accepted", "code", "phase", "progress_percent", "error_code"}
    result.update(reply_bytes=len(raw), has_newline=raw.endswith(b"\\n"),
                  fields_match=isinstance(doc, dict) and doc.keys() == names)
    result["schema_match"] = doc.get("schema") == "gh.n3w-t1-ha-ota-ipc-response/1"
    result["accepted"] = doc.get("accepted") is True
    for key, pattern in (("phase", r"[A-Z][A-Z0-9_]{0,95}"),
                         ("code", r"[a-z0-9_]{3,96}"),
                         ("error_code", r"[a-z0-9_]{3,96}")):
        value = doc.get(key)
        result[key] = value if value is None or isinstance(value, str) and re.fullmatch(pattern, value) else "INVALID"
    progress = doc.get("progress_percent")
    result["progress_valid"] = progress is None or type(progress) is int and 0 <= progress <= 100
except Exception as error:
    result.update(error=type(error).__name__, at=where)
    if isinstance(error, OSError):
        result["errno"] = error.errno
print(json.dumps(result, sort_keys=True))
"""


def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def call(*args, **options):
    return subprocess.run(
        args, capture_output=True, timeout=6, check=False,
        env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"}, **options,
    )


def systemd(unit):
    result = call("/usr/bin/systemctl", "show", "-p", "ActiveState", "-p", "MainPID", unit)
    if result.returncode:
        return {}
    return dict(item.split("=", 1) for item in result.stdout.decode().splitlines() if "=" in item)


def inspect(report, stage):
    if os.geteuid() != 0 or os.getegid() != 0 or platform.machine() not in {"aarch64", "arm64"}:
        raise RuntimeError("spare_root_arm64_required")
    key = call("/usr/bin/ssh-keygen", "-lf", "/etc/ssh/ssh_host_ed25519_key.pub", "-E", "sha256").stdout.split()
    if len(key) < 2 or key[1].decode() != FINGERPRINT:
        raise RuntimeError("spare_t1_identity_mismatch")
    report["spare_identity"] = "MATCH"
    report["boot_sha256"] = hashlib.sha256(Path("/proc/sys/kernel/random/boot_id").read_bytes().strip()).hexdigest()
    report["fixed_entry_r2"] = checksum(ENTRY) == R2
    report["journal_present"] = os.path.lexists(STATE / "updater-migration.json")
    report["authorization_present"] = os.path.lexists(stage / "migration-authorization.json")
    report["backup_present"] = os.path.lexists(ENTRY.parent / "r2-original" / ENTRY.name)
    if not report["fixed_entry_r2"] or report["journal_present"]:
        raise RuntimeError("migration_state_changed")
    executor = stage / "migration.pyz"
    if not re.fullmatch(r"/var/tmp/n3w-uota06\.[A-Za-z0-9]{8}", str(stage)) or executor.resolve(strict=True) != executor:
        raise RuntimeError("executor_path_unverified")
    parent = stage.lstat()
    entry = executor.lstat()
    if (
        parent.st_uid != 0 or not stat.S_ISDIR(parent.st_mode) or parent.st_mode & 0o022
        or entry.st_uid != 0 or not stat.S_ISREG(entry.st_mode) or entry.st_mode & 0o022
        or not 0 < entry.st_size <= 2 * 1024 * 1024 or checksum(executor) != EXECUTOR
    ):
        raise RuntimeError("executor_bytes_unverified")

    sys.path.insert(0, str(executor))
    from n3w_t1_core_updater_bootstrap import BootstrapError, HostRuntime

    service = systemd(IPC_SERVICE)
    socket_unit = systemd(IPC_SOCKET_UNIT)
    report["service_active"] = service.get("ActiveState") == "active"
    report["socket_active"] = socket_unit.get("ActiveState") == "active"
    pid = service.get("MainPID", "")
    if not (report["service_active"] and report["socket_active"] and re.fullmatch(r"[1-9][0-9]*", pid)):
        raise RuntimeError("ipc_or_socket_inactive")

    runtime = HostRuntime()
    try:
        runtime._running_identity(ENTRY)
        report["identity_gate"] = "MATCH"
    except (BootstrapError, OSError) as error:
        report["identity_gate"] = str(error) if isinstance(error, BootstrapError) else type(error).__name__
    proc = Path("/proc") / pid
    argv = (proc / "cmdline").read_bytes().split(b"\0")
    report["argv0_exact"] = argv[:1] == [os.fsencode(PYTHON)]
    report["legacy_args_match"] = argv[1:] == [b"-I", os.fsencode(ENTRY), b"--serve-ipc", b""]
    report["interpreter_matches"] = os.path.samefile(proc / "exe", PYTHON)
    metadata = IPC.lstat()
    report["socket_metadata"] = {"mode": f"{stat.S_IMODE(metadata.st_mode):04o}",
                                 "uid": metadata.st_uid, "gid": metadata.st_gid}
    credentials = {"user": 999, "group": 999, "extra_groups": ()}
    peer = call(PYTHON, "-IB", "-c", PEER, str(executor), str(IPC), **credentials)
    report["direct_peer"] = json.loads(peer.stdout) if peer.returncode == 0 else {"exit_code": peer.returncode}
    exact = call(PYTHON, "-I", str(executor), "--probe-updater-ipc", **credentials)
    known = ("updater_ipc_status_invalid", "updater_ipc_probe_uid_invalid", "can't open file",
             "PermissionError", "ConnectionRefusedError", "FileNotFoundError", "TimeoutError", "ModuleNotFoundError")
    reason = next((item for item in known if item.encode() in exact.stderr), None)
    report["staged_probe"] = {"exit_code": exact.returncode, "reason": reason,
                              "stderr_sha256": hashlib.sha256(exact.stderr).hexdigest() if exact.stderr else None}
    report["pid_unchanged"] = systemd(IPC_SERVICE).get("MainPID") == pid


if __name__ == "__main__":
    result = {"scope": "read-only IPC status", "status": "OBSERVED"}
    try:
        inspect(result, Path(sys.argv[1]))
    except (RuntimeError, OSError, ValueError, IndexError, subprocess.SubprocessError) as error:
        result["status"] = "STOP"
        result["reason"] = str(error) if type(error) is RuntimeError else type(error).__name__
    print(json.dumps(result, sort_keys=True))
    raise SystemExit(0 if result["status"] == "OBSERVED" else 2)
