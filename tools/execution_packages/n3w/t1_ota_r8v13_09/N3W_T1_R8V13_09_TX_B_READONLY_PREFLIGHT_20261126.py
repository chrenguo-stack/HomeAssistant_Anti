#!/usr/bin/env python3
"""Strictly read-only R8V13-09 fresh transaction B (2026.10.0 -> 2026.10.4) preflight.

Performs zero writes on macOS or spare T1:
1. Verifies repository origin is chrenguo-stack/HomeAssistant_Anti and checks
   infra/n3w-t1/upgrades/homeassistant-2026.10.4.json exact binding.
2. Scans safe local macOS directories (never touching chrenguo-stack/HomeAssistant)
   for the frozen 2026.10.4 archive (835,309,535 bytes, sha256 eba1da95...) or
   its artifact ZIP (sha256 df95749c...).
3. Over SSH on spare T1, re-binds terminal transaction A, live ha-recovery.pyz,
   and exact 2026.10.0 launch; checks whether eba1da95... is already present on
   T1/USB; runs read-only docker-image-save measurement of current 2026.10.0
   predecessor; and reports exact root/USB dynamic capacity budgets.

Local Mac driver uses Python 3.9+ stdlib only.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import stat
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SSH_TARGET_ENV = "N3W_T1_SSH_TARGET"
SSH_CONTROL_PATH_ENV = "N3W_T1_SSH_CONTROL_PATH"
ARTIFACT_DIR_ENV = "N3W_T1_HA_EXACT_ARTIFACT_DIR"
ALLOWED_REPO_SLUG = "chrenguo-stack/HomeAssistant_Anti"

TARGET_MANIFEST_REL = "infra/n3w-t1/upgrades/homeassistant-2026.10.4.json"
EXPECTED_TARGET_MANIFEST_BLOB = "6966b4fe4d7620ccc436643cc840da9ae95e6010"
EXPECTED_TARGET_REF = "local/n3w-homeassistant:2026.10.4-5881590f"
EXPECTED_PREDECESSOR_REF = "local/n3w-homeassistant:2026.10.0-0c73235a"
EXPECTED_PREDECESSOR_ID = (
    "sha256:c261fa53f30508951833492ba2a19af6cfbb6aa8f2806b531d8f5c6599265306"
)
EXPECTED_FROZEN_ARCHIVE_SHA256 = (
    "eba1da958fc9c759c30d1cb34445c364e895bcd8d5e6c0d8392ab6849ece9973"
)
EXPECTED_FROZEN_ARCHIVE_SIZE = 835309535
EXPECTED_FROZEN_ZIP_SHA256 = (
    "df95749cec1e48796d2cf3241d19739601fe7be78c48638284d10eec786e4fd2"
)
EXPECTED_USB_FALLBACK_PREDECESSOR_SIZE = 2447090176
EXPECTED_USB_FALLBACK_PREDECESSOR_SHA256 = (
    "6502b8cdbf706d746e32311fdaa39ffc5ca703d76f766806bbb21d3c71278d1f"
)

EXPECTED_HOST_ED25519_FINGERPRINT = (
    "SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE"
)
EXPECTED_LIVE_PYZ_SHA256 = (
    "507b23c92fcd853fa06340c713e247da28bcce5c572e466bae8ba3bcff029bd0"
)
EXPECTED_TX_A_ID = (
    "86b2fb28429672f6bd27269a62549d774e50814e1e428d6a79a8de531eb0cea0"
)
EXPECTED_TX_A_FILE_SHA256 = (
    "7de77da1a77b68d2cebd2e4fb66cfd437af454daed6af8e7310307b9bffbb94c"
)
EXPECTED_LIVE_2026_10_0_LAUNCH_SHA256 = (
    "6df314ff886a9960c1ee9c52928391d4d36cc288242425bccb16ad1c00c8209d"
)
EXPECTED_USB_UUID = "b72ac2fc-79a0-4fb8-888e-f35b0114f959"

LIVE_PYZ = Path("/opt/n3w-t1-core-updater/ha-recovery.pyz")
UPDATER_STATE_ROOT = Path("/var/lib/n3w-t1-core-updater")
TX_FILE = UPDATER_STATE_ROOT / "homeassistant-usb-upgrade.json"
HOST_ED25519_PUB = Path("/etc/ssh/ssh_host_ed25519_key.pub")

SSH_OPTIONS = (
    "-o",
    "StrictHostKeyChecking=yes",
    "-o",
    "ConnectTimeout=15",
)

REMOTE_MEASURE_SCRIPT = r"""
import json
import os
import stat
import sys
from pathlib import Path

