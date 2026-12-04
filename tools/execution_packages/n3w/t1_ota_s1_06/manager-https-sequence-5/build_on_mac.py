#!/usr/bin/env python3
"""Verify the exact ARM64 artifact and sign the scoped S1-06 HTTPS candidate."""

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile


PACKAGE = Path(__file__).resolve().parent
SOURCE_TOOLS = PACKAGE.parents[3]
SOURCE_HEAD = "051ee767a901b52131386470ed8d5fa96a82d2f7"
ZIP_SHA256 = "5929b89197feb402961d092ddaa15b57fb8dedb65171be4715a0716a71d49a15"
RECOVERY_MANIFEST_SHA256 = "bbf8a3b85b4866147acf5584a7a5bb53c628e2054db6bb4d4d3f8c8d73f1d711"
TARGET_IMAGE_ID = "sha256:044590a75c8e307aae23af8ed8c5fa7b33f1e3ce32550a9f566dc4fa80007d83"
SIGNER_SHA256 = "a81ab2c446f9fd160c090f97e3c08af88e85e25d8302d29351c978facdfbb425"
BASE_URL = "https://ota.hahub.top/host/s1-06-test"
HIGHEST_OBSERVED = 4
SEQUENCE = 5
VALID_SECONDS = 24 * 60 * 60


def file_sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verified_tar(archive, manifest, directory):
    if file_sha256(archive) != ZIP_SHA256:
        raise ValueError("ZIP_SHA256_MISMATCH: download the original GitHub artifact 15733014507")

    manager = manifest["target"]["components"][manifest["component"]]
    tar = directory / "manager-arm64.tar"
    with zipfile.ZipFile(archive) as bundle:
        binding = json.loads(bundle.read("binding.json"))
        recovery = bundle.read("recovery/manifest.json")
        expected = {
            "schema": "gh.n3w-t1-manager-ota-verification/1",
            "source_head": SOURCE_HEAD,
            "manager": {
                "image": manager["image"],
                "image_id": TARGET_IMAGE_ID,
                "platform": manager["platform"],
                "tar_sha256": manifest["archive"]["sha256"],
                "tar_size_bytes": manifest["archive"]["size_bytes"],
            },
            "recovery_manifest_sha256": RECOVERY_MANIFEST_SHA256,
            "test_only": True,
            "signed_release_included": False,
        }
        if (
            binding != expected
            or hashlib.sha256(recovery).hexdigest() != RECOVERY_MANIFEST_SHA256
            or json.loads(recovery)["source_head"] != SOURCE_HEAD
        ):
            raise ValueError("ARTIFACT_BINDING_MISMATCH")
        with bundle.open(tar.name) as source, tar.open("xb") as destination:
            shutil.copyfileobj(source, destination)
    if tar.stat().st_size != manifest["archive"]["size_bytes"] or file_sha256(tar) != manifest["archive"]["sha256"]:
        raise ValueError("MANAGER_TAR_MISMATCH")
    print("MANAGER_ZIP_MANIFEST_TAR=OK", flush=True)
    return tar


def isolated_builder(directory, openssl):
    tools = directory / "tools"
    tools.mkdir()
    for source in SOURCE_TOOLS.glob("*.py"):
        shutil.copyfile(source, tools / source.name)
    builder = tools / "build_host_ota_channel.py"
    shutil.copyfile(PACKAGE.parent / builder.name, builder)
    literal = '"/usr/bin/openssl"'
    for path in (builder, tools / "n3w_t1_core_updater_release_contract.py"):
        source = path.read_text(encoding="utf-8")
        if source.count(literal) != 1:
            raise ValueError(f"Unexpected OpenSSL call in {path.name}")
        path.write_text(source.replace(literal, repr(str(openssl))), encoding="utf-8")
    return builder


def build(args):
    if args.output.exists() or args.output.is_symlink():
        raise ValueError(f"Output directory already exists: {args.output}")
    openssl = args.openssl.resolve(strict=True)
    version = subprocess.check_output([openssl, "version"], text=True)
    if not version.startswith("OpenSSL 3."):
        raise ValueError("OpenSSL 3 is required")

    key = (args.signer / "signer-public.der").read_bytes()
    if hashlib.sha256(key).hexdigest() != SIGNER_SHA256:
        raise ValueError("SIGNER_PUBLIC_KEY_FINGERPRINT_MISMATCH")
    print(f"SIGNER_PUBLIC_KEY=OK sha256={SIGNER_SHA256}", flush=True)
    manifest = json.loads((PACKAGE / "release.draft.json").read_bytes())

    with tempfile.TemporaryDirectory(prefix="n3w-s1-06-mac-signer-") as temporary:
        # macOS can provide TMPDIR through the /var symlink.
        stage = Path(temporary).resolve(strict=True)
        tar = verified_tar(args.artifact, manifest, stage)
        candidate = stage / "candidate"
        candidate.mkdir()
        manifest["expires_at_unix"] = int(time.time()) + VALID_SECONDS
        (candidate / "release.json").write_text(
            json.dumps(manifest, sort_keys=True, separators=(",", ":")), encoding="utf-8",
        )
        for name in ("target.json", "compatibility.json"):
            shutil.copyfile(PACKAGE / name, candidate / name)
        trust = stage / "trust.json"
        trust.write_text(json.dumps({
            "schema": "gh.n3w-t1-ota-release-trust/1",
            "base_url": BASE_URL,
            "minimum_index_sequence": SEQUENCE,
            "public_key_der_base64": base64.b64encode(key).decode("ascii"),
        }), encoding="utf-8")
        builder = isolated_builder(stage, openssl)
        subprocess.run([
            sys.executable, "-EB", str(builder),
            "--trust-policy", str(trust), "--signer-sha256", SIGNER_SHA256,
            "--private-key", str(args.signer / "signer.pem"), "--candidate", str(candidate),
            "--image-tar", str(tar), "--sequence", str(SEQUENCE),
            "--highest-observed", str(HIGHEST_OBSERVED), "--output", str(args.output),
        ], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact", type=Path, required=True)
    parser.add_argument("--signer", type=Path, required=True)
    parser.add_argument("--openssl", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        build(args)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, subprocess.CalledProcessError) as error:
        print(f"STOP: {error}", file=sys.stderr)
        return 1
    print(f"CHANNEL_DIR={args.output.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
