#!/usr/bin/env python3
"""Add only the missing exact MQTT rules needed for the bound spare T1 OTA offer."""

from __future__ import annotations

import argparse
from copy import deepcopy
from functools import partial
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

CONFIRMATION = "S1_06_REPAIR_SPARE_OTA_MQTT_PERMISSIONS"
BROKER_CONFIRMATION = "S1_06_REPAIR_SPARE_BROKER_DISCOVERY"
ALLOWED_REPAIR = {
    "manager_button_publish": "homeassistant/button/n3w_t1_manager_upgrade/config",
    "manager_status_publish": "homeassistant/sensor/n3w_t1_system_ota/config",
}
BROKER_ALLOWED_REPAIR = {
    "manager_button_publish": "homeassistant/button/n3w_t1_broker_upgrade/config",
}
EXPECTED_RUNNING_IMAGES = {
    "manager": "sha256:3c05969fa85ea138e9e6abc1e4bebb23616b98d68005d23780e397b9c73ab98a",
    "homeassistant": "sha256:31bc185bfa185ed3dddce2f5bab867eb7d4ae96302bfd8b7f839fb0a9d5b7365",
    "broker": "sha256:77c0c69f40d3e57b7f4d964188e4fa8b280af80a7894fbdb3cfeb4b5e7f5657b",
}
BROKER_EXPECTED_RUNNING_IMAGES = {
    **EXPECTED_RUNNING_IMAGES,
    "manager": "sha256:6bfc30dcb0715be5c7df5b31aa7abaa61f1195c7b8dbb21729acf9781904a628",
}
CONTROLLER = r"""
import json, os, threading
from pathlib import Path
import paho.mqtt.client as mqtt
from greenhouse_manager.runtime.dynsec_api import PahoDynsecTransport

def execute(commands):
    path = Path(os.environ["GH_N3W_PROVISIONING_PASSWORD_FILE"])
    if not path.is_absolute() or path.is_symlink() or not path.is_file():
        raise RuntimeError("provisioning_password_path_invalid")
    password = path.read_text(encoding="utf-8").rstrip("\r\n")
    if not password or any(value in password for value in "\r\n\x00"):
        raise RuntimeError("provisioning_password_invalid")
    if os.environ["GH_N3W_PROVISIONING_CLIENT_ID"] == os.environ["GH_MQTT_CLIENT_ID"]:
        raise RuntimeError("provisioning_client_identity_conflict")
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                         client_id=os.environ["GH_N3W_PROVISIONING_CLIENT_ID"], protocol=mqtt.MQTTv5)
    client.username_pw_set(os.environ["GH_N3W_PROVISIONING_USERNAME"], password)
    if os.environ.get("GH_MQTT_TLS", "").lower() not in {"1", "true", "yes", "on"}:
        raise RuntimeError("provisioning_tls_required")
    client.tls_set(ca_certs=os.environ["GH_MQTT_CA_FILE"])
    connected = threading.Event()
    rejected = []

    def on_connect(_client, _userdata, _flags, reason_code, _properties):
        if reason_code.is_failure:
            rejected.append(True)
        connected.set()

    client.on_connect = on_connect
    try:
        client.connect(os.environ["GH_MQTT_HOST"], int(os.environ["GH_MQTT_PORT"]), keepalive=30)
        client.loop_start()
        if not connected.wait(8) or rejected:
            raise RuntimeError("provisioning_connection_failed")
        transport = PahoDynsecTransport(client, timeout_s=10)
        client.on_message = transport.on_message
        responses = transport.execute(commands)
        return [response.get("command") == command["command"] and not response.get("error")
                for command, response in zip(commands, responses, strict=True)]
    finally:
        client.disconnect()
        client.loop_stop()

try:
    print(json.dumps({"accepted": execute(json.loads(COMMANDS))}))
except Exception as error:
    print(json.dumps({"error": type(error).__name__}))
"""


def commands_to_add(context: dict, allowed_repair: dict = ALLOWED_REPAIR) -> list[dict]:
    defaults = context["config"]["defaultACLAccess"]
    if not all(defaults.get(key) is False for key in ("publishClientSend", "publishClientReceive", "subscribe")):
        raise RuntimeError("mq_default_permissions_unexpected")
    commands = []
    for name, service, acltype, topic in context["checks"]:
        state = context["permissions"][name]
        if state == "ALLOWED":
            continue
        if (state != "MISSING" or service != "manager" or acltype != "publishClientSend"
                or allowed_repair.get(name) != topic or not context["dedicated"][service]):
            raise RuntimeError("mqtt_rule_needs_operator_review")
        if len(context["dedicated"][service]) > 160:
            raise RuntimeError("mqtt_role_name_invalid")
        commands.append({
            "command": "addRoleACL", "rolename": context["dedicated"][service],
            "acltype": acltype, "topic": topic, "priority": 100, "allow": True,
        })
    return commands


def added_rule(command: dict) -> dict:
    return {key: command[key] for key in ("acltype", "topic", "priority", "allow")}


def role_rules(config: dict, name: str) -> list[dict]:
    roles = [entry for entry in config["roles"] if entry["rolename"] == name]
    if len(roles) != 1:
        raise RuntimeError("mqtt_target_role_missing")
    return roles[0]["acls"]


def policy_config(config: dict) -> dict:
    # Mosquitto updates this revision counter for every successful DynSec write.
    return {key: value for key, value in config.items() if key != "changeIndex"}