live_pyz = sys.argv[1]
tx_path = Path(sys.argv[2])
expected_pred_ref = sys.argv[3]
expected_pred_id = sys.argv[4]
expected_target_ref = sys.argv[5]
expected_launch_sha = sys.argv[6]
expected_usb_uuid = sys.argv[7]

sys.path.insert(0, live_pyz)
from n3w_t1_core_updater_ha_recovery_startup import LocalHaPredecessorRuntime
from n3w_t1_core_updater_ha_usb_state import validate_transaction_document
from n3w_t1_portable_image_identity import observe_docker_image

tx = validate_transaction_document(json.loads(tx_path.read_text(encoding="utf-8")))
if tx.get("status") != "COMMITTED" or tx.get("phase") != "U13A_COMMITTED":
    raise SystemExit("tx_a_not_committed")

runtime = LocalHaPredecessorRuntime()
runtime.require_recovery_install()
binding, origins = runtime._restart_binding()
if binding["launch_sha256"] != expected_launch_sha:
    raise SystemExit(f"live_launch_sha_drift:{binding['launch_sha256']}")
ha_img = binding["images"]["homeassistant"]
if ha_img["reference"] != expected_pred_ref or ha_img["runtime_id"] != expected_pred_id:
    raise SystemExit("live_ha_image_drift")
if runtime.image_binding_modes_v2().get("homeassistant") != "dynamic":
    raise SystemExit("ha_binding_mode_not_dynamic")

obs_target = observe_docker_image(
    expected_target_ref,
    runner=lambda argv, **kw: runtime._run(argv, timeout=kw["timeout"], check=False),
)
if obs_target.status != "NOT_FOUND":
    raise SystemExit("target_2026_10_4_already_present")

measured_predecessor_bytes = runtime._measure_predecessor_archive(expected_pred_ref)
mount = runtime._original_mountpoint(expected_usb_uuid)
usb_vfs = os.statvfs(mount)
usb_block = usb_vfs.f_frsize
usb_available_bytes = usb_vfs.f_bavail * usb_block
root_vfs = os.statvfs("/")
root_block = root_vfs.f_frsize
root_available_bytes = root_vfs.f_bavail * root_block

