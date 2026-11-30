#!/usr/bin/env python3
"""Pre-R8V13-13 USB allowlist cleanup: delete ONLY the 2 archived R8V13-11 test dirs
(Tx D1 43dac755... and Tx D2 ce8133db...) on bound USB b72ac2fc-... to restore ~18.58 GiB
free headroom before R8V13-13 (4 interruption/reboot transactions).

Strictly preserves:
  - f16cc8ee... (Tx B2 verified target.tar 835,309,535 bytes eba1da95...)
  - f6eb053e... (historical archived dir)
  - All non-N3W-OTA top-level entries on the bound USB filesystem.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

APPROVAL_ENV = "N3W_T1_R8V13_13_USB_CLEANUP_APPROVED"
SSH_TARGET_ENV = "N3W_T1_SSH_TARGET"

EXPECTED_HOST_ED25519_FINGERPRINT = (
    "SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE"
)
EXPECTED_LIVE_PYZ_SHA256 = (
    "26afb32ebc02d929818f2263d7b624f294c892692913f2de8cf732980911d3dd"
)
EXPECTED_TX_D2_ID = (
    "ce8133db68c57058166e84983dca53b21cd7842f5b5f8fc380bacfd5349106e2"
)
EXPECTED_TX_D2_FILE_SHA256 = (
    "f78fdb0c59b019657ce7c54fd4f6cdfb03a76ec63e3e789f9ae0a7b7e3c96ec2"
)
EXPECTED_USB_UUID = "b72ac2fc-79a0-4fb8-888e-f35b0114f959"
KEEP_TX_B2_ID = (
    "f16cc8ee83c01671b95a7e8b8a6d15de2b24a804a103ed0a9d2d04f476c6805d"
)
KEEP_TARGET_ARCHIVE_SHA256 = (
    "eba1da958fc9c759c30d1cb34445c364e895bcd8d5e6c0d8392ab6849ece9973"
)
KEEP_TARGET_ARCHIVE_SIZE = 835309535

ALLOWLIST_DELETE_DIRS = (
    "43dac75536acb22e482129766b777119f25e7a1a33523dde64360864f6692f72",  # Tx D1 (R8V13-11, archived 4c524b7)
    "ce8133db68c57058166e84983dca53b21cd7842f5b5f8fc380bacfd5349106e2",  # Tx D2 (R8V13-11/12, archived 4c524b7)
)

LIVE_PYZ = Path("/opt/n3w-t1-core-updater/ha-recovery.pyz")
TX_FILE = Path("/var/lib/n3w-t1-core-updater/homeassistant-usb-upgrade.json")
HOST_ED25519_PUB = Path("/etc/ssh/ssh_host_ed25519_key.pub")
RETRY_SERVICE = "n3w-t1-ha-recovery-retry.service"

SSH_OPTIONS = (
    "-o",
    "StrictHostKeyChecking=yes",
    "-o",
    "ConnectTimeout=15",
    "-o",
    "ServerAliveInterval=30",
)

REMOTE_FIND_MOUNT_SCRIPT = r"""
import json
import sys

sys.path.insert(0, sys.argv[1])
from n3w_t1_core_updater_ha_recovery_startup import LocalHaPredecessorRuntime

