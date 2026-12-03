#!/usr/bin/env python3
"""Read the staged offer, Manager socket projection, and HA MQTT button evidence."""

from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

UPDATER = Path("/opt/n3w-t1-core-updater/ha-recovery.pyz")
UPDATER_SHA = "8de14e2e5a63ce382dfa340e6c3d2196e36a16a64604a50a05dd6301aa50eb99"
HOST_FINGERPRINT = "SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE"
OFFER = "04035b40c46886db1e3593c8c60c42ce6adbd7b7921abbf5811f5656f6296938"
DISCOVERY_SUFFIX = "/button/n3w_t1_manager_upgrade/config"
MANAGER_PROBE = r"""
import json, os
from greenhouse_manager.runtime.ha_update import HomeAssistantUpdateSurface
from greenhouse_manager.runtime.t1_ota_ipc import UnixSocketOtaBridge
from greenhouse_manager.runtime.t1_ota_manager import OtaControlError

prefix = os.environ.get("GH_HA_DISCOVERY_PREFIX", "homeassistant")
topic = prefix + "/button/n3w_t1_manager_upgrade/config"
uname = os.environ.get("GH_MQTT_USERNAME")
result = {
    "discovery_topic": topic,
    "ota_enabled": os.environ.get("GH_N3W_T1_OTA_ENABLED", "false"),
    "discovery_enabled": os.environ.get("GH_HA_DISCOVERY_ENABLED", "true"),
    "uid": os.geteuid(),
}
path = os.environ.get("GH_N3W_T1_OTA_SOCKET_PATH", "/run/n3w/t1-ota/ha-ota.sock")
try:
    panel = UnixSocketOtaBridge(path).get_product_intent_panel()
    surface = HomeAssistantUpdateSurface(system_id=os.environ["GH_SYSTEM_ID"], prefix=prefix)
    message = next(item for item in surface._product_actions(panel) if item.topic == topic)
    result["offer"] = panel["offers"].get("manager")
    result["renders_button"] = bool(message.payload)
    result["button_name"] = message.payload["name"] if message.payload else None
except OtaControlError as error:
    result["ipc_error"] = error.code
print(json.dumps({"report": result, "manager_identity_lookup": uname}))
"""


def run(args: list[str], *, data: str | None = None, timeout: int = 15) -> str:
    return subprocess.run(
        args, input=data, capture_output=True, text=True, check=True, timeout=timeout,
    ).stdout


def container(service: str) -> str:
    ids = run(["docker", "ps", "-q", "--filter", "label=com.docker.compose.project=n3wfc4",
               "--filter", f"label=com.docker.compose.service={service}"]).split()
    if len(ids) != 1 or re.fullmatch(r"[a-f0-9]{12,64}", ids[0]) is None:
        raise RuntimeError(f"{service}_container_count_invalid")
    return ids[0]


def topic_matches(pattern: str, topic: str) -> bool:
    levels = topic.split("/")
    filters = pattern.split("/")
    for index, value in enumerate(filters):
        if value == "#":
            return index == len(filters) - 1
        if index >= len(levels) or (value != "+" and value != levels[index]):
            return False
    return len(filters) == len(levels)


def manager_acl(username: str | None, topic: str) -> dict:
    from n3w_t1_core_updater_a1_policy import DYNSEC

    if not username:
        return {"identity_matched": False}
    data = json.loads(DYNSEC.read_bytes())
    client = next((entry for entry in data["clients"] if entry.get("username") == username), None)
    if client is None:
        return {"identity_matched": False}
    group_names = {item["groupname"] for item in client.get("groups", [])}
    roles = {item["rolename"] for item in client.get("roles", [])}
    for group in data.get("groups", []):
        if group.get("groupname") in group_names:
            roles.update(item["rolename"] for item in group.get("roles", []))
    matches = [
        {"topic_filter": entry["topic"], "allow": entry["allow"], "priority": entry.get("priority")}
        for role in data["roles"] if role.get("rolename") in roles
        for entry in role.get("acls", [])
        if entry.get("acltype") == "publishClientSend" and topic_matches(entry["topic"], topic)
    ]
    return {"identity_matched": True, "default_publish": data["defaultACLAccess"].get("publishClientSend"),
            "matching_rules": matches}


def ha_entities() -> list[dict]:
    from n3w_t1_core_updater_a1_policy import HA_STORAGE

    path = HA_STORAGE / "core.entity_registry"
    data = json.loads(path.read_bytes())
    return [
        {key: entry.get(key) for key in ("entity_id", "disabled_by", "hidden_by")}
        for entry in data["data"]["entities"]
        if entry.get("platform") == "mqtt"
        and str(entry.get("unique_id", "")).endswith(("_t1_manager_upgrade", "_t1_system_ota"))
    ]


def section(callback):
    try:
        return callback()
    except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError) as error:
        return {"probe_error": type(error).__name__}


def main() -> int:
    if os.geteuid() != 0:
        print(json.dumps({"status": "STOP", "reason": "root_required"}))
        return 1
    host_key = run(["ssh-keygen", "-lf", "/etc/ssh/ssh_host_ed25519_key.pub", "-E", "sha256"]).split()[1]
    if host_key != HOST_FINGERPRINT or sha256(UPDATER.read_bytes()).hexdigest() != UPDATER_SHA:
        print(json.dumps({"status": "STOP", "reason": "host_or_updater_identity_mismatch"}))
        return 1
    sys.path.insert(0, str(UPDATER))
    from n3w_t1_core_updater_product_intent import ProductIntents
    from n3w_t1_core_updater_v2_state import V2StateStore

    store = V2StateStore()
    product = ProductIntents(store)
    current = product.panel()["offers"].get("manager")
    journal = product._journal()
    request = journal["offers"].get("manager:" + OFFER)
    manager_id = container("manager")
    inside = section(lambda: json.loads(run(
        ["docker", "exec", "-i", manager_id, "python3", "-I", "-"], data=MANAGER_PROBE, timeout=20,
    )))
    manager = inside.get("report", inside)
    topic = manager.get("discovery_topic", "homeassistant" + DISCOVERY_SUFFIX)
    logs = section(lambda: subprocess.run(
        ["docker", "logs", "--since", "20m", "--tail", "1500", container("broker")],
        capture_output=True, text=True, check=True, timeout=15,
    ))
    if not isinstance(logs, dict):
        lines = (logs.stdout + "\n" + logs.stderr).splitlines()
        logs = {"publish_denials_for_button": sum(topic in line and "denied publish" in line.lower() for line in lines),
                "lines_examined": len(lines)}
    print(json.dumps({
        "status": "READ_ONLY", "observed_at_unix": int(time.time()),
        "host_offer": current, "host_request_state": request["state"] if request else None,
        "manager_image": run(["docker", "inspect", "--format", "{{.Config.Image}}", manager_id]).strip(),
        "manager_projection": manager, "broker_log_check": logs,
        "manager_discovery_acl_on_disk": section(lambda: manager_acl(inside.get("manager_identity_lookup"), topic)),
        "ha_entities": section(ha_entities),
    }, ensure_ascii=False, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
