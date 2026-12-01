from __future__ import annotations

import base64
import copy
import io
import json
import socket
import subprocess
import sys
import tarfile
from dataclasses import replace
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from n3w_t1_core_stack_release import canonical, canonical_sha256, make_release, release_material
from n3w_t1_core_updater import main
from n3w_t1_core_updater_release_contract import (
    CHECKER_CAPABILITIES, CHECKER_VERSION, INDEX_SCHEMA, RELEASE_SCHEMA, TRUST_SCHEMA,
    InstallAuthorization, InstallFacts, SignedMetadata, recheck_component_install, verify_component_release,
)
from n3w_t1_core_updater_v2_common import UpdaterV2Error, sha256_bytes

EXPIRY = 2147483647


@pytest.fixture
def signer(tmp_path):
    pem = tmp_path / "fixture.pem"
    payload = tmp_path / "payload"
    openssl = "/usr/bin/openssl"
    subprocess.run((openssl, "genpkey", "-algorithm", "ED25519", "-out", str(pem)), check=True)
    key = subprocess.check_output((openssl, "pkey", "-in", str(pem), "-pubout", "-outform", "DER"))

    def sign(raw):
        payload.write_bytes(raw)
        return subprocess.check_output((openssl, "pkeyutl", "-sign", "-rawin", "-inkey", str(pem), "-in", str(payload)))

    return key, sign


def image_archive(tag, architecture="arm64"):
    layer = b"synthetic immutable layer"
    config = canonical({
        "architecture": architecture, "os": "linux", "config": {},
        "rootfs": {"type": "layers", "diff_ids": ["sha256:" + sha256_bytes(layer)]},
    })
    config_name = sha256_bytes(config) + ".json"
    manifest = canonical([{"Config": config_name, "Layers": ["layer.tar"], "RepoTags": [tag]}])
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w") as archive:
        for name, data in ((config_name, config), ("layer.tar", layer), ("manifest.json", manifest)):
            member = tarfile.TarInfo(name)
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))
    return stream.getvalue()


def make_manifest(component="manager", *, archive_tag=None, architecture="arm64"):
    original = json.loads((ROOT / "infra/n3w-t1/releases/1.0.0/release.json").read_bytes())
    material = release_material(original)
    material["runtime_contract"]["image_binding_modes"][component] = "dynamic"
    previous = make_release(material)
    target = release_material(previous)
    target["stack_version"] = "1.0.1"
    target["components"][component]["image"] += "-fixture"
    tag = target["components"][component]["image"]
    payload = image_archive(archive_tag or tag, architecture)
    target["components"][component]["identity"] = {"kind": "tar_sha256", "sha256": sha256_bytes(payload)}
    runtime_ids = {
        name: "sha256:" + str(number) * 64 for number, name in enumerate(previous["components"], 1)
    }
    manifest = {
        "schema": RELEASE_SCHEMA, "component": component, "expires_at_unix": EXPIRY,
        "predecessor": previous, "predecessor_runtime_image_ids": runtime_ids,
        "target": make_release(target), "compatibility_sha256": sha256_bytes(b"local compatibility"),
        "archive": {
            "path": "fixture/image.tar", "size_bytes": len(payload), "sha256": sha256_bytes(payload),
            "platform": "linux/arm64",
        },
        "minimum_updater_version": CHECKER_VERSION,
        "required_updater_capabilities": sorted(CHECKER_CAPABILITIES),
    }
    return manifest, payload


def signed_metadata(manifest, signer, *, index_edit=None, raw_edit=None, other_components=()):
    key, sign = signer
    raw = canonical(manifest)
    if raw_edit is not None:
        raw = raw_edit(raw)
    entry = {
        "component": manifest["component"], "release_id": manifest["target"]["release_id"],
        "release_path": "fixture/release.json", "release_sha256": sha256_bytes(raw),
    }
    index = {"schema": INDEX_SCHEMA, "sequence": 5, "expires_at_unix": EXPIRY, "entries": [entry]}
    for component in other_components:
        other, _ = make_manifest(component)
        index["entries"].append({
            "component": component, "release_id": other["target"]["release_id"],
            "release_path": f"{component}/release.json", "release_sha256": sha256_bytes(canonical(other)),
        })
    if index_edit is not None:
        index_edit(index)
    index_raw = canonical(index)
    return SignedMetadata(index_raw, sign(index_raw), raw, sign(raw)), {
        "key": key, "minimum_sequence": 5, "updater_version": CHECKER_VERSION,
        "updater_capabilities": CHECKER_CAPABILITIES,
    }


def observed_stack(manifest):
    before = manifest["predecessor"]
    return {
        "release_id": before["release_id"], "runtime_contract": copy.deepcopy(before["runtime_contract"]),
        "components": {
            name: {
                "reference": component["image"], "platform": component["platform"],
                "runtime_id": manifest["predecessor_runtime_image_ids"][name],
            }
            for name, component in before["components"].items()
        },
    }


