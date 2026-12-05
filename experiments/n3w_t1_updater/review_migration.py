"""Independently read back the migration, exact source blobs and frozen UOTA-05 artifact."""

import argparse
import hashlib
import io
import json
import subprocess
import tempfile
import zipfile
from pathlib import Path

FROZEN = "80e45af247bf260c2bd54e51acb7689a93d7bdeb"
FROZEN_TREE = "10c01f2a890de26def8cee35bc26430c8458384d"
FROZEN_ARCHIVE = "1871eaf5b1ea3a52d2ecf2e85a4210b812ed6759f5a42dfc58e9d17a94c431ce"
FROZEN_RECEIPT = "3ff36406e366795fc319c049674014f0ca7c199894236e69811806d75618702e"
FROZEN_PYZ = "3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05"
FROZEN_BOOTSTRAP = "83a469085a263adbba3f178932e3ade4fbafd26609f7b9ccf8aabb77fee9a9c2"
R2 = "5be82d4e9868fbcfc7ef63c991c06152c43ae6e227b4ce9dc036d25f3e756c28"
PYZ = "ha-recovery.pyz"
MANIFEST = "manifest.json"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def archive(data):
    with zipfile.ZipFile(io.BytesIO(data)) as zipped:
        names = zipped.namelist()
        assert len(set(names)) == len(names)
        assert all(item.filename == item.orig_filename and "/" not in item.filename for item in zipped.infolist())
        assert zipped.testzip() is None
        return {name: zipped.read(name) for name in names}


def manifest(files, schema, source):
    raw = files[MANIFEST]
    assert json.loads(raw) == {
        "schema": schema, "source_head": source, "files": {name: sha(data) for name, data in files.items() if name != MANIFEST},
    }
    return sha(raw)


def git(*args):
    return subprocess.check_output(("git", *args))


