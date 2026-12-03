from contextlib import nullcontext
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import check_spare_ota_mqtt_permissions as checks
import repair_spare_ota_mqtt_permissions as repair
from n3w_t1_core_updater_ha_recovery_startup import LocalHaPredecessorRuntime

ROLE = "test-dedicated-manager"
BUTTON = checks.TOPICS["button_discovery"]


def fixture_config():
    return {
        "changeIndex": 10,
        "defaultACLAccess": {"publishClientSend": False, "publishClientReceive": False, "subscribe": False},
        "clients": [{"username": "test-manager", "clientid": "test-client", "roles": [{"rolename": ROLE}]}],
        "groups": [],
        "roles": [{"rolename": ROLE, "acls": [{"acltype": "publishClientSend",
                                               "topic": "homeassistant/device/+/config",
                                               "allow": True, "priority": 100}]}],
    }


def fixture_context(path: Path):
    before = fixture_config()
    raw = json.dumps(before).encode()
    path.write_bytes(raw)
    return {
        "store": SimpleNamespace(root=path.parent, lock=nullcontext, require_idle=lambda: None),
        "manager_id": "f" * 12, "config_path": path, "raw_config": raw, "config": before,
        "checks": [("manager_button_publish", "manager", "publishClientSend", BUTTON)],
        "permissions": {"manager_button_publish": "MISSING"},
        "dedicated": {"manager": ROLE}, "provisioning_config_present": True,
    }


def test_role_match_and_narrow_rule(tmp_path):
    context = fixture_context(tmp_path / "dynsec.json")
    cfg = context["config"]
    roles, dedicated = checks.role_data(cfg, {"username": "test-manager", "clientid": "test-client"})
    assert dedicated == ROLE and roles == {ROLE}
    assert checks.permission(cfg, roles, "publishClientSend", BUTTON) == "MISSING"
    assert checks.permission(cfg, roles, "publishClientSend", "homeassistant/device/node/config") == "ALLOWED"
    rule, = repair.commands_to_add(context)
    assert rule["topic"] == BUTTON and rule["rolename"] == ROLE
    context["permissions"]["manager_button_publish"] = "EXPLICIT_DENY"
    with pytest.raises(RuntimeError, match="mqtt_rule_needs_operator_review"):
        repair.commands_to_add(context)


def test_discovery_repair_stops_if_a_control_permission_changes(tmp_path):
    context = fixture_context(tmp_path / "dynsec.json")
    context["checks"].append(("manager_control_receive", "manager", "publishClientReceive",
                              "gh/v1/test/control/t1/homeassistant/ota"))
    context["permissions"]["manager_control_receive"] = "MISSING"
    with pytest.raises(RuntimeError, match="mqtt_rule_needs_operator_review"):
        repair.commands_to_add(context)


@pytest.mark.parametrize("response", ("accepted", "uncertain", "unrelated_change"))
def test_repair_and_exact_rollback(tmp_path, monkeypatch, response):
    path = tmp_path / "dynsec.json"
    context = fixture_context(path)
    monkeypatch.setattr(checks, "read_permission_context", lambda: context)
    monkeypatch.setattr(LocalHaPredecessorRuntime, "assert_mutation_safe",
                        lambda self, component: None)
    monkeypatch.setattr(LocalHaPredecessorRuntime, "inspect_v2", lambda self: {"runtime": {
        "manager": {"image_id": "sha256:3c05969fa85ea138e9e6abc1e4bebb23616b98d68005d23780e397b9c73ab98a"},
        "homeassistant": {"image_id": "sha256:31bc185bfa185ed3dddce2f5bab867eb7d4ae96302bfd8b7f839fb0a9d5b7365"},
        "broker": {"image_id": "sha256:77c0c69f40d3e57b7f4d964188e4fa8b280af80a7894fbdb3cfeb4b5e7f5657b"},
    }})
    monkeypatch.setattr(repair.time, "sleep", lambda _: None)
    calls = []

    def controller(job, commands):
        cfg = json.loads(path.read_bytes())
        for command in commands:
            kind = command["command"]
            calls.append(kind)
            current = repair.role_rules(cfg, command["rolename"])
            if kind == "addRoleACL":
                current.append(repair.added_rule(command))
                if response == "unrelated_change":
                    cfg["defaultACLAccess"]["subscribe"] = True
            elif kind == "removeRoleACL":
                current[:] = [item for item in current if
                              (item["acltype"], item["topic"]) != (command["acltype"], command["topic"])]
        cfg["changeIndex"] += len(commands)
        path.write_text(json.dumps(cfg))
        if response == "uncertain" and commands[0]["command"] == "addRoleACL":
            raise RuntimeError("uncertain acknowledgement")

    monkeypatch.setattr(repair, "call_controller", controller)
    report = repair.apply_permissions()
    backup = Path(report["backup"])
    assert backup.read_bytes() == context["raw_config"]
    if response == "accepted":
        assert report["status"] == "MQTT_PERMISSIONS_REPAIRED"
        assert report["added"] == [{"acltype": "publishClientSend", "topic": BUTTON}]
        assert not report["manager_subscription_needs_reconnect"]
        assert calls == ["addRoleACL"]
    else:
        expected = "ROLLED_BACK" if response == "uncertain" else "RECOVERY_REVIEW_REQUIRED"
        assert report["status"] == expected
        assert calls == ["addRoleACL", "removeRoleACL"]
        on_disk = json.loads(path.read_bytes())
        assert repair.role_rules(on_disk, ROLE) == repair.role_rules(context["config"], ROLE)
        if response == "unrelated_change":
            assert on_disk["defaultACLAccess"]["subscribe"]


def test_health_allows_short_dynsec_client_reconnect(monkeypatch):
    from n3w_t1_core_updater_common import UpdaterError

    attempts = []
    def inspect():
        attempts.append(True)
        if len(attempts) < 3:
            raise UpdaterError("transient_mqtt_disconnect")
        return {"runtime": {name: {"image_id": identity}
                            for name, identity in repair.EXPECTED_RUNNING_IMAGES.items()}}

    monkeypatch.setattr(repair.time, "sleep", lambda _: None)
    repair.wait_healthy_runtime(SimpleNamespace(inspect_v2=inspect))
    assert len(attempts) == 3
