#!/usr/bin/env python3
"""Exercise the spare Broker package flow with a temporary laboratory signer."""

from argparse import ArgumentParser
from hashlib import sha256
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
    secrets = {"schema": TRUST_SCHEMA, "base_url": broker.LAB_ORIGIN, "minimum_index_sequence": 2,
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
    real_check_output = subprocess.check_output

    def check_output(argv, *args, **kwargs):
        if argv[0] == "/usr/bin/ssh-keygen":
            return "256 " + preflight.HOST_FINGERPRINT
        return real_check_output(argv, *args, **kwargs)

    with (
        patch.object(preflight, "load_updater"),
        patch.object(manager, "PUBLIC_KEY_SHA", fingerprint),
        patch.object(broker.subprocess, "check_output", side_effect=check_output),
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

        old_offer = ProductIntents(store)._offer("broker")
        old_key = old_offer.key
        old_transaction = "b" * 64
        product = ProductIntents(store)
        journal = product._journal()
        journal["offers"][old_key] = {
            "digest": old_offer.digest, "action": "UPGRADE", "state": "ROLLED_BACK",
            "transaction": old_transaction,
        }
        product._write(journal)
        old_record = {
            "transaction_id_sha256": old_transaction, "status": "ROLLED_BACK", "phase": "B10B_ROLLED_BACK",
            "rollback_step": "COMPLETED", "authorization_consumed": True, "recovery_required": False,
            "signed_release": {
                "release_id": old_offer.pin.release_id, "manifest_sha256": old_offer.pin.manifest_sha256,
                "index_sha256": old_offer.pin.index_sha256, "index_sequence": old_offer.pin.index_sequence,
            },
        }
        manager_index = authority / "manager/index.json"
        manager_index.write_bytes(canonical({"sequence": 2}))
        root_baseline = {
            "status": "BROKER_PREFLIGHT_PASS", "accepted_release_id": broker.PREDECESSOR,
            "accepted_runtime_sha256": broker.PREDECESSOR_RUNTIME,
            "recovery_pyz_sha256": broker.RETEST_RECOVERY_SHA, "trusted_signer_sha256": fingerprint,
            "active_transaction": False, "pending_product_intent": False,
            "minimum_index_sequence": 2, "highest_observed_index_sequence": 3,
            "running": observed["runtime"], "baseline_sha256": sha256(canonical(baseline.public())).hexdigest(),
        }
        retest_package = root / "retest-package"
        old_frontend = (authority / "broker/frontend.json").read_bytes()
        with (
            patch.object(bundle, "PUBLIC_KEY_SHA", fingerprint),
            patch.object(broker, "OLD_OFFER", old_offer.offer_id),
            patch.object(broker, "OLD_TRANSACTION", old_transaction),
            patch.object(broker, "OLD_RELEASE", old_offer.pin.release_id),
            patch.object(broker, "OLD_MANIFEST", old_offer.pin.manifest_sha256),
            patch.object(store, "require_idle", return_value={"broker": old_record}),
        ):
            new_binding = bundle.build(retest_package, key, int(time.time()) + 3600, fingerprint,
                                       ci_directory=args.ci_directory, manager_manifest=manager_manifest,
                                       baseline=root_baseline)
            assert new_binding["index_sequence"] == old_offer.pin.index_sequence + 1
            assert new_binding["release_id"] != old_offer.pin.release_id
            checked = broker.check_or_stage(retest_package, publish=False, retest=True)
            assert checked["status"] == "SIGNED_BROKER_RELEASE_VERIFIED"
            assert product._journal() == journal
            assert (authority / "broker/frontend.json").read_bytes() == old_frontend
            with patch.object(ProductIntents, "_next", return_value=None):
                try:
                    broker.check_or_stage(retest_package, publish=True, retest=True)
                except RuntimeError as error:
                    assert str(error) == "broker_offer_not_ready"
                else:
                    raise AssertionError("retest published without a ready offer")
            assert (authority / "broker/frontend.json").read_bytes() == old_frontend
            published = broker.check_or_stage(retest_package, publish=True, retest=True)
            assert published["status"] == "READY_FOR_HA_UPGRADE" and published["offer_id"] != old_offer.offer_id
            assert product._journal() == journal
            assert product._offer("broker").pin.release_id == new_binding["release_id"]
            assert broker.check_or_stage(retest_package, publish=True, retest=True) == published
            backups = [path for path in state.glob(".s1-06-broker-*/signed-releases/broker/frontend.json")
                       if path.read_bytes() == old_frontend]
            assert len(backups) == 1
            bundle.zip_package(retest_package, root / "retest.zip")
            manager.exchange_directories(backups[0].parents[1], authority)
            temporary_package = root / "temporary-package"
            bundle.prepare(temporary_package, int(time.time()) + 3600, ci_directory=args.ci_directory,
                           manager_manifest=manager_manifest, baseline=root_baseline)
            temporary_binding = bundle.sign_temporary_package(temporary_package)
            assert temporary_binding["temporary_signer_sha256"] != fingerprint
            assert broker.check_or_stage(temporary_package, publish=False, retest=True)["status"] == (
                "SIGNED_BROKER_RELEASE_VERIFIED"
            )
            trust_path = authority / "trust.json"
            assert trust_path.read_bytes() == original_files["trust.json"]
            with patch.object(ProductIntents, "_next", return_value=None):
                try:
                    broker.check_or_stage(temporary_package, publish=True, retest=True)
                except RuntimeError as error:
                    assert str(error) == "broker_offer_not_ready"
                else:
                    raise AssertionError("published temporary trust without a ready offer")
            assert trust_path.read_bytes() == original_files["trust.json"]
            lab = broker.check_or_stage(temporary_package, publish=True, retest=True)
            assert lab["status"] == "READY_FOR_HA_UPGRADE" and lab == broker.check_or_stage(
                temporary_package, publish=True, retest=True
            )
            previous = state / lab["prior_trust_backup"] / "signed-releases/trust.json"
            assert previous.read_bytes() == original_files["trust.json"] != trust_path.read_bytes()
            assert product._journal() == journal
            scoped_key = f"broker:{lab['offer_id']}"
            lab_journal = product._journal()
            lab_journal["active"] = scoped_key
            lab_journal["offers"][scoped_key] = {
                "digest": product._offer("broker").digest, "action": "UPGRADE", "state": "RUNNING",
                "transaction": "c" * 64,
            }
            product._write(lab_journal)
            try:
                broker.restore_lab_trust(temporary_package, lab["offer_id"])
            except RuntimeError as error:
                assert str(error) == "product_intent_pending"
            else:
                raise AssertionError("restored trust while the retest was running")
            assert trust_path.read_bytes() != original_files["trust.json"]
            lab_journal["active"] = None
            lab_journal["offers"][scoped_key]["state"] = "COMMITTED"
            product._write(lab_journal)
            with patch("verify_spare_manager_one_click.inspect_broker_upgrade", return_value={"status": "COMMITTED"}):
                restored = broker.restore_lab_trust(temporary_package, lab["offer_id"])
                assert restored["status"] == "ORIGINAL_TEST_TRUST_RESTORED"
                assert broker.restore_lab_trust(temporary_package, lab["offer_id"]) == restored
            assert trust_path.read_bytes() == original_files["trust.json"]
            assert product._journal() == lab_journal
            bundle.zip_package(temporary_package, root / "temporary.zip")
        print("RETEST: exact ZIP, newer signed offer, preserved consumed history and prior cache, idempotent publication")
        print("TEMPORARY TRUST: read-only check, atomic publish and failure reversion, running-state refusal, verified restore")