def local_facts(release, manifest):
    intent = sha256_bytes(b"fixture intent")
    return InstallFacts(
        transaction_id="fixture-tx", intent_sha256=intent, prepared_release=release.pin,
        predecessor_runtime_sha256=canonical_sha256(observed_stack(manifest)),
        compatibility_sha256=sha256_bytes(b"local compatibility"),
        authorization=InstallAuthorization("fixture-tx", release.pin, intent, EXPIRY, False),
        recovery_ready=True, capacity_ready=True,
    )


@pytest.mark.parametrize("component", ("manager", "broker", "homeassistant"))
def test_component_install_rechecks_cached_materials_offline(component, signer, monkeypatch):
    manifest, payload = make_manifest(component)
    metadata, policy = signed_metadata(
        manifest, signer, other_components=set(("manager", "broker", "homeassistant")) - {component},
    )
    prepared = verify_component_release(metadata, **policy)
    facts = local_facts(prepared, manifest)

    def forbidden(*args, **kwargs):
        pytest.fail("offline install attempted a network connection")

    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    archive = io.BytesIO(payload)
    assert recheck_component_install(metadata, facts, archive, **policy) == prepared
    assert prepared.component == component
    assert archive.tell() == 0


@pytest.mark.parametrize(("fault", "reason"), [
    ("index_signature", "signature_invalid"),
    ("manifest_signature", "signature_invalid"),
    ("foreign_key", "signature_invalid"),
    ("unsupported_key_encoding", "trust_key_invalid"),
    ("index_digest", "index_manifest_binding_mismatch"),
    ("index_release_id", "stack_scope_mismatch"),
    ("index_component", "stack_scope_mismatch"),
    ("index_duplicate", "index_entries_invalid"),
    ("stale_sequence", "index_sequence_too_old"),
    ("expired_index", "signed_release_expired"),
    ("expired_manifest", "signed_release_expired"),
    ("unsafe_path", "signed_release_path_invalid"),
    ("duplicate_fields", "signed_release_json_invalid"),
    ("extra_field", "signed_release_document_invalid"),
    ("zero", "stack_contract_invalid"),
    ("contract_only", "stack_scope_mismatch"),
    ("contract_and_component", "stack_scope_mismatch"),
    ("multiple_components", "stack_scope_mismatch"),
    ("same_tag", "target_reference_conflict"),
    ("wrong_platform", "archive_binding_mismatch"),
    ("wrong_archive", "archive_binding_mismatch"),
    ("bad_size", "archive_binding_mismatch"),
    ("missing_peer_id", "predecessor_image_ids_invalid"),
    ("newer_updater", "updater_version_insufficient"),
    ("unsupported_capability", "updater_capabilities_unsupported"),
])
def test_signed_release_rejects_invalid_contract(fault, reason, signer):
    manifest, _ = make_manifest()
    if fault in {"zero", "contract_only", "contract_and_component", "multiple_components", "same_tag"}:
        target = release_material(manifest["target"])
        if fault in {"zero", "contract_only"}:
            target["components"] = copy.deepcopy(manifest["predecessor"]["components"])
        if fault in {"contract_only", "contract_and_component"}:
            target["runtime_contract"]["live_compose_path"] += ".other"
        if fault == "multiple_components":
            target["components"]["broker"]["image"] += "-second"
        if fault == "same_tag":
            target["components"]["manager"]["image"] = manifest["predecessor"]["components"]["manager"]["image"]
        manifest["target"] = make_release(target)
    elif fault == "expired_manifest":
        manifest["expires_at_unix"] = 1
    elif fault == "extra_field":
        manifest["command"] = "fixture"
    elif fault == "wrong_platform":
        manifest["archive"]["platform"] = "linux/amd64"
    elif fault == "wrong_archive":
        manifest["archive"]["sha256"] = "b" * 64
    elif fault == "bad_size":
        manifest["archive"]["size_bytes"] = True
    elif fault == "missing_peer_id":
        del manifest["predecessor_runtime_image_ids"]["broker"]
    elif fault == "newer_updater":
        manifest["minimum_updater_version"] = "9.0.0"
    elif fault == "unsupported_capability":
        manifest["required_updater_capabilities"].append("UNSUPPORTED")

    def edit_index(index):
        entry = index["entries"][0]
        if fault == "index_digest":
            entry["release_sha256"] = "f" * 64
        elif fault == "index_release_id":
            entry["release_id"] = "f" * 64
        elif fault == "index_component":
            entry["component"] = "broker"
        elif fault == "index_duplicate":
            index["entries"].append(entry.copy())
        elif fault == "stale_sequence":
            index["sequence"] -= 1
        elif fault == "expired_index":
            index["expires_at_unix"] = 1
        elif fault == "unsafe_path":
            entry["release_path"] = "../not-allowed.json"

    def edit_raw(raw):
        if fault == "duplicate_fields":
            return raw.replace(b'"component":"manager"', b'"component":"broker","component":"manager"', 1)
        return raw

    metadata, policy = signed_metadata(manifest, signer, index_edit=edit_index, raw_edit=edit_raw)
    if fault == "index_signature":
        metadata = replace(metadata, index_signature=metadata.manifest_signature)
    elif fault == "manifest_signature":
        metadata = replace(metadata, manifest_signature=metadata.index_signature)
    elif fault == "foreign_key":
        policy["key"] = policy["key"][:-32] + b"\x00" * 32
    elif fault == "unsupported_key_encoding":
        policy["key"] = policy["key"][-32:]
    with pytest.raises(UpdaterV2Error, match=reason):
        verify_component_release(metadata, **policy)


