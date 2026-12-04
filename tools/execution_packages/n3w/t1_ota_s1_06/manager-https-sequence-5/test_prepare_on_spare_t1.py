from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import n3w_t1_core_updater_release_contract as release_contract
from n3w_t1_core_updater_product_intent import ProductIntents
from n3w_t1_core_updater_v2 import MultiComponentCoreUpdater
from n3w_t1_core_updater_v2_common import ComponentTarget, canonical
from n3w_t1_core_updater_v2_state import V2StateStore
import prepare_on_spare_t1 as prepare


def test_protected_authority_backup_restore_and_retry(tmp_path, monkeypatch):
    root = tmp_path.resolve() / "state"
    root.mkdir(mode=0o700)
    authority = root / "signed-releases"
    authority.mkdir(mode=0o700)
    store = V2StateStore(root)
    product = ProductIntents(store)
    old_trust = canonical({"public_key_der_base64": prepare.PUBLIC_KEY, "minimum_index_sequence": 1})
    old_approval = b"previous approval\n"
    new_trust = canonical({"public_key_der_base64": prepare.PUBLIC_KEY, "minimum_index_sequence": 5})
    prepare.write_private(authority / prepare.TRUST, old_trust)
    prepare.write_private(authority / prepare.APPROVAL, old_approval)

    monkeypatch.setattr(prepare, "OLD_SIGNER", sha256(release_contract.trust_key(prepare.PUBLIC_KEY)).hexdigest())
    monkeypatch.setattr(prepare, "highest_observed_sequence", lambda *args: 4)
    monkeypatch.setattr(release_contract, "read_accepted_release", lambda path: {"release_id": prepare.PREDECESSOR})
    monkeypatch.setattr(release_contract, "release_runtime_sha256", lambda *args: prepare.RUNTIME_SHA)
    monkeypatch.setattr(MultiComponentCoreUpdater, "baseline", lambda updater: {"fixture": "baseline"})
    host = SimpleNamespace(inspect_v2=lambda: {}, require_manager_recovery_guard=lambda: None,
                           assert_component_upgradeable=lambda component: None)
    release = SimpleNamespace(expires_at_unix=prepare.EXPIRY)
    target = ComponentTarget.from_document(prepare.TARGET)
    assert target.public() == json.loads(Path(__file__).with_name("target.json").read_bytes())

    write_private = prepare.write_private

    def fail_first_approval(path, data):
        if path == authority / prepare.APPROVAL and data != old_approval:
            raise OSError("injected approval write failure")
        write_private(path, data)

    monkeypatch.setattr(prepare, "write_private", fail_first_approval)
    with pytest.raises(OSError, match="injected approval write failure"):
        prepare.install_approval(store, product, host, new_trust, release, target)
    assert (authority / prepare.TRUST).read_bytes() == old_trust
    assert (authority / prepare.APPROVAL).read_bytes() == old_approval

    monkeypatch.setattr(prepare, "write_private", write_private)
    backup = prepare.install_approval(store, product, host, new_trust, release, target)
    assert (backup / prepare.TRUST).read_bytes() == old_trust
    assert (backup / prepare.APPROVAL).read_bytes() == old_approval
    assert (authority / prepare.TRUST).read_bytes() == new_trust
    approval, _ = product._approval("manager")
    assert approval["manifest_sha256"] == prepare.MANIFEST_SHA
    assert approval["target"] == target.public()
    assert not product.pending()
    assert prepare.install_approval(store, product, host, new_trust, release, target) == backup
