#!/usr/bin/env python3
"""Read only the MQTT permissions for the staged spare T1 Manager OTA."""

from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys

UPDATER = Path("/opt/n3w-t1-core-updater/ha-recovery.pyz")
UPDATER_SHA = "8de14e2e5a63ce382dfa340e6c3d2196e36a16a64604a50a05dd6301aa50eb99"
HOST_FINGERPRINT = "SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE"
OFFER = "04035b40c46886db1e3593c8c60c42ce6adbd7b7921abbf5811f5656f6296938"
TOPICS = {
    "button_discovery": "homeassistant/button/n3w_t1_manager_upgrade/config",
    "status_discovery": "homeassistant/sensor/n3w_t1_system_ota/config",
}
MANAGER_RUNNING = "local/greenhouse-manager:fresh-025556e355aa"
CONTROL_PROBE = """
import json, os
from pathlib import Path
from greenhouse_manager.runtime.topics import t1_homeassistant_ota_control_topic
identity = os.environ
print(json.dumps({
    "username": identity.get("GH_MQTT_USERNAME"),
    "clientid": identity.get("GH_MQTT_CLIENT_ID"),
    "control_topic": t1_homeassistant_ota_control_topic(identity["GH_SYSTEM_ID"]),
    "provisioning_config_present": all(identity.get(name) for name in (
        "GH_N3W_PROVISIONING_USERNAME", "GH_N3W_PROVISIONING_CLIENT_ID", "GH_MQTT_HOST", "GH_MQTT_PORT",
    )) and Path(identity.get("GH_N3W_PROVISIONING_PASSWORD_FILE") or "/nonexistent").is_file(),
}))
"""


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise RuntimeError(reason)


def run(command: list[str], *, code: str | None = None, timeout: int = 12) -> str:
    return subprocess.run(command, input=code, capture_output=True, text=True,
                          timeout=timeout, check=True).stdout


def topic_matches(pattern: str, topic: str) -> bool:
    levels = topic.split("/")
    filters = pattern.split("/")
    for index, level in enumerate(filters):
        if level == "#":
            return index == len(filters) - 1
        if index >= len(levels) or (level != "+" and level != levels[index]):
            return False
    return len(levels) == len(filters)


def role_data(config: dict, identity: dict) -> tuple[set[str], str | None]:
    username, clientid = identity["username"], identity["clientid"]
    require(bool(username and clientid), "runtime_mqtt_identity_missing")
    matched = [entry for entry in config["clients"] if (
        entry.get("username") == username and entry.get("clientid") == clientid and not entry.get("disabled")
    )]
    require(len(matched) == 1, "bound_mqtt_client_not_unique")
    active = matched[0]
    direct = {role["rolename"] for role in active.get("roles", [])}
    groups = config.get("groups", [])
    group_names = {group["groupname"] for group in active.get("groups", [])}
    inherited = {role["rolename"] for group in groups if group["groupname"] in group_names
                 for role in group.get("roles", [])}
    exclusive = {
        role for role in direct
        if sum(any(item["rolename"] == role for item in entry.get("roles", []))
               for entry in config["clients"]) == 1
        and not any(any(item["rolename"] == role for item in group.get("roles", [])) for group in groups)
    }
    return direct | inherited, next(iter(exclusive)) if len(exclusive) == 1 else None


def permission(config: dict, roles: set[str], acltype: str, topic: str) -> str:
    accepted_types = {acltype, "subscribeLiteral"} if acltype == "subscribePattern" else {acltype}
    matches = [
        acl["allow"] for role in config["roles"] if role["rolename"] in roles
        for acl in role.get("acls", []) if acl["acltype"] in accepted_types and
        (acl["topic"] == topic if acl["acltype"] == "subscribeLiteral" else topic_matches(acl["topic"], topic))
    ]
    if False in matches:
        return "CONFLICT" if True in matches else "EXPLICIT_DENY"
    if True in matches:
        return "ALLOWED"
    default = "subscribe" if acltype == "subscribePattern" else acltype
    return "ALLOWED_BY_DEFAULT" if config["defaultACLAccess"].get(default) else "MISSING"