rt = LocalHaPredecessorRuntime()
print(str(rt._original_mountpoint(sys.argv[2])))
"""


class GateError(RuntimeError):
    """Fail-closed gate error."""


@dataclass(frozen=True)
class RemotePaths:
    live_pyz: Path = LIVE_PYZ
    tx_file: Path = TX_FILE
    host_ed25519_pub: Path = HOST_ED25519_PUB


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def run_cmd(
    argv: tuple[str, ...], *, check: bool = True, timeout: int = 120
) -> subprocess.CompletedProcess[bytes]:
    res = subprocess.run(
        argv,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
        timeout=timeout,
    )
    if check and res.returncode != 0:
        err = res.stderr.decode("utf-8", "replace").strip()[:400]
        raise GateError(f"cmd_failed:{argv[0]}:rc={res.returncode}:{err}")
    return res


def validate_allowlist_plan(ota_root: Path) -> list[Path]:
    if not ota_root.is_dir() or ota_root.is_symlink():
        raise GateError("ota_root_invalid")
    targets: list[Path] = []
    for name in ALLOWLIST_DELETE_DIRS:
        if "/" in name or name in {".", ".."} or name == KEEP_TX_B2_ID:
            raise GateError(f"allowlist_entry_unsafe:{name}")
        candidate = ota_root / name
        if candidate.is_symlink():
            raise GateError(f"allowlist_entry_is_symlink:{name}")
        if candidate.is_dir():
            targets.append(candidate)
    return targets


def run_remote_cleanup(*, paths: RemotePaths = RemotePaths(), require_root: bool = True) -> int:
    if require_root and os.geteuid() != 0:
        raise GateError("root_required")
    if not paths.host_ed25519_pub.is_file():
        raise GateError("host_ed25519_pub_missing")
    tokens = (
        run_cmd(("ssh-keygen", "-lf", str(paths.host_ed25519_pub)), timeout=30)
        .stdout.decode("utf-8", "replace")
        .strip()
        .split()
    )
    if len(tokens) < 2 or tokens[1] != EXPECTED_HOST_ED25519_FINGERPRINT:
        raise GateError("host_ed25519_fingerprint_drift")
    if sha256_file(paths.live_pyz) != EXPECTED_LIVE_PYZ_SHA256:
        raise GateError("live_pyz_digest_drift")

    retry_state = (
        run_cmd(("systemctl", "is-active", RETRY_SERVICE), check=False, timeout=30)
        .stdout.decode("utf-8", "replace")
        .strip()
    )
    if retry_state not in {"inactive", "failed"}:
        raise GateError(f"retry_service_not_idle:{retry_state}")

    tx_sha = sha256_file(paths.tx_file)
    tx_doc = json.loads(paths.tx_file.read_text(encoding="utf-8"))
    if (
        tx_sha != EXPECTED_TX_D2_FILE_SHA256
        or tx_doc.get("transaction_id_sha256") != EXPECTED_TX_D2_ID
        or tx_doc.get("status") != "ROLLED_BACK"
        or tx_doc.get("phase") != "U13B_ROLLED_BACK"
        or tx_doc.get("recovery_required") is not False
    ):
        raise GateError("tx_d2_not_terminal_u13b")

    mount_str = (
        run_cmd(
            ("/usr/bin/python3", "-I", "-c", REMOTE_FIND_MOUNT_SCRIPT, str(paths.live_pyz), EXPECTED_USB_UUID),
            timeout=30,
        )
        .stdout.decode("utf-8", "replace")
        .strip()
    )
    usb_mount = Path(mount_str)
    ota_root = usb_mount / "N3W-OTA"
    keep_target = ota_root / KEEP_TX_B2_ID / "target.tar"
    if (
        not keep_target.is_file()
        or keep_target.is_symlink()
        or keep_target.lstat().st_size != KEEP_TARGET_ARCHIVE_SIZE
    ):
        raise GateError("keep_tx_b2_target_missing_before_cleanup")

    vfs_before = os.statvfs(usb_mount)
    free_before = vfs_before.f_bavail * vfs_before.f_frsize

    targets = validate_allowlist_plan(ota_root)
    deleted_prefixes: list[str] = []
    for target in targets:
        shutil.rmtree(target)
        deleted_prefixes.append(target.name[:12])

    os.sync()
    vfs_after = os.statvfs(usb_mount)
    free_after = vfs_after.f_bavail * vfs_after.f_frsize

    if (
        not keep_target.is_file()
        or keep_target.lstat().st_size != KEEP_TARGET_ARCHIVE_SIZE
        or sha256_file(keep_target) != KEEP_TARGET_ARCHIVE_SHA256
    ):
        raise GateError("keep_tx_b2_target_drift_after_cleanup")

    guard = run_cmd(
        ("/usr/bin/python3", "-I", str(paths.live_pyz), "--check-application-start"),
        check=False,
        timeout=60,
    )
    if guard.returncode != 0:
        raise GateError(f"boot_guard_failed:{guard.returncode}")

    remaining_ota = sorted(p.name for p in ota_root.iterdir())
    top_entries = sorted(p.name for p in usb_mount.iterdir())

    print(f"USB_FREE_BEFORE={free_before}")
    print(f"USB_FREE_AFTER={free_after}")
    print(f"USB_FREED_BYTES={free_after - free_before}")
    print(f"DELETED_COUNT={len(deleted_prefixes)}")
    print(f"DELETED_PREFIXES={deleted_prefixes}")
    print(f"REMAINING_OTA_DIRS={remaining_ota}")
    print(f"USB_TOP_ENTRIES={top_entries}")
    print(f"KEEP_TX_B2_TARGET_SIZE={keep_target.lstat().st_size}")
    print(f"BOOT_GUARD_RC={guard.returncode}")
    print("RESULT=R8V13_13_PRE_USB_ALLOWLIST_CLEANUP_PASS")
    return 0


def run_local_driver() -> int:
    if os.environ.get(APPROVAL_ENV) != "YES":
        raise GateError(f"explicit_approval_required:{APPROVAL_ENV}=YES")
    ssh_target = os.environ.get(SSH_TARGET_ENV, "").strip()
    if not ssh_target:
        raise GateError(f"ssh_target_required:{SSH_TARGET_ENV}")

    script_bytes = Path(__file__).read_bytes()
    with tempfile.TemporaryDirectory(prefix="n3w-r8v13-13-clean-") as raw_tmp:
        ctl_path = str(Path(raw_tmp) / "ssh.ctl")
        ssh_opts = (
            *SSH_OPTIONS,
            "-o",
            f"ControlPath={ctl_path}",
            "-o",
            "ControlMaster=no",
            "-o",
            "BatchMode=yes",
        )
        master_started = False
        try:
            master = subprocess.run(
                ("ssh", *SSH_OPTIONS, "-MNf", "-S", ctl_path, ssh_target),
                check=False,
                timeout=120,
            )
            if master.returncode != 0:
                raise GateError(f"ssh_control_master_failed:{master.returncode}")
            master_started = True
            res = subprocess.run(
                ("ssh", *ssh_opts, ssh_target, "/usr/bin/python3 - --remote-run"),
                input=script_bytes,
                check=False,
                timeout=300,
            )
            return res.returncode
        finally:
            if master_started:
                subprocess.run(
                    ("ssh", "-S", ctl_path, "-O", "exit", ssh_target),
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=30,
                )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pre-R8V13-13 allowlist USB cleanup (Tx D1 + Tx D2 only)")
    parser.add_argument("--remote-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.remote_run:
            return run_remote_cleanup()
        return run_local_driver()
    except GateError as error:
        print(f"GATE_STOP={error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
