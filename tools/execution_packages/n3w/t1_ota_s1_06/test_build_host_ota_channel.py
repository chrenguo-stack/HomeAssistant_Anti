import base64
import hashlib
import json
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

from n3w_t1_core_updater_release_contract import (
    CHECKER_CAPABILITIES,
    CHECKER_VERSION,
    SignedMetadata,
    verify_component_release,
)

PACKAGE = Path(__file__).resolve().parent
SCRIPT = PACKAGE / "build_host_ota_channel.py"
OPENSSL = "/usr/bin/openssl"


def test_offline_publication_builds_exact_files_and_fails_closed(tmp_path):
    root = tmp_path
    fixture = root / "fixture"
    fixture.mkdir()
    with zipfile.ZipFile(PACKAGE / "N3W-T1-Broker-2.1.2-retest-seq4-compressed.zip") as archive:
        for name in ("release.json", "compatibility.json", "target.json", "broker-arm64.tar"):
            with archive.open(name) as entry, (fixture / name).open("wb") as output:
                shutil.copyfileobj(entry, output)
    key = root / "fixture-key.pem"
    subprocess.run([OPENSSL, "genpkey", "-algorithm", "ED25519", "-out", str(key)], check=True)
    key.chmod(0o600)
    public = subprocess.check_output([OPENSSL, "pkey", "-in", str(key), "-pubout", "-outform", "DER"])
    fingerprint = hashlib.sha256(public).hexdigest()
    trust = root / "trust.json"
    trust.write_text(json.dumps({
        "schema": "gh.n3w-t1-ota-release-trust/1",
        "base_url": "https://ota.hahub.top/host/s1-06-test",
        "minimum_index_sequence": 1,
        "public_key_der_base64": base64.b64encode(public).decode(),
    }))
    candidate = root / "candidate"
    candidate.mkdir()
    for name in ("compatibility.json", "target.json"):
        shutil.copyfile(fixture / name, candidate / name)
    release = json.loads((fixture / "release.json").read_bytes())
    release["expires_at_unix"] = int(time.time()) + 3600
    (candidate / "release.json").write_text(json.dumps(release) + "\n")
    output = root / "public"
    image = fixture / "broker-arm64.tar"
    command = [
        sys.executable, str(SCRIPT), "--trust-policy", str(trust), "--signer-sha256", fingerprint,
        "--private-key", str(key), "--candidate", str(candidate), "--image-tar", str(image),
        "--sequence", "5", "--highest-observed", "4", "--output", str(output),
    ]

    def expect_rejection(expected, **args):
        call = [*command]
        for flag, value in args.items():
            call[call.index("--" + flag.replace("_", "-")) + 1] = str(value)
        result = subprocess.run(call, check=False, capture_output=True, text=True)
        assert result.returncode == 1 and expected in result.stderr, result.stderr
        assert not output.exists(), output

    expect_rejection("host_ota_publish_sequence_not_new", sequence=4)
    expect_rejection("host_ota_enrollment_fingerprint_mismatch", signer_sha256="0" * 64)
    wrong_key = root / "wrong-key.pem"
    subprocess.run([OPENSSL, "genpkey", "-algorithm", "ED25519", "-out", str(wrong_key)], check=True)
    wrong_key.chmod(0o600)
    expect_rejection("signed_release_signature_invalid", private_key=wrong_key)
    wrong_archive = root / "wrong.tar"
    wrong_archive.write_bytes(b"mismatch")
    expect_rejection("signed_release_archive_length_mismatch", image_tar=wrong_archive)
    compatibility_file = candidate / "compatibility.json"
    compatibility = compatibility_file.read_bytes()
    review = json.loads(compatibility)
    review["canonical_payload_sha256"] = "0" * 64
    compatibility_file.write_text(json.dumps(review))
    expect_rejection("signed_release_compatibility_unverified")
    compatibility_file.write_bytes(compatibility)
    result = subprocess.run(command, check=True, capture_output=True, text=True)
    receipt = json.loads(result.stdout)
    assert receipt["status"] == "HOST_OTA_CHANNEL_SIGNED" and receipt["index_sequence"] == 5
    generated_index = (output / "index.json").read_bytes()
    pinned_path = json.loads(generated_index)["entries"][0]["release_path"]
    assert (output / pinned_path).read_bytes() == (candidate / "release.json").read_bytes()
    signed = SignedMetadata(
        generated_index, (output / "index.json.sig").read_bytes(),
        (output / pinned_path).read_bytes(), (output / (pinned_path + ".sig")).read_bytes(),
    )
    assert len(signed.index_signature) == len(signed.manifest_signature) == 64
    validated_release = verify_component_release(
        signed, key=public, minimum_sequence=5,
        updater_version=CHECKER_VERSION, updater_capabilities=CHECKER_CAPABILITIES,
    )
    with (output / validated_release.archive_path).open("rb") as archive:
        validated_release.verify_archive(archive)
    assert len([f for f in output.rglob("*") if f.is_file()]) == 6
    existing = sorted(output.rglob("*"))
    assert subprocess.run(command, check=False, capture_output=True).returncode == 1
    assert sorted(output.rglob("*")) == existing
