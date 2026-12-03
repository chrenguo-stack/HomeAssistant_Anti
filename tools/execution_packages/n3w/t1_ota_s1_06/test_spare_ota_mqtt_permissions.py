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


def test_broker_read_only_checks_broker_discovery_and_cached_archive(tmp_path, monkeypatch):
    from hashlib import sha256
    import n3w_t1_core_updater_a1_policy as policy
    import n3w_t1_core_updater_host as host_module
    import n3w_t1_core_updater_product_intent as intents
    import n3w_t1_core_updater_release_contract as releases
    import n3w_t1_core_updater_v2_state as state

    updater = tmp_path / "recovery.pyz"
    updater.write_bytes(b"recovery")
    archive = tmp_path / "bota08-staging" / "broker-2.1.2-arm64.tar"
    archive.parent.mkdir()
    archive.write_bytes(b"archive fixture")
    config = fixture_config()
    config["roles"][0]["acls"].append({
        "acltype": "publishClientSend", "topic": BUTTON, "allow": True, "priority": 100,
    })
    config["clients"].append({
        "username": "test-ha", "clientid": "test-ha-client", "roles": [{"rolename": "ha"}],
    })
    config["roles"].append({"rolename": "ha", "acls": [
        {"acltype": "publishClientReceive", "topic": checks.BROKER_TOPIC, "allow": True, "priority": 100},
    ]})
    dynsec = tmp_path / "dynsec.json"
    dynsec.write_text(json.dumps(config))
    ha_identity = tmp_path / "ha.json"
    ha_identity.write_text(json.dumps({"username": "test-ha", "client_id": "test-ha-client"}))
    monkeypatch.setattr(checks, "UPDATER", updater)
    monkeypatch.setattr(checks, "UPDATER_SHA", sha256(updater.read_bytes()).hexdigest())
    monkeypatch.setattr(checks.os, "geteuid", lambda: 0)
    monkeypatch.setattr(checks.sys, "path", checks.sys.path.copy())
    monkeypatch.setattr(policy, "DYNSEC", dynsec)
    monkeypatch.setattr(policy, "MQTT_IDENTITIES", {"homeassistant": ha_identity})
    monkeypatch.setattr(state, "V2StateStore", lambda: SimpleNamespace(root=tmp_path, require_idle=lambda: None))
    monkeypatch.setattr(intents, "ProductIntents", lambda _: SimpleNamespace(pending=lambda: False))
    monkeypatch.setattr(releases, "read_accepted_release", lambda _: {"release_id": checks.ACCEPTED_RELEASE})
    monkeypatch.setattr(releases, "release_runtime_sha256", lambda *_: checks.ACCEPTED_RUNTIME_SHA)

    def verify_archive(reference, path, digest):
        assert (reference, path, digest) == (checks.BROKER_CANDIDATE, archive, checks.BROKER_ARCHIVE_SHA)
        return checks.BROKER_CANDIDATE_ID

    monkeypatch.setattr(host_module, "LocalHost", lambda: SimpleNamespace(
        _container_id=lambda _: "fixture-manager", inspect_v2=lambda: {}, verify_image_archive=verify_archive,
    ))
    identity = {"username": "test-manager", "clientid": "test-client",
                "control_topic": "gh/v1/test/control/t1/homeassistant/ota", "provisioning_config_present": True}
    replies = {"ssh-keygen": f"256 {checks.HOST_FINGERPRINT} fixture",
               "inspect": checks.FINAL_MANAGER, "exec": json.dumps(identity)}
    monkeypatch.setattr(checks, "run", lambda command, **_: replies[
        command[0] if command[0] == "ssh-keygen" else command[1]
    ])

    report = checks.inspect_broker_permissions()
    assert report["status"] == "BROKER_READ_ONLY"
    assert report["broker_candidate_runtime_id"] == checks.BROKER_CANDIDATE_ID
    assert report["broker_button_topic"] == checks.BROKER_TOPIC
    assert report["permissions"]["manager_button_publish"] == "MISSING"
    assert report["permissions"]["ha_button_receive"] == "ALLOWED"
    assert "control_topic" not in report


def test_discovery_repair_stops_if_a_control_permission_changes(tmp_path):
    context = fixture_context(tmp_path / "dynsec.json")
    context["checks"].append(("manager_control_receive", "manager", "publishClientReceive",
                              "gh/v1/test/control/t1/homeassistant/ota"))
    context["permissions"]["manager_control_receive"] = "MISSING"
    with pytest.raises(RuntimeError, match="mqtt_rule_needs_operator_review"):
        repair.commands_to_add(context)


def test_broker_discovery_repair_stops_if_status_permission_is_missing(tmp_path):
    context = fixture_context(tmp_path / "dynsec.json")
    context["checks"] = [
        ("manager_button_publish", "manager", "publishClientSend", checks.BROKER_TOPIC),
        ("manager_status_publish", "manager", "publishClientSend", checks.TOPICS["status_discovery"]),
    ]
    context["permissions"]["manager_status_publish"] = "MISSING"
    with pytest.raises(RuntimeError, match="mqtt_rule_needs_operator_review"):
        repair.commands_to_add(context, repair.BROKER_ALLOWED_REPAIR)
    context["permissions"]["manager_status_publish"] = "ALLOWED"
    rule, = repair.commands_to_add(context, repair.BROKER_ALLOWED_REPAIR)
    assert rule["topic"] == checks.BROKER_TOPIC
    with pytest.raises(RuntimeError, match="mqtt_rule_needs_operator_review"):
        repair.commands_to_add(context)


@pytest.mark.parametrize("broker", (False, True), ids=("manager", "broker"))
@pytest.mark.parametrize("response", ("accepted", "uncertain", "unrelated_change"))
def test_repair_and_exact_rollback(tmp_path, monkeypatch, response, broker):
    path = tmp_path / "dynsec.json"
    context = fixture_context(path)
    button = checks.BROKER_TOPIC if broker else BUTTON
    context["checks"] = [("manager_button_publish", "manager", "publishClientSend", button)]
    expected = repair.BROKER_EXPECTED_RUNNING_IMAGES if broker else repair.EXPECTED_RUNNING_IMAGES
    reads = []
    guards = []
    def read_context(*, broker=False):
        reads.append(broker)
        return context
    monkeypatch.setattr(checks, "read_permission_context", read_context)
    monkeypatch.setattr(LocalHaPredecessorRuntime, "assert_mutation_safe",
                        lambda self, component: guards.append(component))
    monkeypatch.setattr(LocalHaPredecessorRuntime, "inspect_v2", lambda self: {"runtime": {
        name: {"image_id": identity} for name, identity in expected.items()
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
    report = repair.apply_permissions(broker=broker)
    assert reads == [broker, broker]
    assert guards == (["manager", "broker"] if broker else ["manager"])
    backup = Path(report["backup"])
    assert backup.read_bytes() == context["raw_config"]
    if response == "accepted":
        assert report["status"] == "MQTT_PERMISSIONS_REPAIRED"
        assert report["added"] == [{"acltype": "publishClientSend", "topic": button}]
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