@pytest.mark.parametrize(("fault", "reason"), [
    ("metadata_changed", "signature_invalid"),
    ("metadata_missing", "metadata_size_invalid"),
    ("prepared_pin_changed", "prepared_pin_mismatch"),
    ("predecessor", "predecessor_drift"),
    ("peer", "predecessor_drift"),
    ("contract", "predecessor_drift"),
    ("compatibility", "compatibility_unverified"),
    ("missing_authorization", "authorization_invalid"),
    ("wrong_transaction", "authorization_invalid"),
    ("wrong_release", "authorization_invalid"),
    ("wrong_intent", "authorization_invalid"),
    ("consumed", "authorization_invalid"),
    ("expired", "authorization_invalid"),
    ("recovery", "recovery_unverified"),
    ("capacity", "capacity_insufficient"),
    ("size", "archive_length_mismatch"),
    ("digest", "archive_digest_mismatch"),
    ("target_tag", "archive_identity_invalid"),
    ("artifact_platform", "archive_identity_invalid"),
])
def test_install_rejects_before_admitting(fault, reason, signer):
    manifest, payload = make_manifest(
        archive_tag="local/greenhouse-manager:other" if fault == "target_tag" else None,
        architecture="amd64" if fault == "artifact_platform" else "arm64",
    )
    metadata, policy = signed_metadata(manifest, signer)
    release = verify_component_release(metadata, **policy)
    facts = local_facts(release, manifest)
    if fault == "metadata_changed":
        metadata = replace(metadata, manifest=metadata.manifest + b" ")
    elif fault == "metadata_missing":
        metadata = replace(metadata, manifest=b"")
    elif fault == "prepared_pin_changed":
        facts = replace(facts, prepared_release=replace(release.pin, index_sha256="a" * 64))
    elif fault in {"predecessor", "peer", "contract"}:
        observed = observed_stack(manifest)
        if fault == "contract":
            observed["runtime_contract"]["live_compose_path"] += ".other"
        else:
            name = "manager" if fault == "predecessor" else "broker"
            observed["components"][name]["runtime_id"] = "sha256:" + "a" * 64
        facts = replace(facts, predecessor_runtime_sha256=canonical_sha256(observed))
    elif fault == "compatibility":
        facts = replace(facts, compatibility_sha256="a" * 64)
    elif fault == "missing_authorization":
        facts = replace(facts, authorization=None)
    elif fault in {"wrong_transaction", "wrong_release", "wrong_intent", "consumed", "expired"}:
        value = {
            "wrong_transaction": {"transaction_id": "different"},
            "wrong_release": {"release": replace(release.pin, index_sequence=1)},
            "wrong_intent": {"intent_sha256": "a" * 64},
            "consumed": {"consumed": True},
            "expired": {"expires_at_unix": 1},
        }[fault]
        facts = replace(facts, authorization=replace(facts.authorization, **value))
    elif fault == "recovery":
        facts = replace(facts, recovery_ready=False)
    elif fault == "capacity":
        facts = replace(facts, capacity_ready=False)
    elif fault == "size":
        payload += b" "
    elif fault == "digest":
        payload = b" " + payload[1:]
    with pytest.raises(UpdaterV2Error, match=reason):
        recheck_component_install(metadata, facts, io.BytesIO(payload), **policy)


def test_updater_cli_verifies_local_cache_without_constructing_host(signer, tmp_path, capsys, monkeypatch):
    manifest, payload = make_manifest("broker")
    metadata, policy = signed_metadata(manifest, signer)
    trust = tmp_path / "trust.json"
    trust.write_bytes(canonical({
        "schema": TRUST_SCHEMA, "base_url": "https://releases.example.test/ota",
        "minimum_index_sequence": policy["minimum_sequence"],
        "public_key_der_base64": base64.b64encode(signer[0]).decode(),
    }))
    local = {
        "index.json": metadata.index, "index.json.sig": metadata.index_signature,
        "release.json": metadata.manifest, "release.json.sig": metadata.manifest_signature, "image.tar": payload,
    }
    for filename, contents in local.items():
        (tmp_path / filename).write_bytes(contents)
    monkeypatch.setattr("n3w_t1_core_updater.LocalHost", lambda: pytest.fail("host access in read-only checker"))
    args = [
        "check-component-release", "--trust-policy", str(trust), "--cache-directory", str(tmp_path),
        "--image-tar", str(tmp_path / "image.tar"),
    ]
    assert main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "CACHED_COMPONENT_RELEASE_VERIFIED"
    assert result["component"] == "broker"
    assert result["archive_sha256"] == sha256_bytes(payload)
    (tmp_path / "index.json.sig").unlink()
    assert main(args) == 1
    assert json.loads(capsys.readouterr().out)["reason"] == "signed_release_local_input_unavailable"
