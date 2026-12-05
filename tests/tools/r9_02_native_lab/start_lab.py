"""Bootstrap the disposable HA and Mosquitto services for the ARM64 browser lab."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import urlopen


def docker(*args, timeout=180):
    return subprocess.run(["docker", *args], check=True, capture_output=True, text=True, timeout=timeout)


def start(repo, work):
    broker_config = work / "broker"
    broker_config.mkdir()
    ha = Path(os.environ["R902_NATIVE_HA_CONFIG"])
    (ha / ".storage").mkdir(parents=True)
    (ha / "configuration.yaml").write_text(
        "homeassistant:\n  name: R9-02 isolated HA\n  time_zone: Asia/Singapore\n"
        "frontend:\nconfig:\nlovelace:\nhistory:\n"
    )
    original = repo / "infra/compose/c06b2c-history-projection-e2e/homeassistant/core.config_entries.template.json"
    entries = json.loads(original.read_bytes())
    mqtt = entries["data"]["entries"][0]
    mqtt["data"] = {"broker": "broker", "port": 1883, "username": "ha",
                    "password": os.environ["R902_MQTT_PASSWORD"]}
    entries["data"]["entries"] = [mqtt]
    (ha / ".storage/core.config_entries").write_text(json.dumps(entries))
    (broker_config / "mosquitto.conf").write_text(
        "listener 1883\nallow_anonymous false\npassword_file /mosquitto/config/passwords\npersistence false\n"
    )

    broker_image = os.environ["R902_NATIVE_BROKER_A"]
    user = f"{os.getuid()}:{os.getgid()}"
    docker("run", "--rm", "--network", "none", "--user", user,
           "-v", f"{broker_config}:/config", "-e", "R902_MQTT_PASSWORD", "--entrypoint", "sh", broker_image,
           "-ec", 'mosquitto_passwd -b -c /config/passwords ha "$R902_MQTT_PASSWORD"; '
           'mosquitto_passwd -b /config/passwords manager "$R902_MQTT_PASSWORD"; '
           'mosquitto_passwd -b /config/passwords observer "$R902_MQTT_PASSWORD"')
    docker("network", "create", "n3w-r902-network")
    docker("run", "-d", "--name", "n3w-r902-broker", "--network", "n3w-r902-network", "--network-alias", "broker",
           "-p", "127.0.0.1:31883:1883", "--user", user, "-v", f"{broker_config}:/mosquitto/config:ro",
           broker_image, "mosquitto", "-c", "/mosquitto/config/mosquitto.conf")
    docker("run", "-d", "--name", "n3w-r902-ha", "--network", "n3w-r902-network",
           "-p", "127.0.0.1:38123:8123", "-v", f"{ha}:/config", os.environ["R902_NATIVE_HA_A"])
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        try:
            with urlopen("http://127.0.0.1:38123/api/onboarding", timeout=2) as response:
                assert response.status == 200
                return
        except (URLError, ConnectionResetError, TimeoutError):
            time.sleep(.25)
    raise AssertionError("Home Assistant onboarding endpoint did not start")


if __name__ == "__main__":
    start(Path(sys.argv[1]), Path(sys.argv[2]))
