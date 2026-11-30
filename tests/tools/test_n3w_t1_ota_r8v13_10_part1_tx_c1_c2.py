from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = (
    REPO
    / "tools/execution_packages/n3w/t1_ota_r8v13_10/N3W_T1_R8V13_10_PART1_TX_C1_C2_DYNAMIC_USB_CAPACITY_20261126.py"
)


def _load_module():
    spec = importlib.util.spec_from_file_location("r8v13_10_part1", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_part1_builds_exact_2026_10_0_approved_manifest() -> None:
    mod = _load_module()
    raw, digest = mod.build_approved_manifest_bytes(REPO)
    assert len(raw) > 100
    assert len(digest) == 64
    assert b'"release_identity":"homeassistant-r8-v13-2026.10.0-r8v13-10"' in raw
    assert b'"target_archive_size_bytes":2448553472' in raw


def test_part1_refuses_without_explicit_approval(monkeypatch) -> None:
    mod = _load_module()
    monkeypatch.delenv(mod.APPROVAL_ENV, raising=False)
    monkeypatch.setenv(mod.SSH_TARGET_ENV, "root@example.invalid")
    with pytest.raises(mod.GateError, match="explicit_approval_required"):
        mod.run_local_driver(REPO)


def test_part1_refuses_unauthorized_repo_origin(monkeypatch) -> None:
    mod = _load_module()

    class _Res:
        stdout = b"https://github.com/chrenguo-stack/HomeAssistant.git\n"

    monkeypatch.setattr(mod, "run_cmd", lambda *args, **kwargs: _Res())
    with pytest.raises(mod.GateError, match="unauthorized_repository_origin"):
        mod.require_authorized_repo(REPO)