def review(source, artifacts, original, receipt, r2):
    assert git("rev-parse", "HEAD").decode().strip() == source
    assert git("rev-parse", f"{FROZEN}^{{tree}}").decode().strip() == FROZEN_TREE
    raw_frozen = original.read_bytes()
    raw_receipt = receipt.read_bytes()
    assert len(raw_frozen) == 211214 and sha(raw_frozen) == FROZEN_ARCHIVE
    assert len(raw_receipt) == 2093 and sha(raw_receipt) == FROZEN_RECEIPT
    frozen = archive(raw_frozen)
    assert set(frozen) == {"binding.json", "bootstrap.zip", "recovery.zip"}
    binding = json.loads(frozen["binding.json"])
    assert binding == {
        "source_head": FROZEN, "source_tree": FROZEN_TREE, "bootstrap_zip_sha256": FROZEN_BOOTSTRAP,
        "recovery_zip_sha256": sha(frozen["recovery.zip"]),
    }
    frozen_files = archive(frozen["recovery.zip"])
    manifest(frozen_files, "gh.n3w-t1-ha-recovery-install/1", FROZEN)
    assert sha(frozen_files[PYZ]) == FROZEN_PYZ
    signed = archive(raw_receipt)
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        for name, raw in signed.items():
            (root / name).write_bytes(raw)
        subprocess.run(
            ("openssl", "pkeyutl", "-verify", "-pubin", "-keyform", "DER", "-inkey",
             str(root / "lab-updater-public-key.der"), "-sigfile", str(root / "lab-manifest.sig"),
             "-rawin", "-in", str(root / "lab-manifest.json")),
            check=True, stdout=subprocess.DEVNULL,
        )
    authorization = json.loads(signed["lab-manifest.json"])
    assert authorization["source_head"] == FROZEN
    assert authorization["artifact_id"] == 15860198124
    assert authorization["updater_pyz_sha256"] == FROZEN_PYZ
    assert authorization["artifact_digest_sha256"] == sha(frozen["recovery.zip"])

    migration_raw = (artifacts / "migration.zip").read_bytes()
    migration = archive(migration_raw)
    assert migration.keys() == {"bridge.zip", "bootstrap.zip", MANIFEST}
    assert migration[MANIFEST] == (artifacts / MANIFEST).read_bytes()
    assert migration["bootstrap.zip"] == frozen["bootstrap.zip"]
    assert sha(migration["bootstrap.zip"]) == FROZEN_BOOTSTRAP
    bootstrap = archive(migration["bootstrap.zip"])
    assert bootstrap.keys() == {PYZ, MANIFEST, "n3w-t1-updater-recovery.service", "n3w-t1-updater-recovery.timer"}
    bootstrap_manifest = manifest(bootstrap, "gh.n3w-t1-updater-bootstrap-install/1", FROZEN)
    bridge = archive(migration["bridge.zip"])
    bridge_manifest = manifest(bridge, "gh.n3w-t1-ha-recovery-install/1", source)
    executor = (artifacts / "migration.pyz").read_bytes()
    assert json.loads(migration[MANIFEST]) == {
        "schema": "gh.n3w-t1-updater-first-migration-package/1", "source_head": source, "executor_sha256": sha(executor),
        "r2_sha256": R2, "candidate_source_head": FROZEN, "candidate_artifact_id": 15860198124,
        "candidate_pyz_sha256": FROZEN_PYZ, "bootstrap_zip_sha256": FROZEN_BOOTSTRAP,
        "bridge_version": "0.1.0", "bridge_zip_sha256": sha(migration["bridge.zip"]),
    }
    assert len(bridge) == len(frozen_files) == 14 and bridge.keys() == frozen_files.keys()
    assert sha((r2 / PYZ).read_bytes()) == R2
    for name in bridge.keys() - {PYZ, MANIFEST}:
        assert bridge[name] == frozen_files[name] == (r2 / name).read_bytes(), name
    bridge_code = archive(bridge[PYZ])
    candidate_code = archive(frozen_files[PYZ])
    assert bridge_code.keys() == candidate_code.keys()
    assert {name for name, raw in bridge_code.items() if raw != candidate_code[name]} == {
        "n3w_t1_core_updater_v2_state.py",
    }
    executor_code = archive(executor)
    assert executor_code.keys() == bridge_code.keys() | {"n3w_t1_core_updater_migration.py"}
    assert executor_code.pop("__main__.py") == (
        b"import sys\n"
        b"\n"
        b"if sys.argv[1:] == ['--probe-updater-ipc']:\n"
        b"    from n3w_t1_core_updater_bootstrap import _read_ipc_status\n"
        b"    _read_ipc_status()\n"
        b"else:\n"
        b"    from n3w_t1_core_updater_migration import main\n"
        b"    raise SystemExit(main())\n"
    )
    for name, raw in executor_code.items():
        assert raw == git("show", f"{source}:tools/{name}"), name
        if name in bridge_code:
            assert raw == bridge_code[name], name
    result = {
        "source_head": source, "source_tree": git("rev-parse", "HEAD^{tree}").decode().strip(),
        "migration_zip_sha256": sha(migration_raw), "migration_manifest_sha256": sha(migration[MANIFEST]),
        "executor_sha256": sha(executor), "bridge_zip_sha256": sha(migration["bridge.zip"]),
        "bridge_manifest_sha256": bridge_manifest, "bridge_pyz_sha256": sha(bridge[PYZ]),
        "bootstrap_zip_sha256": FROZEN_BOOTSTRAP, "bootstrap_manifest_sha256": bootstrap_manifest,
        "launcher_sha256": sha(bootstrap[PYZ]), "original_frozen_zip_sha256": FROZEN_ARCHIVE,
        "candidate_pyz_sha256": FROZEN_PYZ, "r2_pyz_sha256": R2, "matched_legacy_files": 12, "result": "PASS",
    }
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source")
    for name in ("artifacts", "original", "receipt", "r2"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    review(args.source, args.artifacts, args.original, args.receipt, args.r2)