print(
    json.dumps(
        {
            "live_launch_sha256": binding["launch_sha256"],
            "measured_predecessor_2026_10_0_bytes": measured_predecessor_bytes,
            "usb_mount": str(mount),
            "usb_block_size": usb_block,
            "usb_available_bytes": usb_available_bytes,
            "root_block_size": root_block,
            "root_available_bytes": root_available_bytes,
        },
        sort_keys=True,
    )
)
"""


class GateError(RuntimeError):
    """Fail-closed gate error."""


@dataclass(frozen=True)
class RemotePaths:
    live_pyz: Path = LIVE_PYZ
    state_root: Path = UPDATER_STATE_ROOT
    tx_file: Path = TX_FILE
    host_ed25519_pub: Path = HOST_ED25519_PUB


def _ssh_options() -> tuple[str, ...]:
    control_path = os.environ.get(SSH_CONTROL_PATH_ENV, "").strip()
    if control_path:
        return (
            *SSH_OPTIONS,
            "-o",
            f"ControlPath={control_path}",
            "-o",
            "ControlMaster=auto",
        )
    return SSH_OPTIONS


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def run_cmd(
    argv: tuple[str, ...] | list[str],
    *,
    check: bool = True,
    timeout: int = 180,
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        argv,
        check=check,
        capture_output=True,
        timeout=timeout,
    )


def require_authorized_repo(repo: Path) -> str:
    result = run_cmd(("git", "-C", str(repo), "remote", "get-url", "origin"))
    remote_url = result.stdout.decode("utf-8", "replace").strip()
    normalized = remote_url.removesuffix(".git")
    if not normalized.endswith(ALLOWED_REPO_SLUG):
        raise GateError(f"unauthorized_repository_origin:{remote_url}")
    return remote_url


def verify_target_manifest(repo: Path) -> dict[str, Any]:
    require_authorized_repo(repo)
    target_path = repo / TARGET_MANIFEST_REL
    if not target_path.is_file() or target_path.is_symlink():
        raise GateError("target_manifest_missing")
    blob = (
        run_cmd(("git", "-C", str(repo), "hash-object", TARGET_MANIFEST_REL), timeout=30)
        .stdout.decode("utf-8", "replace")
        .strip()
    )
    if blob != EXPECTED_TARGET_MANIFEST_BLOB:
        raise GateError(f"target_manifest_blob_drift:{blob}")
    doc = json.loads(target_path.read_text(encoding="utf-8"))
    if (
        doc.get("component") != "homeassistant"
        or doc.get("target_image_ref") != EXPECTED_TARGET_REF
        or doc.get("expected_predecessor_image_ref") != EXPECTED_PREDECESSOR_REF
        or doc.get("target_archive_sha256") != EXPECTED_FROZEN_ARCHIVE_SHA256
        or doc.get("target_platform") != "linux/arm64"
    ):
        raise GateError("target_manifest_content_drift")
    return doc


def _is_forbidden_repo_path(path: Path) -> bool:
    parts = path.parts
    return "HomeAssistant" in parts and "HomeAssistant_Anti" not in parts


def find_frozen_archive_in_roots(
    roots: list[Path],
    *,
    max_depth: int = 4,
    verify_zip_hash: bool = True,
) -> dict[str, str]:
    """Read-only search for exact frozen 2026.10.4 archive or its ZIP by size/name."""
    visited: set[Path] = set()
    for root in roots:
        if not root.exists() or not root.is_dir():
            continue
        try:
            resolved_root = root.resolve()
        except OSError:
            continue
        if resolved_root in visited or _is_forbidden_repo_path(resolved_root):
            continue
        visited.add(resolved_root)

        base_depth = len(resolved_root.parts)
        for current, dirs, files in os.walk(resolved_root, followlinks=False):
            current_path = Path(current)
            if _is_forbidden_repo_path(current_path):
                dirs[:] = []
                continue
            depth = len(current_path.parts) - base_depth
            if depth >= max_depth:
                dirs[:] = []
            else:
                dirs[:] = [
                    d
                    for d in dirs
                    if not d.startswith(".")
                    and d not in {"HomeAssistant", "Library", "node_modules", ".git"}
                ]
            for name in files:
                candidate = current_path / name
                try:
                    info = candidate.lstat()
                except OSError:
                    continue
                if not stat.S_ISREG(info.st_mode):
                    continue
                if info.st_size == EXPECTED_FROZEN_ARCHIVE_SIZE:
                    if sha256_file(candidate) == EXPECTED_FROZEN_ARCHIVE_SHA256:
                        return {
                            "found": "true",
                            "kind": "frozen_tar_gz",
                            "path": str(candidate),
                        }
                elif (
                    verify_zip_hash
                    and name.endswith(".zip")
                    and "2026.10.4" in name
                    and 700_000_000 <= info.st_size <= 900_000_000
                    and sha256_file(candidate) == EXPECTED_FROZEN_ZIP_SHA256
                ):
                    return {
                        "found": "true",
                        "kind": "frozen_artifact_zip",
                        "path": str(candidate),
                    }
    return {"found": "false", "kind": "none", "path": ""}


def _round_up_with_overhead(size: int, block: int) -> int:
    return ((size + block - 1) // block) * block + block


def run_remote_preflight(
    *,
    paths: RemotePaths = RemotePaths(),
    require_root: bool = True,
) -> int:
    if require_root and os.geteuid() != 0:
        raise GateError("root_required")
    if not paths.host_ed25519_pub.is_file():
        raise GateError("host_ed25519_pub_missing")
    fp_tokens = (
        run_cmd(("ssh-keygen", "-lf", str(paths.host_ed25519_pub)), timeout=30)
        .stdout.decode("utf-8", "replace")
        .strip()
        .split()
    )
    if len(fp_tokens) < 2 or fp_tokens[1] != EXPECTED_HOST_ED25519_FINGERPRINT:
        raise GateError("host_ed25519_fingerprint_drift")

    if sha256_file(paths.live_pyz) != EXPECTED_LIVE_PYZ_SHA256:
        raise GateError("live_pyz_digest_drift")
    if sha256_file(paths.tx_file) != EXPECTED_TX_A_FILE_SHA256:
        raise GateError("tx_a_file_sha256_drift")

    result = run_cmd(
        (
            "/usr/bin/python3",
            "-I",
            "-c",
            REMOTE_MEASURE_SCRIPT,
            str(paths.live_pyz),
            str(paths.tx_file),
            EXPECTED_PREDECESSOR_REF,
            EXPECTED_PREDECESSOR_ID,
            EXPECTED_TARGET_REF,
            EXPECTED_LIVE_2026_10_0_LAUNCH_SHA256,
            EXPECTED_USB_UUID,
        ),
        check=False,
        timeout=300,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).decode("utf-8", "replace").strip()
        raise GateError(f"remote_measure_failed:{detail[:240]}")
    measured = json.loads(result.stdout.decode("utf-8"))

    usb_mount = Path(measured["usb_mount"])
    remote_frozen = find_frozen_archive_in_roots(
        [paths.state_root, usb_mount, Path("/root"), Path("/tmp")],
        max_depth=3,
    )
    fallback_path = usb_mount / "N3W-OTA" / EXPECTED_TX_A_ID / "predecessor.tar"
    fallback_present = (
        fallback_path.is_file()
        and not fallback_path.is_symlink()
        and fallback_path.lstat().st_size == EXPECTED_USB_FALLBACK_PREDECESSOR_SIZE
    )

    pred_bytes = int(measured["measured_predecessor_2026_10_0_bytes"])
    usb_block = int(measured["usb_block_size"])
    usb_avail = int(measured["usb_available_bytes"])
    root_block = int(measured["root_block_size"])
    root_avail = int(measured["root_available_bytes"])

    pred_usb_req = _round_up_with_overhead(pred_bytes, usb_block)
    frozen_root_req = _round_up_with_overhead(EXPECTED_FROZEN_ARCHIVE_SIZE, root_block)
    frozen_usb_req = (
        _round_up_with_overhead(EXPECTED_FROZEN_ARCHIVE_SIZE, usb_block) + pred_usb_req
    )
    fallback_root_req = _round_up_with_overhead(
        EXPECTED_USB_FALLBACK_PREDECESSOR_SIZE, root_block
    )
    fallback_usb_req = (
        _round_up_with_overhead(EXPECTED_USB_FALLBACK_PREDECESSOR_SIZE, usb_block)
        + pred_usb_req
    )

    if sha256_file(paths.tx_file) != EXPECTED_TX_A_FILE_SHA256:
        raise GateError("post_preflight_tx_drift")
    if sha256_file(paths.live_pyz) != EXPECTED_LIVE_PYZ_SHA256:
        raise GateError("post_preflight_pyz_drift")

    print(f"HOST_ED25519_FINGERPRINT={fp_tokens[1]}")
    print(f"LIVE_RECOVERY_PYZ_SHA256={EXPECTED_LIVE_PYZ_SHA256}")
    print(f"TRANSACTION_A_FILE_SHA256={EXPECTED_TX_A_FILE_SHA256}")
    print(f"LIVE_2026_10_0_LAUNCH_SHA256={measured['live_launch_sha256']}")
    print("TARGET_2026_10_4_PRESENT=false")
    print(f"MEASURED_PREDECESSOR_2026_10_0_BYTES={pred_bytes}")
    print(f"REMOTE_USB_MOUNT={usb_mount}")
    print(f"REMOTE_USB_AVAILABLE_BYTES={usb_avail}")
    print(f"REMOTE_ROOT_AVAILABLE_BYTES={root_avail}")
    print(f"REMOTE_FROZEN_2026_10_4_FOUND={remote_frozen['found']}")
    print(f"REMOTE_FROZEN_2026_10_4_KIND={remote_frozen['kind']}")
    print(f"REMOTE_FROZEN_2026_10_4_PATH={remote_frozen['path']}")
    print(f"REMOTE_USB_TX_A_PREDECESSOR_FALLBACK_PRESENT={str(fallback_present).lower()}")
    print(f"FROZEN_ROOT_CAPACITY_PASS={str(root_avail >= frozen_root_req).lower()}")
    print(f"FROZEN_USB_SEQUENTIAL_REQUIRED_BYTES={frozen_usb_req}")
    print(f"FROZEN_USB_CAPACITY_PASS={str(usb_avail >= frozen_usb_req).lower()}")
    print(f"FALLBACK_ROOT_CAPACITY_PASS={str(root_avail >= fallback_root_req).lower()}")
    print(f"FALLBACK_USB_SEQUENTIAL_REQUIRED_BYTES={fallback_usb_req}")
    print(f"FALLBACK_USB_CAPACITY_PASS={str(usb_avail >= fallback_usb_req).lower()}")
    print("T1_MUTATION=false")
    print("TRANSACTION_B_CREATED=false")
    print("RESULT=R8V13_09_TX_B_READONLY_PREFLIGHT_PASS")
    return 0


def _ssh_exec_self(ssh_target: str) -> int:
    script_bytes = Path(__file__).read_bytes()
    remote_cmd = "/usr/bin/python3 - --remote-preflight"
    command = ("ssh", *_ssh_options(), ssh_target, remote_cmd)
    sys.stdout.flush()
    result = subprocess.run(command, input=script_bytes, check=False, timeout=360)
    return result.returncode


def run_local_driver(repo: Path, extra_search_dirs: list[Path]) -> int:
    ssh_target = os.environ.get(SSH_TARGET_ENV, "").strip()
    if not ssh_target:
        raise GateError(f"ssh_target_required:{SSH_TARGET_ENV}")
    verify_target_manifest(repo)
    print(f"TARGET_MANIFEST_BLOB={EXPECTED_TARGET_MANIFEST_BLOB}")
    print(f"TARGET_IMAGE_REF={EXPECTED_TARGET_REF}")
    print(f"EXPECTED_PREDECESSOR_REF={EXPECTED_PREDECESSOR_REF}")
    print(f"EXPECTED_FROZEN_ARCHIVE_SHA256={EXPECTED_FROZEN_ARCHIVE_SHA256}")

    home = Path.home()
    roots: list[Path] = []
    env_dir = os.environ.get(ARTIFACT_DIR_ENV, "").strip()
    if env_dir:
        roots.append(Path(env_dir))
    roots.extend(extra_search_dirs)
    roots.extend(
        [
            home / "Downloads",
            home / "Desktop",
            home / "Documents",
            Path("/tmp"),
            Path("/private/tmp"),
        ]
    )
    local_frozen = find_frozen_archive_in_roots(roots, max_depth=4)
    print(f"LOCAL_MAC_FROZEN_2026_10_4_FOUND={local_frozen['found']}")
    print(f"LOCAL_MAC_FROZEN_2026_10_4_KIND={local_frozen['kind']}")
    print(f"LOCAL_MAC_FROZEN_2026_10_4_PATH={local_frozen['path']}", flush=True)
    return _ssh_exec_self(ssh_target)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="R8V13-09 strictly read-only fresh transaction B preflight"
    )
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path(__file__).resolve().parents[4]
        if len(Path(__file__).resolve().parents) >= 5
        else Path.cwd(),
    )
    parser.add_argument("--search-dir", type=Path, action="append", default=[])
    parser.add_argument("--remote-preflight", action="store_true")
    parser.add_argument("--config-b64", default="")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.remote_preflight:
            if args.config_b64:
                base64.urlsafe_b64decode(args.config_b64.encode("ascii"))
            return run_remote_preflight()
        return run_local_driver(args.repo, args.search_dir)
    except GateError as error:
        print(f"GATE_STOP={error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
