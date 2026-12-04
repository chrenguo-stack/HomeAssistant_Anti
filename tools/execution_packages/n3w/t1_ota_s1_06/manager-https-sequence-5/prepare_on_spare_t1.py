"""Register the sequence-5 lab channel and observe the spare T1's native preparation."""

import fcntl
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import time


UPDATER = Path("/opt/n3w-t1-core-updater/ha-recovery.pyz")
UPDATER_SHA = "5be82d4e9868fbcfc7ef63c991c06152c43ae6e227b4ce9dc036d25f3e756c28"
HOST_KEY = "SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE"
BASE_URL = "https://ota.hahub.top/host/s1-06-test"
PUBLIC_KEY = "MCowBQYDK2VwAyEAbp1Q1ON9aqbndrL4U4Tp941haH7qeJXRqXAEKDhzfwg="
OLD_SIGNER = "587590500cfcc04f16ba8e72b02fdcbd225a8af6cfbe3fbfb07555d3f08d4352"
PREDECESSOR = "5b045ecae6f783a6b7d5271d03bd1796e008fe6beb5653668ab90e0958887457"
RUNTIME_SHA = "f9c774ac3dabdb81712e4ef777940c8048fa86fffacf567eaa25b2444d8cece2"
INDEX_SHA = "2bfd12ee85f7e361516c80ac9dfbce7b6fda4becdeff2080c636847ba1436a85"
MANIFEST_SHA = "8fa38363cc0f905af9b9c3dbc5ffd21950ded55b8d8839cbe18696d454db6d19"
RELEASE_ID = "9368976c0ff9692e63859f365d2bde3782c29700e03f1b295bbda6b6aff2e29d"
EXPIRY = 1796439154
SEQUENCE = 5
APPROVAL = "manager-product-approval.json"
TRUST = "trust.json"
BACKUP = "s1-06-manager-https-seq5-predecessor"
TARGET = {
    "schema": "gh.n3w-t1-core-updater-target/2",
    "component": "manager",
    "mutation_profile": "IMAGE_ONLY_V1",
    "expected_predecessor_image_ref": "local/greenhouse-manager:fresh-592bdeb15b49",
    "target_image_ref": "local/greenhouse-manager:fresh-051ee767a901",
    "target_platform": "linux/arm64",
    "target_archive_sha256": "a1f74c7c21bec398fa63493182d61321f1548381d803fc7d3884a641fd7e24d8",
    "artifact_identity": {
        "artifact_id": 15733014507,
        "artifact_name": "n3w-t1-manager-ota-candidate-051ee767a901b52131386470ed8d5fa96a82d2f7",
        "artifact_digest_sha256": "5929b89197feb402961d092ddaa15b57fb8dedb65171be4715a0716a71d49a15",
    },
    "compatibility_evidence": {
        "schema": "gh.n3w-t1-core-updater-compatibility/1",
        "mutation_profile": "IMAGE_ONLY_V1",
        "peer_contracts_compatible": True,
        "persistent_schema_compatible": True,
        "review_evidence_sha256": "41ef4e0bc4deb74269148e44298768da5720357489ebf452c5cb5c15ad610eef",
    },
    "rollback_compatible": True,
    "a1_classification_sha256": "e664ced300ea2bb743b116550b7a3e22237e7f556f54400a060eef30671d30e7",
}


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def verify_device():
    require(os.geteuid() == 0, "root_required")
    observed = subprocess.check_output([
        "ssh-keygen", "-lf", "/etc/ssh/ssh_host_ed25519_key.pub", "-E", "sha256",
    ], text=True, timeout=10).split()[1]
    require(observed == HOST_KEY, "spare_t1_identity_mismatch")
    mode = UPDATER.lstat()
    require(stat.S_ISREG(mode.st_mode) and mode.st_uid == 0 and not mode.st_mode & 0o022,
            "recovery_package_permissions")
    require(sha256(UPDATER.read_bytes()).hexdigest() == UPDATER_SHA, "recovery_package_mismatch")
    for unit in ("n3w-t1-ha-ota-ipc.socket", "n3w-t1-ha-recovery-retry.timer"):
        require(subprocess.run(["systemctl", "is-active", "--quiet", unit], timeout=10).returncode == 0,
                f"inactive_unit:{unit}")
    sys.path.insert(0, str(UPDATER))


