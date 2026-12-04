from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = (
    REPO
    / "tools/execution_packages/n3w/t1_ota_r8v13_10/N3W_T1_R8V13_10_KF158_PYZ_REPLACEMENT_20261126.py"
)


def _load_module():
    spec = importlib.util.spec_from_file_location("kf158_pyz_replace", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_kf158_pyz_replacement_builds_deterministic_delta_and_only_changes_pyz(
    tmp_path: Path,
) -> None:
    mod = _load_module()
    pyz_path, non_pyz = mod.build_and_verify_candidate_delta(REPO, tmp_path)
    assert pyz_path.is_file()
    assert pyz_path.stat().st_size == mod.EXPECTED_NEW_PYZ_SIZE
    assert mod.sha256_file(pyz_path) == mod.EXPECTED_NEW_PYZ_SHA256
    assert len(non_pyz) == 10


def test_kf158_pyz_replacement_refuses_replace_without_explicit_approval(
    monkeypatch,
) -> None:
    mod = _load_module()
    monkeypatch.delenv(mod.APPROVAL_ENV, raising=False)
    monkeypatch.setenv(mod.SSH_TARGET_ENV, "root@example.invalid")
    with pytest.raises(mod.GateError, match="explicit_approval_required"):
        mod.run_local_driver("replace", REPO)


def test_kf158_pyz_replacement_refuses_unauthorized_repo_origin(
    monkeypatch,
) -> None:
    mod = _load_module()

    class _Res:
        stdout = b"https://github.com/chrenguo-stack/HomeAssistant.git\n"

    monkeypatch.setattr(mod, "run_cmd", lambda *args, **kwargs: _Res())
    with pytest.raises(mod.GateError, match="unauthorized_repository_origin"):
        mod.require_authorized_repo(REPO)
