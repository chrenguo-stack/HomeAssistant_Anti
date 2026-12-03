#!/usr/bin/env python3
"""Verify the S1-06 offline signed bridge and the bound spare T1 without installing."""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import subprocess
import sys
from pathlib import Path


def verify(root: Path, archive: Path) -> dict:
    sys.path.insert(0, str(root))
    import spare_manager_preflight as preflight

    preflight.require(os.geteuid() == 0 and platform.machine() == "aarch64",
                      "root_arm64_required")
    preflight.load_updater()
    from n3w_t1_core_updater_release_contract import (
        check_cached_component_release,
        local_compatibility_sha256,
        release_runtime_sha256,
        trust_key,
    )
    from n3w_t1_core_updater_v2_common import ComponentTarget, sha256_bytes

    binding = json.loads((root / "binding.json").read_bytes())
    target = ComponentTarget.load(root / "target.json")
    trust = root / "trust.json"
    policy = json.loads(trust.read_bytes())
    public_key_sha = sha256_bytes(trust_key(policy["public_key_der_base64"]))
    preflight.require(public_key_sha == binding["public_key_spki_sha256"],
                      "test_signer_fingerprint_mismatch")

    signed = check_cached_component_release(trust, root, archive)
    preflight.require(signed["manifest_sha256"] == binding["manifest_sha256"]
                      and signed["release_id"] == binding["release_id"]
                      and signed["archive_sha256"] == preflight.ARCHIVE_SHA,
                      "signed_candidate_binding_mismatch")
    manifest = json.loads((root / "release.json").read_bytes())
    preflight.require(
        target.component == signed["component"] == manifest["component"] == "manager"
        and target.target_image_ref == preflight.BRIDGE
        and target.target_image_ref == manifest["target"]["components"]["manager"]["image"]
        and target.target_archive_sha256 == signed["archive_sha256"]
        and target.expected_predecessor_image_ref == preflight.EXPECTED["manager"][0]
        and local_compatibility_sha256(root, target) == manifest["compatibility_sha256"],
        "signed_candidate_target_mismatch",
    )
    preflight.require(
        manifest["predecessor_runtime_image_ids"]
        == {name: value[1] for name, value in preflight.EXPECTED.items()},
        "signed_candidate_predecessor_mismatch",
    )
    observed = preflight.inspect_spare(archive)
    preflight.require(observed["baseline_sha256"] == binding["baseline_sha256"],
                      "spare_baseline_changed_since_preflight")
    from n3w_t1_core_updater_ha_recovery_startup import LocalHaPredecessorRuntime

    snapshot = LocalHaPredecessorRuntime().inspect_v2()
    preflight.verify_snapshot(snapshot)
    runtime_sha = release_runtime_sha256(manifest["predecessor"], snapshot)
    preflight.require(runtime_sha == binding["predecessor_runtime_sha256"],
                      "signed_candidate_runtime_scope_mismatch")

    return {
        **observed,
        "status": "SIGNED_RELEASE_VERIFIED",
        "release_id": signed["release_id"],
        "manifest_sha256": signed["manifest_sha256"],
        "test_public_key_spki_sha256": public_key_sha,
        "expires_at_unix": manifest["expires_at_unix"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    try:
        result = verify(Path(__file__).resolve().parent, args.archive)
    except (RuntimeError, OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        reason = str(error)
        if re.fullmatch(r"[A-Za-z0-9_.:-]{1,100}", reason) is None:
            reason = type(error).__name__
        print(json.dumps({"status": "STOP", "reason": reason}, sort_keys=True))
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