def read_permission_context() -> dict:
    require(os.geteuid() == 0, "root_required")
    fingerprint = run(["ssh-keygen", "-lf", "/etc/ssh/ssh_host_ed25519_key.pub", "-E", "sha256"]).split()[1]
    require(fingerprint == HOST_FINGERPRINT and sha256(UPDATER.read_bytes()).hexdigest() == UPDATER_SHA,
            "host_or_updater_identity_mismatch")
    sys.path.insert(0, str(UPDATER))
    from n3w_t1_core_updater_a1_policy import DYNSEC, MQTT_IDENTITIES
    from n3w_t1_core_updater_host import LocalHost
    from n3w_t1_core_updater_product_intent import ProductIntents
    from n3w_t1_core_updater_v2_state import V2StateStore

    store = V2StateStore()
    product = ProductIntents(store)
    offer = product.panel()["offers"].get("manager")
    require(offer is not None and offer["offer_id"] == OFFER and offer["next_action"] == "UPGRADE"
            and not product.pending(), "staged_offer_not_ready")
    manager_id = LocalHost()._container_id("manager")
    manager_image = run(["docker", "inspect", "--format", "{{.Config.Image}}", manager_id]).strip()
    require(manager_image == MANAGER_RUNNING, "unexpected_manager_image")
    manager = json.loads(run(["docker", "exec", "-i", manager_id, "python3", "-I", "-"], code=CONTROL_PROBE))
    control = manager["control_topic"]
    require(re.fullmatch(r"gh/v1/[A-Za-z0-9_-]{3,64}/control/t1/homeassistant/ota", control) is not None,
            "unexpected_ota_control_topic")

    ha_identity = json.loads(MQTT_IDENTITIES["homeassistant"].read_bytes())
    original = DYNSEC.read_bytes()
    config = json.loads(original)
    manager_roles, manager_exclusive = role_data(config, manager)
    ha_roles, ha_exclusive = role_data(config, {"username": ha_identity["username"], "clientid": ha_identity["client_id"]})
    roles = {"manager": manager_roles, "homeassistant": ha_roles}
    dedicated = {"manager": manager_exclusive, "homeassistant": ha_exclusive}
    checks = (
        ("manager_button_publish", "manager", "publishClientSend", TOPICS["button_discovery"]),
        ("manager_status_publish", "manager", "publishClientSend", TOPICS["status_discovery"]),
        ("ha_button_receive", "homeassistant", "publishClientReceive", TOPICS["button_discovery"]),
        ("ha_status_receive", "homeassistant", "publishClientReceive", TOPICS["status_discovery"]),
        ("ha_control_publish", "homeassistant", "publishClientSend", control),
        ("manager_control_subscribe", "manager", "subscribePattern", control),
        ("manager_control_receive", "manager", "publishClientReceive", control),
    )
    observed = {name: permission(config, roles[service], acltype, topic)
                for name, service, acltype, topic in checks}
    return {
        "store": store, "manager_id": manager_id, "config_path": DYNSEC, "raw_config": original,
        "config": config, "checks": checks, "dedicated": dedicated, "permissions": observed,
        "provisioning_config_present": manager["provisioning_config_present"], "control_topic": control,
    }


def inspect_permissions() -> dict:
    context = read_permission_context()
    return {
        "status": "READ_ONLY",
        "permissions": context["permissions"],
        "manager_dedicated_role": context["dedicated"]["manager"] is not None,
        "ha_dedicated_role": context["dedicated"]["homeassistant"] is not None,
        "provisioning_config_present": context["provisioning_config_present"],
        "control_topic": context["control_topic"],
    }


if __name__ == "__main__":
    try:
        report = inspect_permissions()
    except (OSError, KeyError, IndexError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        reason = str(error)
        if re.fullmatch(r"[A-Za-z0-9_.:-]{1,100}", reason) is None:
            reason = type(error).__name__
        report = {"status": "STOP", "reason": reason}
    print(json.dumps(report, sort_keys=True, indent=2))
    raise SystemExit(0 if report["status"] == "READ_ONLY" else 1)
