#!/usr/bin/env python3
"""Install the exact recovery fix for the spare T1's blocked Broker rollback."""

import hashlib
import json
import os
from pathlib import Path
import platform
import shlex
import stat
import subprocess
import sys
import tempfile

UPDATER = Path("/opt/n3w-t1-core-updater/ha-recovery.pyz")
PREDECESSOR_SHA = "8de14e2e5a63ce382dfa340e6c3d2196e36a16a64604a50a05dd6301aa50eb99"
PATCH_SHA = "5be82d4e9868fbcfc7ef63c991c06152c43ae6e227b4ce9dc036d25f3e756c28"
TRANSACTION = "7763780392ab709cc4e8de912ca22193c4dfee428a61226f00f7fc5d1784990f"
HOST = "SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE"
SIGNED_RELEASE = "bd68bbf0d165d5f995d019d66448a19a6d1b03f7c85c8d581a2ccc82d6468075"
ACCEPTED_RELEASE = "e7099fd45db5e7cb646ecf454dc1a572517ccea7c26fcb2326984675a8b9d775"
BROKER = "local/n3w-mosquitto:2.1.4-5d96ab48"
BROKER_ID = "sha256:77c0c69f40d3e57b7f4d964188e4fa8b280af80a7894fbdb3cfeb4b5e7f5657b"
RETRY_UNIT = "n3w-t1-ha-recovery-retry.service"
CONFIRMATION = "S1_06_RESTORE_SPARE_BROKER_PEER_SERVICES"


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_durable(path, contents, mode):
    with path.open("xb") as stream:
        stream.write(contents)
        os.fchmod(stream.fileno(), mode)
        stream.flush()
        os.fsync(stream.fileno())


def install(store, host, patch, original):
    from n3w_t1_core_updater_common import SERVICES_UNIT
    from n3w_t1_core_updater_release_contract import read_accepted_release

    with store.lock():
        record = store.require_idle(allow_active="broker")["broker"]
        require(record is not None and record["transaction_id_sha256"] == TRANSACTION
                and record["status"] == "RECOVERING" and record["phase"] == "B9_ROLLING_BACK"
                and record["rollback_step"] == "VERIFYING_PREDECESSOR"
                and record["authorization_consumed"] and record["recovery_required"]
                and record["signed_release"]["release_id"] == SIGNED_RELEASE
                and record["predecessor_image"] == BROKER and record["predecessor_image_id"] == BROKER_ID
                and record["predecessor_health"] == {"verdict": "PROVEN_FAIL",
                                                     "reason": "broker_predecessor_stopped_after_start"}
                and record["broker_data_restore"]["step"] == "CLEANED"
                and record["predecessor_start_boot"] == host.broker_recovery_boot_identity(),
                "bound_rollback_checkpoint_not_current")
        require(read_accepted_release(store.root / "signed-releases")["release_id"] == ACCEPTED_RELEASE,
                "accepted_release_changed")
        host.require_manager_recovery_guard()
        host.require_broker_recovery_dispatch()
        runtime = host.observe_state_v2()
        service_result = subprocess.check_output(
            ("systemctl", "show", "--property=Result", "--value", SERVICES_UNIT), timeout=10,
        )
        require(runtime["application_state"] == "stopped" and service_result.strip() == b"exec-condition"
                and runtime["image_bindings"] == {
                    "broker": BROKER,
                    **{name: peer["image_ref"] for name, peer in record["pre_peer_runtime"].items()},
                }, "unexpected_application_start_state")
        host.broker_continuity({"image_ref": BROKER, "image_id": BROKER_ID})
        require(UPDATER.read_bytes() == original, "installed_recovery_changed_during_check")
        backup = Path(tempfile.mkdtemp(prefix="s1-06-broker-gate-predecessor-", dir=store.root))
        write_durable(backup / UPDATER.name, original, 0o600)
        sync_dir(backup)
        sync_dir(store.root)
        with tempfile.TemporaryDirectory(prefix=".s1-06-broker-recovery-", dir=UPDATER.parent) as delivery:
            candidate = Path(delivery) / UPDATER.name
            write_durable(candidate, patch, stat.S_IMODE(UPDATER.lstat().st_mode))
            result = subprocess.run([sys.executable, "-I", str(candidate), "--manager-recovery-capability"],
                                    check=True, capture_output=True, timeout=10)
            require(result.stdout.strip(), "patched_recovery_capability_unavailable")
            candidate.replace(UPDATER)
            sync_dir(UPDATER.parent)
    return backup


