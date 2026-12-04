from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

from n3w_t1_core_updater_broker_state import B3, B5, B7, B9, B10A, B10B
from n3w_t1_core_updater_v2_common import A1_CLASSIFICATION_SHA256, ComponentTarget

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = (
    REPO_ROOT
    / "tools/execution_packages/n3w/t1_broker_ota_bota08"
    / "N3W_T1_BROKER_OTA_BOTA08_BATCH3_SIGKILL_AND_REBOOT_20261127.py"
)


def _load_module():
    spec = importlib.util.spec_from_file_location(
        "n3w_t1_broker_ota_bota08_batch3", SCRIPT_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_build_212_target_and_ssh_host_extraction() -> None:
    mod = _load_module()
    assert mod.PHASE_B3 == B3
    assert mod.PHASE_B5 == B5
    assert mod.PHASE_B7 == B7
    assert mod.PHASE_B9 == B9
    assert mod.PHASE_B10A == B10A
    assert mod.PHASE_B10B == B10B

    target = mod._build_212_target(
        tar_sha256="b" * 64,
        target_cls=ComponentTarget,
        a1_sha=A1_CLASSIFICATION_SHA256,
    )
    assert target.component == "broker"
    assert target.expected_predecessor_image_ref == "local/n3w-mosquitto:2.1.4-5d96ab48"
    assert target.target_image_ref == "local/n3w-mosquitto:2.1.2-3184566d"
    assert target.target_platform == "linux/arm64"

    assert mod._extract_host_from_ssh_target("root@spare-t1.local") == "spare-t1.local"
    assert mod._extract_host_from_ssh_target("spare-t1.local") == "spare-t1.local"
    assert mod._extract_host_from_ssh_target("root@[::1]") == "::1"


def test_batch3_gates_fail_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    mod = _load_module()
    monkeypatch.setattr(
        mod,
        "run_cmd",
        lambda argv, **kw: subprocess.CompletedProcess(
            argv,
            0,
            stdout=b"https://github.com/chrenguo-stack/HomeAssistant.git\n",
            stderr=b"",
        ),
    )
    with pytest.raises(mod.GateError, match="unauthorized_repository_origin"):
        mod.require_authorized_repo(tmp_path)

    for fn in (mod.run_remote_phase_a, mod.run_remote_phase_b, mod.run_remote_phase_c):
        with pytest.raises(mod.GateError, match="confirmation_invalid"):
            fn(
                auth_prefix=mod.DEFAULT_AUTH_PREFIX,
                confirmation="WRONG",
                require_root=False,
            )
        with pytest.raises(mod.GateError, match="authorization_prefix_invalid"):
            fn(
                auth_prefix="INVALID",
                confirmation=mod.REQUIRED_CONFIRMATION,
                require_root=False,
            )