def write_private(path, data):
    from n3w_t1_core_updater_product_intent import _sync_directory

    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".s1-06-", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            temporary.replace(path)
            _sync_directory(path.parent)
        finally:
            temporary.unlink(missing_ok=True)


def highest_observed_sequence(store, records):
    from n3w_t1_core_updater_ha_ipc import SIGNED_INDEX_STATE, read_signed_index
    from n3w_t1_core_updater_release_contract import INDEX_LIMIT, INDEX_SCHEMA, _read_local_file

    authority = store.root / "signed-releases"
    sequences = [record["signed_release"]["index_sequence"] for record in records.values()
                 if record and record.get("signed_release")]
    for component in ("manager", "broker"):
        index = json.loads(_read_local_file(authority / component / "index.json", INDEX_LIMIT, protected=True))
        require(index["schema"] == INDEX_SCHEMA, f"cached_index_schema:{component}")
        sequences.append(index["sequence"])
    ha_index = store.root / SIGNED_INDEX_STATE
    if ha_index.exists() or ha_index.is_symlink():
        sequences.append(read_signed_index(ha_index)["sequence"])
    require(all(type(value) is int and value > 0 for value in sequences), "invalid_index_sequence")
    return max(sequences)


def install_approval(store, product, host, trust, release, target):
    from n3w_t1_core_updater_product_intent import APPROVAL_SCHEMA, _sync_directory
    from n3w_t1_core_updater_release_contract import (
        _read_local_file, read_accepted_release, release_runtime_sha256, require_private_release_directory, trust_key,
    )
    from n3w_t1_core_updater_v2 import MultiComponentCoreUpdater
    from n3w_t1_core_updater_v2_common import canonical

    root = store.root / "signed-releases"
    backup = store.root / BACKUP
    for path in (store.root, root):
        require_private_release_directory(path)

    worker = os.open(store.root / ".product-intent-worker", os.O_CREAT | os.O_RDONLY | os.O_NOFOLLOW, 0o600)
    try:
        mode = os.fstat(worker)
        require(stat.S_ISREG(mode.st_mode) and mode.st_uid == os.geteuid() and stat.S_IMODE(mode.st_mode) == 0o600,
                "product_worker_lock_invalid")
        fcntl.flock(worker, fcntl.LOCK_EX)
        with store.lock():
            records, active = store.read_transaction_snapshot()
            require(active is None and not product.pending(), "ota_busy")
            accepted = read_accepted_release(root)
            require(accepted["release_id"] == PREDECESSOR, "accepted_predecessor_mismatch")
            snapshot = host.inspect_v2()
            require(release_runtime_sha256(accepted, snapshot) == RUNTIME_SHA, "runtime_predecessor_mismatch")
            host.require_manager_recovery_guard()
            host.assert_component_upgradeable("manager")
            baseline = MultiComponentCoreUpdater(host, store).baseline()
            approval = canonical({
                "schema": APPROVAL_SCHEMA, "manifest_sha256": MANIFEST_SHA,
                "expires_at_unix": release.expires_at_unix, "target": target.public(), "baseline": baseline,
            })
            names = (TRUST, APPROVAL)
            desired = {TRUST: trust, APPROVAL: approval}
            current = {name: _read_local_file(root / name, 16384, protected=True) for name in names}
            already_backed_up = backup.exists() or backup.is_symlink()
            previous = current
            if already_backed_up:
                require_private_release_directory(backup)
                previous = {name: _read_local_file(backup / name, 16384, protected=True) for name in names}
            prior_policy = json.loads(previous[TRUST])
            require(sha256(trust_key(prior_policy["public_key_der_base64"])).hexdigest() == OLD_SIGNER
                    and prior_policy["minimum_index_sequence"] == 1, "original_signer_or_policy_mismatch")
            require(current == previous or (already_backed_up and current[TRUST] == trust
                    and current[APPROVAL] in (previous[APPROVAL], approval)), "authority_state_drift")
            if current == desired:
                return backup

            require(highest_observed_sequence(store, records) == 4, "index_high_water_drift")
            require(not (root / "manager/release.json").exists() or
                    sha256(_read_local_file(root / "manager/release.json", 131072, protected=True)).hexdigest()
                    != MANIFEST_SHA, "candidate_already_present_before_approval")
            require(f"manager:{sha256(approval).hexdigest()}" not in product._journal()["offers"],
                    "approval_already_used")
            if not already_backed_up:
                with tempfile.TemporaryDirectory(dir=store.root, prefix=".s1-06-backup-") as temporary:
                    staged_backup = Path(temporary)
                    for name in names:
                        write_private(staged_backup / name, previous[name])
                    staged_backup.rename(backup)
                _sync_directory(store.root)
            try:
                for name in names:
                    write_private(root / name, desired[name])
                require(all(_read_local_file(root / name, 16384, protected=True) == desired[name]
                            for name in names), "authority_readback_failed")
            except BaseException:
                for name in reversed(names):
                    write_private(root / name, previous[name])
                raise
    finally:
        os.close(worker)
    return backup


