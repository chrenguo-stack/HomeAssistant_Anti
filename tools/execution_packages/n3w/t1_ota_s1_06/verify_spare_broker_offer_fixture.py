#!/usr/bin/env python3
"""Exercise the spare Broker package flow with a temporary laboratory signer."""

from argparse import ArgumentParser
import base64
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch

import build_spare_broker_bundle as bundle
import check_spare_broker_upgrade_baseline as facts
import spare_manager_preflight as preflight
import stage_spare_broker_offer as broker
import stage_spare_manager_final as manager
from test_spare_manager_preflight import snapshot

import n3w_t1_core_updater_broker as engine
import n3w_t1_core_updater_host as host_module
import n3w_t1_core_updater_v2_state as state_module
from n3w_t1_core_updater_product_intent import ProductIntents
from n3w_t1_core_updater_release_contract import TRUST_SCHEMA
from n3w_t1_core_updater_v2 import MultiComponentCoreUpdater
from n3w_t1_core_updater_v2_common import A1_CLASSIFICATION_SHA256, UpgradeBaseline, canonical

parser = ArgumentParser(description=__doc__)
parser.add_argument("--ci-directory", required=True, type=Path)
parser.add_argument("--manager-manifest", required=True, type=Path)
args = parser.parse_args()
manager_manifest = args.manager_manifest
os.umask(0o077)
with tempfile.TemporaryDirectory() as temporary:
    root = Path(temporary)
    key = root / "fixture.pem"
    subprocess.run(["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(key)], check=True)
    public = subprocess.check_output(["openssl", "pkey", "-in", str(key), "-pubout", "-outform", "DER"])
    fingerprint = bundle.digest(public)
    package = root / "package"
    binding = bundle.build(package, key, int(time.time()) + 3600, fingerprint,
                           ci_directory=args.ci_directory, manager_manifest=manager_manifest)
    state = root / "state"
    state.mkdir()
    store = state_module.V2StateStore(state)
    authority = state / "signed-releases"
    (authority / "manager").mkdir(parents=True)
    secrets = {"schema": TRUST_SCHEMA, "base_url": "https://fixture.invalid", "minimum_index_sequence": 2,
               "public_key_der_base64": base64.b64encode(public).decode()}
    accepted = json.loads(manager_manifest.read_bytes())["target"]
    original_files = {
        "manager/archive.tar": b"manager archive unchanged",
        "manager/frontend.json": b"prior offer unchanged",
        "manager-product-approval.json": b"prior approval unchanged",
        "trust.json": canonical(secrets),
        "accepted-release.json": canonical(accepted),
    }
    for name, value in original_files.items():
        (authority / name).write_bytes(value)
    record = {"status": "COMMITTED", "phase": "COMMITTED", "component": "manager", "authorization_consumed": True,
              "transaction_id_sha256": broker.PREDECESSOR_TRANSACTION, "signed_release": {"release_id": broker.PREDECESSOR}}
    observed = snapshot()
    for name, (ref, img) in facts.EXPECTED.items():
        observed["image_bindings"][name] = ref
        observed["runtime"][name].update(image_ref=ref, image_id=img)
    baseline = UpgradeBaseline(
        stack_images=observed["image_bindings"], image_binding_modes=observed["image_binding_modes"],
        platforms=dict.fromkeys(facts.EXPECTED, "linux/arm64"),
        runtime_contract_sha256={name: item["runtime_contract_sha256"] for name, item in observed["runtime"].items()},
        a1_hard_authority={"fixed_config": "fixture"}, a1_classification_sha256=A1_CLASSIFICATION_SHA256,
    )
    def image_id(ref):
        if ref == broker.TARGET:
            return "sha256:df265f1e2b2e3dc35d5eb194e698c598e01c5ebca370da307b34332f9bf0a563"
        assert ref == facts.EXPECTED["broker"][0]
        return facts.EXPECTED["broker"][1]
    host = SimpleNamespace(
        inspect_v2=lambda: observed, root_available_bytes=lambda _: 10**9,
        assert_mutation_safe=lambda name: None, assert_component_upgradeable=lambda name: None,
        image_id=image_id, image_storage_available_bytes=lambda: 10**9,
        verify_image_archive=lambda ref, *args: image_id(ref),
    )
    policy = SimpleNamespace(capture=lambda: {}, validate_pre=lambda *args: None,
                             validate_baseline=lambda *args: None)
    with (
        patch.object(preflight, "load_updater"),
        patch.object(manager, "PUBLIC_KEY_SHA", fingerprint),
        patch.object(broker.subprocess, "check_output", return_value="256 " + preflight.HOST_FINGERPRINT),
        patch.object(state_module, "V2StateStore", return_value=store),
        patch.object(store, "read", return_value=record),
        patch.object(host_module, "LocalHost", return_value=host),
        patch.object(engine, "LocalA1Policy", return_value=policy),
        patch.object(MultiComponentCoreUpdater, "baseline", return_value=baseline.public()),
    ):
        result = broker.check_or_stage(package, publish=False)
        assert result["status"] == "SIGNED_BROKER_RELEASE_VERIFIED" and result["release_id"] == binding["release_id"]
        assert not (authority / "broker").exists()
        print("CHECK: verified signature and original CI archive without publishing")
        archive = package / "broker-arm64.tar"
        archive.rename(package / "correct.tar")
        archive.write_bytes(b"corrupt broker archive")
        try:
            broker.check_or_stage(package, publish=True)
        except RuntimeError as error:
            assert "archive" in str(error)
        else:
            raise AssertionError("accepted corrupt archive")
        assert not (authority / "broker").exists()
        (package / "correct.tar").replace(archive)
        print("CORRUPTION: stopped without publishing")
        with patch.object(ProductIntents, "_next", return_value=None):
            try:
                broker.check_or_stage(package, publish=True)
            except RuntimeError as error:
                assert str(error) == "broker_offer_not_ready"
            else:
                raise AssertionError("published without discoverable offer")
        assert not (authority / "broker").exists()
        assert all((authority / name).read_bytes() == raw for name, raw in original_files.items())
        print("ROLLBACK: restored release authority after a failed publication check")
        result = broker.check_or_stage(package, publish=True)
        assert result["status"] == "READY_FOR_HA_UPGRADE"
        panel = ProductIntents(store).panel()["offers"]["broker"]
        assert panel["offer_id"] == result["offer_id"] and panel["next_action"] == "UPGRADE"
        assert all((authority / name).read_bytes() == raw for name, raw in original_files.items())
        assert not ProductIntents(store).pending()
        assert broker.check_or_stage(package, publish=True) == result
        assert len(list(state.glob(".s1-06-broker-*"))) == 1
        print("PUBLISH: exact offer appears through normal ProductIntents panel; retry idempotent")
