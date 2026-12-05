"""Build the source-bound migration executor and bridge without changing the frozen candidate."""

import argparse
import subprocess
import tempfile
from pathlib import Path

import n3w_t1_core_updater_ha_recovery_deploy as deploy
import n3w_t1_core_updater_migration as migration
from n3w_t1_core_updater_v2_common import canonical
from verify_exact_candidate import REPO, deterministic_zip, digest, source_binding


def build(source: str, bootstrap: Path, destination: Path) -> None:
    source_binding(source)
    base = bootstrap.read_bytes()
    if digest(base) != migration.BOOTSTRAP_SHA:
        raise ValueError("The independent bootstrap must be the frozen UOTA-05 artifact")
    destination.mkdir()
    # The IPC probe runs under the Manager UID and reads the public executor.
    destination.chmod(0o755)
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        package = root / "package"
        package.mkdir()
        bridge = root / "bridge"
        deploy.build(REPO, source, bridge)
        (package / "bridge.zip").write_bytes(deterministic_zip(bridge))
        (package / "bootstrap.zip").write_bytes(base)
        executor = root / "executor"
        executor.mkdir()
        for name in (*deploy.MODULES, "n3w_t1_core_updater_migration"):
            source_path = f"tools/{name}.py"
            (executor / f"{name}.py").write_bytes(
                subprocess.check_output(("git", "show", f"{source}:{source_path}"), cwd=REPO),
            )
        (executor / "__main__.py").write_bytes(
            b"import sys\n"
            b"\n"
            b"if sys.argv[1:] == ['--probe-updater-ipc']:\n"
            b"    from n3w_t1_core_updater_bootstrap import _read_ipc_status\n"
            b"    _read_ipc_status()\n"
            b"else:\n"
            b"    from n3w_t1_core_updater_migration import main\n"
            b"    raise SystemExit(main())\n",
        )
        executable = deterministic_zip(executor)
        manifest = canonical({
            "schema": migration.PACKAGE_SCHEMA, "source_head": source, "executor_sha256": digest(executable),
            "r2_sha256": migration.R2_SHA, "candidate_source_head": migration.FROZEN_HEAD,
            "candidate_artifact_id": migration.FROZEN_ARTIFACT, "candidate_pyz_sha256": migration.CANDIDATE_SHA,
            "bootstrap_zip_sha256": digest(base), "bridge_version": migration.BRIDGE_VERSION,
            "bridge_zip_sha256": digest((package / "bridge.zip").read_bytes()),
        })
        (package / deploy.MANIFEST).write_bytes(manifest)
        archive = deterministic_zip(package)
        migration.Package(archive, digest(manifest), executable)
        (destination / "migration.pyz").write_bytes(executable)
        (destination / "migration.pyz").chmod(0o644)
        (destination / "migration.zip").write_bytes(archive)
        (destination / deploy.MANIFEST).write_bytes(manifest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source")
    parser.add_argument("bootstrap", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    build(args.source, args.bootstrap, args.destination)
