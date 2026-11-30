from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

from n3w_t1_core_updater_v2_common import A1_CLASSIFICATION_SHA256, ComponentTarget

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = (
    REPO_ROOT
    / "tools/execution_packages/n3w/t1_broker_ota_bota08"
    / "N3W_T1_BROKER_OTA_BOTA08_BATCH2_ROLLBACK_AND_CAPACITY_20261127.py"
)


def _load_module():
    spec = importlib.util.spec_from_file_location(
        "n3w_t1_broker_ota_bota08_batch2", SCRIPT_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_build_rollback_test_target_passes_component_target_validation() -> None:
    mod = _load_module()
    target = mod._build_rollback_test_target(
        tar_sha256="a" * 64,
        target_cls=ComponentTarget,
        a1_sha=A1_CLASSIFICATION_SHA256,
    )
    assert target.component == "broker"
    assert target.expected_predecessor_image_ref == "local/n3w-mosquitto:2.1.4-5d96ab48"
    assert target.target_image_ref == "local/n3w-mosquitto:2.1.2-3184566d"
    assert target.target_platform == "linux/arm64"


def test_require_authorized_repo_and_confirmation_fail_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    mod = _load_module()
    monkeypatch.setattr(
        mod,
        "run_cmd",
        lambda argv, **kw: subprocess.CompletedProcess(
            argv, 0, stdout=b"https://github.com/chrenguo-stack/HomeAssistant.git\n", stderr=b""
        ),
    )
    with pytest.raises(mod.GateError, match="unauthorized_repository_origin"):
        mod.require_authorized_repo(tmp_path)

    with pytest.raises(mod.GateError, match="confirmation_invalid"):
        mod.run_remote_batch2(
            auth_prefix=mod.DEFAULT_AUTH_PREFIX,
            confirmation="WRONG",
            require_root=False,
        )
    with pytest.raises(mod.GateError, match="authorization_prefix_invalid"):
        mod.run_remote_batch2(
            auth_prefix="BAD",
            confirmation=mod.REQUIRED_CONFIRMATION,
            require_root=False,
        )
