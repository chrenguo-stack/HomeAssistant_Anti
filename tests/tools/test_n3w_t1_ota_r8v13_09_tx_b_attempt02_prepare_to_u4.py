from __future__ import annotations

import ast
import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT_PATH = (
    REPO
    / "tools/execution_packages/n3w/t1_ota_r8v13_09"
    / "N3W_T1_R8V13_09_TX_B_ATTEMPT02_PREPARE_TO_U4_20261126.py"
)


def _load_module():
    spec = importlib.util.spec_from_file_location("r8v13_09_tx_b_a2_prepare", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_tx_b_attempt02_prepare_script_is_python39_compatible() -> None:
    source = SCRIPT_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            for kw in node.keywords:
                assert kw.arg != "slots"


def test_tx_b_attempt02_prepare_requires_explicit_approval(monkeypatch, tmp_path: Path) -> None:
    mod = _load_module()
    monkeypatch.delenv(mod.APPROVAL_ENV, raising=False)
    monkeypatch.setenv(mod.SSH_TARGET_ENV, "root@192.0.2.1")
    with pytest.raises(mod.GateError, match="explicit_approval_required"):
        mod.run_local_driver(REPO, tmp_path / "missing.zip")


def test_tx_b_attempt02_manifest_passes_real_product_candidate_admission() -> None:
    tools_dir = str(REPO / "tools")
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    from n3w_t1_core_updater_ha_ipc import candidate_admission

    mod = _load_module()
    raw, digest = mod.build_approved_manifest_bytes(REPO)
    assert len(digest) == 64
    admission = candidate_admission(
        raw,
        {
            "image_ref": mod.EXPECTED_PREDECESSOR_REF,
            "image_id": mod.EXPECTED_PREDECESSOR_ID,
            "platform": "linux/arm64",
        },
    )
    assert admission.release_identity == mod.RELEASE_IDENTITY
    assert admission.current_image_ref == mod.EXPECTED_PREDECESSOR_REF
    assert admission.target_image_ref == mod.EXPECTED_TARGET_REF
    assert admission.target_archive_sha256 == mod.EXPECTED_FROZEN_ARCHIVE_SHA256
    assert admission.target_archive_size == mod.EXPECTED_FROZEN_ARCHIVE_SIZE


def test_tx_b_attempt02_wait_until_u4_handles_timer_takeover(tmp_path: Path) -> None:
    mod = _load_module()
    tx_file = tmp_path / "tx.json"
    tx_id = "f" * 64
    tx_file.write_text(
        json.dumps({"transaction_id_sha256": tx_id, "status": "ACTIVE", "phase": "U4_READY_TO_INSTALL"}),
        encoding="utf-8",
    )
    doc = mod._wait_until_u4(tx_file, tx_id, timeout_seconds=5, poll_interval=0.01)
    assert doc["phase"] == "U4_READY_TO_INSTALL"

    tx_file.write_text(
        json.dumps(
            {
                "transaction_id_sha256": tx_id,
                "status": "ACTIVE",
                "phase": "U3_TARGET_DOWNLOADING_VERIFYING",
                "failure_code": "ha_usb_target_space_insufficient",
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(mod.GateError, match="tx_b2_prepare_stopped:ACTIVE:U3_TARGET_DOWNLOADING_VERIFYING"):
        mod._wait_until_u4(tx_file, tx_id, timeout_seconds=5, poll_interval=0.01)