def main():
    os.umask(0o077)
    verify_device()
    from n3w_t1_core_updater_host import LocalHost
    from n3w_t1_core_updater_product_intent import ProductIntents
    from n3w_t1_core_updater_release_contract import TRUST_SCHEMA, _open_local_file
    from n3w_t1_core_updater_signed_release import fetch_component_release
    from n3w_t1_core_updater_v2_common import ComponentTarget, canonical
    from n3w_t1_core_updater_v2_state import V2StateStore

    require(EXPIRY > time.time(), "signed_channel_expired")
    target = ComponentTarget.from_document(TARGET)
    trust = canonical({"schema": TRUST_SCHEMA, "base_url": BASE_URL,
                       "minimum_index_sequence": SEQUENCE, "public_key_der_base64": PUBLIC_KEY})
    with tempfile.TemporaryDirectory(prefix="n3w-s1-06-seq5-") as folder:
        trust_preview = Path(folder).resolve(strict=True) / TRUST
        trust_preview.write_bytes(trust)
        release, _, _, _, review_data = fetch_component_release(trust_preview, "manager", MANIFEST_SHA)
    review = json.loads(review_data)
    require((release.pin.index_sequence, release.pin.index_sha256, release.pin.release_id,
             release.predecessor_id, release.predecessor_runtime_sha256, release.expires_at_unix) ==
            (SEQUENCE, INDEX_SHA, RELEASE_ID, PREDECESSOR, RUNTIME_SHA, EXPIRY), "https_release_binding_mismatch")
    require(release.target_image == target.target_image_ref and release.platform == target.target_platform
            and release.archive_sha256 == target.target_archive_sha256
            and sha256(canonical(review["payload"])).hexdigest() == release.compatibility_sha256
            == target.compatibility_evidence["review_evidence_sha256"], "https_target_binding_mismatch")
    store, host = V2StateStore(), LocalHost()
    product = ProductIntents(store)
    backup = install_approval(store, product, host, trust, release, target)
    print(f"HTTPS_APPROVAL_ACTIVE backup={backup}", flush=True)
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        panel = product.panel()["offers"].get("manager")
        if panel and panel["release_id"] == RELEASE_ID and panel["next_action"] == "UPGRADE":
            offer = product._offer("manager")
            require(offer.pin == release.pin and offer.target.public() == target.public(), "prepared_offer_mismatch")
            with _open_local_file(offer.directory / "archive.tar", protected=True) as stream:
                require(file_digest(stream, "sha256").hexdigest() == release.archive_sha256, "prepared_tar_mismatch")
            print(f"HTTPS_AUTO_PREPARE=READY target={panel['target_tag']} sequence={offer.pin.index_sequence} "
                  f"offer={offer.offer_id} archive_sha256={release.archive_sha256} next=UPGRADE")
            return 0
        time.sleep(4)
    print("HTTPS_AUTO_PREPARE=PENDING")
    return 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (RuntimeError, OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        raise SystemExit(f"STOP: {error}") from None