def difference_is_exact(before: dict, after: dict, changes: list[dict]) -> bool:
    restored = deepcopy(after)
    for command in changes:
        actual = role_rules(restored, command["rolename"])
        rule = added_rule(command)
        if actual.count(rule) != 1:
            return False
        actual.remove(rule)
    return policy_config(restored) == policy_config(before)


def removals_for_applied_adds(config: dict, commands: list[dict]) -> list[dict]:
    removals = []
    for command in commands:
        actual = role_rules(config, command["rolename"])
        rule = added_rule(command)
        if rule in actual:
            removals.append({"command": "removeRoleACL", **{
                key: command[key] for key in ("rolename", "acltype", "topic")
            }})
    return removals


def call_controller(manager_id: str, commands: list[dict]) -> None:
    code = "COMMANDS = " + repr(json.dumps(commands)) + "\n" + CONTROLLER
    result = subprocess.run(["docker", "exec", "-i", manager_id, "python3", "-I", "-"],
                            input=code, capture_output=True, text=True, timeout=28, check=True)
    response = json.loads(result.stdout)
    if not all(response.get("accepted", [])) or len(response.get("accepted", [])) != len(commands):
        raise RuntimeError("mqtt_control_request_failed_or_uncertain")


def wait_config(path: Path, matched):
    for attempt in range(5):
        config = json.loads(path.read_bytes())
        if matched(config):
            return config
        if attempt < 4:
            time.sleep(0.2)
    raise RuntimeError("mqtt_live_rules_mismatch")


def wait_healthy_runtime(host, expected: dict = EXPECTED_RUNNING_IMAGES) -> None:
    from n3w_t1_core_updater_common import UpdaterError

    for attempt in range(13):
        try:
            healthy = host.inspect_v2()
        except UpdaterError:
            if attempt == 12:
                raise RuntimeError("mqtt_service_did_not_reconnect")
            time.sleep(2)
            continue
        if all(healthy["runtime"][name]["image_id"] == identity
               for name, identity in expected.items()):
            return
        raise RuntimeError("running_images_changed_during_mqtt_repair")


def apply_permissions(*, broker: bool = False) -> dict:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from check_spare_ota_mqtt_permissions import read_permission_context, require

    read_context = partial(read_permission_context, broker=True) if broker else read_permission_context
    allowed_repair = BROKER_ALLOWED_REPAIR if broker else ALLOWED_REPAIR
    expected = BROKER_EXPECTED_RUNNING_IMAGES if broker else EXPECTED_RUNNING_IMAGES
    first = read_context()
    store = first["store"]
    from n3w_t1_core_updater_ha_recovery_startup import LocalHaPredecessorRuntime
    from n3w_t1_core_updater_product_intent import _sync_directory

    with store.lock():
        store.require_idle()
        host = LocalHaPredecessorRuntime()
        host.assert_mutation_safe("manager")
        if broker:
            host.assert_mutation_safe("broker")
        context = read_context()
        commands = commands_to_add(context, allowed_repair)
        if not commands:
            return {"status": "ALREADY_ALLOWED", "added_count": 0}
        require(context["provisioning_config_present"], "existing_provisioning_identity_unavailable")
        path, original = context["config_path"], context["config"]
        backup_dir = Path(tempfile.mkdtemp(prefix="s1-06-mqtt-acl-predecessor-", dir=store.root))
        backup = backup_dir / "dynamic-security.json"
        with backup.open("xb") as stream:
            stream.write(context["raw_config"])
            stream.flush()
            os.fsync(stream.fileno())
        _sync_directory(backup_dir)
        _sync_directory(store.root)
        require(path.read_bytes() == context["raw_config"], "mqtt_rules_drift_before_write")
        try:
            call_controller(context["manager_id"], commands)
            wait_config(path, lambda value: difference_is_exact(original, value, commands))
            wait_healthy_runtime(host, expected)
        except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError):
            try:
                present = json.loads(path.read_bytes())
                removals = removals_for_applied_adds(present, commands)
                if removals:
                    call_controller(context["manager_id"], removals)
                wait_config(path, lambda value: policy_config(value) == policy_config(original))
                wait_healthy_runtime(host, expected)
            except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError):
                return {"status": "RECOVERY_REVIEW_REQUIRED", "backup": str(backup)}
            return {"status": "ROLLED_BACK", "backup": str(backup)}
    return {
        "status": "MQTT_PERMISSIONS_REPAIRED",
        "added": [{key: command[key] for key in ("acltype", "topic")} for command in commands],
        "manager_subscription_needs_reconnect": any(command["acltype"] == "subscribePattern"
                                                   for command in commands),
        "backup_sha256": sha256(backup.read_bytes()).hexdigest(), "backup": str(backup),
    }


def main() -> int:
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm", required=True)
    args = parser.parse_args()
    try:
        if args.confirm not in (CONFIRMATION, BROKER_CONFIRMATION):
            raise RuntimeError("explicit_mqtt_repair_confirmation_required")
        report = apply_permissions(broker=args.confirm == BROKER_CONFIRMATION)
    except (OSError, RuntimeError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as error:
        reason = str(error)
        if re.fullmatch(r"[A-Za-z0-9_.:-]{1,100}", reason) is None:
            reason = type(error).__name__
        report = {"status": "STOP", "reason": reason}
    print(json.dumps(report, sort_keys=True, indent=2))
    return 0 if report["status"] in {"MQTT_PERMISSIONS_REPAIRED", "ALREADY_ALLOWED"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
