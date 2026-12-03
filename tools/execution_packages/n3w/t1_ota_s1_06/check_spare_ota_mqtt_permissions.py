#!/usr/bin/env python3
"""Read MQTT permissions for the staged Manager or planned Broker OTA on spare T1."""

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
FINAL_MANAGER = "local/greenhouse-manager:fresh-592bdeb15b49"
ACCEPTED_RELEASE = "e7099fd45db5e7cb646ecf454dc1a572517ccea7c26fcb2326984675a8b9d775"
ACCEPTED_RUNTIME_SHA = "04fd66671b29988729997c968c1b06676a1913aa9a07d91e1479e04fa31b2e39"
BROKER_TOPIC = "homeassistant/button/n3w_t1_broker_upgrade/config"
BROKER_CANDIDATE = "local/n3w-mosquitto:2.1.2-3184566d"
BROKER_CANDIDATE_ID = "sha256:df265f1e2b2e3dc35d5eb194e698c598e01c5ebca370da307b34332f9bf0a563"
BROKER_ARCHIVE_SHA = "7ff611dfa337e156b5f9e9818b4572f1f6a7dc3a1e766ec628be6cc24160fb96"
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


def read_permission_context(*, broker: bool = False, require_historical_archive: bool = True) -> dict:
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
    host = LocalHost()
    candidate_id = None
    manager_image_expected = MANAGER_RUNNING
    button = TOPICS["button_discovery"]
    if broker:
        from n3w_t1_core_updater_release_contract import read_accepted_release, release_runtime_sha256

        store.require_idle()
        require(not product.pending(), "product_intent_pending")
        accepted = read_accepted_release(store.root / "signed-releases")
        require(accepted["release_id"] == ACCEPTED_RELEASE, "accepted_release_drift")
        require(release_runtime_sha256(accepted, host.inspect_v2()) == ACCEPTED_RUNTIME_SHA,
                "accepted_runtime_drift")
        if require_historical_archive:
            archive = store.root / "bota08-staging" / "broker-2.1.2-arm64.tar"
            require(archive.is_file() and not archive.is_symlink(), "historical_broker_archive_missing")
            candidate_id = host.verify_image_archive(BROKER_CANDIDATE, archive, BROKER_ARCHIVE_SHA)
            require(candidate_id == BROKER_CANDIDATE_ID, "historical_broker_runtime_identity_drift")
        manager_image_expected = FINAL_MANAGER
        button = BROKER_TOPIC
    else:
        offer = product.panel()["offers"].get("manager")
        require(offer is not None and offer["offer_id"] == OFFER and offer["next_action"] == "UPGRADE"
                and not product.pending(), "staged_offer_not_ready")
    manager_id = host._container_id("manager")
    manager_image = run(["docker", "inspect", "--format", "{{.Config.Image}}", manager_id]).strip()
    require(manager_image == manager_image_expected, "unexpected_manager_image")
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
        ("manager_button_publish", "manager", "publishClientSend", button),
        ("manager_status_publish", "manager", "publishClientSend", TOPICS["status_discovery"]),
        ("ha_button_receive", "homeassistant", "publishClientReceive", button),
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
        "candidate_id": candidate_id,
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


def inspect_broker_permissions() -> dict:
    context = read_permission_context(broker=True)
    return {
        "status": "BROKER_READ_ONLY",
        "broker_candidate_image": BROKER_CANDIDATE,
        "broker_candidate_runtime_id": context["candidate_id"],
        "broker_button_topic": BROKER_TOPIC,
        "permissions": context["permissions"],
        "manager_dedicated_role": context["dedicated"]["manager"] is not None,
        "ha_dedicated_role": context["dedicated"]["homeassistant"] is not None,
        "provisioning_config_present": context["provisioning_config_present"],
    }


if __name__ == "__main__":
    try:
        require(sys.argv[1:] in ([], ["--broker"]), "unexpected_arguments")
        report = inspect_broker_permissions() if sys.argv[1:] else inspect_permissions()
    except (OSError, KeyError, IndexError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        reason = str(error)
        if re.fullmatch(r"[A-Za-z0-9_.:-]{1,100}", reason) is None:
            reason = type(error).__name__
        report = {"status": "STOP", "reason": reason}
    print(json.dumps(report, sort_keys=True, indent=2))
    raise SystemExit(1 if report["status"] == "STOP" else 0)