def status(store, host):
    from n3w_t1_core_updater_release_contract import read_accepted_release

    record = store.read_broker_guard()
    require(record is not None and record["transaction_id_sha256"] == TRANSACTION,
            "broker_transaction_changed")
    result = {name: record.get(name) for name in (
        "status", "phase", "rollback_step", "predecessor_health", "transaction_id_sha256",
    )}
    observed = host.observe_state_v2()
    result["application_state"] = observed["application_state"]
    result["health_state"] = observed["health_state"]
    result["homeassistant_http_status"] = host._homeassistant_http_status(allow_unavailable=True)
    result["accepted_release_id"] = read_accepted_release(store.root / "signed-releases")["release_id"]
    if observed["snapshot"] is not None:
        snapshot = observed["snapshot"]
        result["mqtt_authenticated"] = snapshot["mqtt_authenticated"]
        result["running"] = {name: {"image_ref": item["image_ref"], "image_id": item["image_id"]}
                             for name, item in snapshot["runtime"].items()}
    return result


def main():
    os.umask(0o077)
    require(os.geteuid() == 0 and platform.machine() == "aarch64", "root_arm64_required")
    require(sys.argv[1:] in (["--status"], ["--confirm", CONFIRMATION]), "confirmation_required")
    identity = subprocess.check_output(
        ["ssh-keygen", "-lf", "/etc/ssh/ssh_host_ed25519_key.pub", "-E", "sha256"],
        text=True, timeout=10,
    ).split()[1]
    require(identity == HOST, "spare_t1_identity_mismatch")
    info = UPDATER.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_mode & 0o022 == 0,
            "installed_recovery_file_insecure")
    original = UPDATER.read_bytes()
    current_sha = sha(original)
    require(current_sha in {PREDECESSOR_SHA, PATCH_SHA}, "installed_recovery_hash_unexpected")
    sys.path.insert(0, str(UPDATER))
    from n3w_t1_core_updater_host import LocalHost
    from n3w_t1_core_updater_v2_state import V2StateStore

    store, host = V2StateStore(), LocalHost()
    if sys.argv[1] == "--status":
        result = status(store, host)
    else:
        patch = Path(__file__).with_name(UPDATER.name).read_bytes()
        require(sha(patch) == PATCH_SHA, "patch_digest_mismatch")
        result = {"status": "RECOVERY_PATCH_ALREADY_INSTALLED", "recovery_sha256": PATCH_SHA}
        if current_sha == PREDECESSOR_SHA:
            backup = install(store, host, patch, original)
            result.update(status="RECOVERY_PATCH_INSTALLED", backup=str(backup))
        result["status_command"] = "python3 -I " + shlex.quote(str(Path(__file__).resolve())) + " --status"
        try:
            retry = subprocess.run(["systemctl", "start", "--no-block", RETRY_UNIT],
                                   check=False, capture_output=True, timeout=10)
            result["retry_requested"] = retry.returncode == 0
        except (OSError, subprocess.SubprocessError):
            result["retry_requested"] = False
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as error:
        from re import fullmatch
        reason = str(error)
        if not fullmatch(r"[a-zA-Z0-9_.:-]{1,120}", reason):
            reason = type(error).__name__
        print(json.dumps({"status": "STOP", "reason": reason}))
        raise SystemExit(1)
