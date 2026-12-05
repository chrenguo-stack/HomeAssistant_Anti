"""Run R9-02 host-adapter calls against disposable ARM64 business containers."""
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

from test_n3w_t1_core_updater_a2 import FakeHost, baseline, target
from test_n3w_ha_mqtt_bootstrap_isolated_runtime import REGISTER_FIXTURE_NODE


BUSINESS_NAME = "n3w-r902-business-manager"
NETWORK = "n3w-r902-network"
HA_NAME = "n3w-r902-ha"
BROKER_NAME = "n3w-r902-broker"

START_MANAGER = '''
import hashlib
import logging
import os
from pathlib import Path

from greenhouse_manager.bootstrap.fresh_product_state import create_fresh_state
from greenhouse_manager.runtime.config import Settings
from greenhouse_manager.runtime.n3w_manager_runtime_wiring import build_manager_mqtt_service

logging.basicConfig(level=logging.INFO)
root = Path("/state")
system = "r9-business"
if not (root / "manager").exists():
    for name in ("manager", "n3w"):
        (root / name).mkdir(mode=0o700)
    create_fresh_state(root / "manager", root / "n3w",
                       expected_system_id_sha256=hashlib.sha256(system.encode()).hexdigest())
socket_dir = Path("/tmp/r902-business")
socket_dir.mkdir(mode=0o700)
service = build_manager_mqtt_service(Settings(
    system_id=system, mqtt_host="broker", mqtt_port=1883, mqtt_username="manager",
    mqtt_password=os.environ["R902_MQTT_PASSWORD"], mqtt_client_id="r902-business-manager",
    mqtt_tls=False, ha_discovery_enabled=False, n3w_runtime_enabled=True,
    pairing_db_path=str(root / "manager/manager-state.sqlite3"),
    n3w_replay_db_path=str(root / "n3w/replay.sqlite3"),
    n3w_relay_authorization_db_path=str(root / "n3w/relay-authorization.sqlite3"),
    n3w_relay_key_dir=str(root / "n3w/relay-keys"),
    n3w_pairing_socket_path=str(socket_dir / "pairing.sock"),
))
service.run()
'''


def docker(*args, check=True):
    return subprocess.run(["docker", "--host=unix:///var/run/docker.sock", *args],
                          capture_output=True, text=True, check=check, timeout=45)


def inspected(name):
    return json.loads(docker("inspect", name).stdout)[0]


def image_id(reference):
    return docker("image", "inspect", reference, "--format", "{{.Id}}").stdout.strip()


def await_ready(fn, duration=45):
    deadline = time.monotonic() + duration
    while time.monotonic() < deadline:
        if fn():
            return
        time.sleep(0.25)
    raise AssertionError("fixture container did not become ready")


class NativeManagerHost(FakeHost):
    def __init__(self, state: Path):
        super().__init__()
        self.state = state
        state.mkdir(mode=0o700)
        self.bindings = {
            "manager": os.environ["R902_NATIVE_MANAGER_A"],
            "homeassistant": os.environ["R902_NATIVE_HA_A"],
            "broker": os.environ["R902_NATIVE_BROKER_A"],
        }
        self.image_ids = {image: image_id(image) for image in (
            *self.bindings.values(), os.environ["R902_NATIVE_MANAGER_B"],
        )}
        self.peer_before = self.peer_identity()
        self.start_business()
        self.record_registration("node_ci_receipt", "00000000000a", "40")
        assert self.registrations() == ["node_ci_receipt"]

    def configure_target(self, package: Path):
        binding = json.loads((package / "package-binding.json").read_bytes())
        frozen = json.loads((package / "manager-target-v2.json").read_bytes())
        payload = (package / "greenhouse-manager-arm64.tar").read_bytes()
        assert hashlib.sha256(payload).hexdigest() == frozen["target_archive_sha256"]
        target_ref = os.environ["R902_NATIVE_MANAGER_B"]
        assert target_ref == frozen["target_image_ref"]
        assert self.image_ids[target_ref] == binding["manager_build_image_id"]
        proposal = replace(
            target("manager", frozen["target_archive_sha256"]), target_image_ref=target_ref,
            expected_predecessor_image_ref=self.bindings["manager"], artifact_identity=frozen["artifact_identity"],
        )
        return replace(baseline(), stack_images=dict(self.bindings)), proposal, payload

    def start_business(self):
        docker("run", "-d", "--name", BUSINESS_NAME, "--network", NETWORK,
               "--user", f"{os.getuid()}:{os.getgid()}", "-v", f"{self.state}:/state",
               "-e", "R902_MQTT_PASSWORD", "--entrypoint", "python",
               self.bindings["manager"], "-c", START_MANAGER)
        def mqtt_ready():
            runtime = inspected(BUSINESS_NAME)
            if not runtime["State"]["Running"]:
                logs = docker("logs", "--tail", "20", BUSINESS_NAME)
                raise AssertionError(f"Business Manager exited before MQTT readiness: {logs.stderr}")
            return "Subscribed to" in docker("logs", BUSINESS_NAME).stderr

        await_ready(mqtt_ready)
        runtime = inspected(BUSINESS_NAME)
        assert runtime["State"]["Running"] and runtime["Image"] == self.image_ids[self.bindings["manager"]]

    def quiesce_component(self, component):
        super().quiesce_component(component)
        assert component == "manager"
        docker("stop", "-t", "8", BUSINESS_NAME)
        docker("rm", BUSINESS_NAME)

    def activate_component(self, component):
        super().activate_component(component)
        assert component == "manager"
        self.start_business()

    def peer_identity(self):
        return tuple((inspected(name)["Id"], inspected(name)["Image"]) for name in (HA_NAME, BROKER_NAME))

    def record_registration(self, node, hardware_suffix, pairing_suffix):
        script = REGISTER_FIXTURE_NODE.replace("00000000000a", hardware_suffix).replace(
            "c83aeb0d-8f48-4a39-a34b-ea584a588475", f"c83aeb0d-8f48-4a39-a34b-ea584a5884{pairing_suffix}",
        ).replace("/tmp/n3w-ota-fixture", "/state")
        docker("exec", BUSINESS_NAME, "python", "-I", "-c", script, node)

    def registrations(self):
        result = docker(
            "exec", BUSINESS_NAME, "python", "-c",
            "import json, sqlite3; "
            "c=sqlite3.connect('file:/state/manager/manager-state.sqlite3?mode=ro',uri=True); "
            "print(json.dumps(sorted(row[0] for row in c.execute("
            "'select node_id from registrations where node_id is not null'))))",
        )
        return json.loads(result.stdout)

    def check_committed_business(self):
        assert self.peer_identity() == self.peer_before
        assert self.bindings["manager"] == os.environ["R902_NATIVE_MANAGER_B"]
        assert inspected(BUSINESS_NAME)["Image"] == self.image_ids[self.bindings["manager"]]
        assert self.registrations() == ["node_ci_receipt"]
        self.record_registration("node_r902_new", "00000000000b", "41")
        assert self.registrations() == ["node_ci_receipt", "node_r902_new"]

    def check_peers_after_host_lab(self, peers):
        assert self.peer_identity() == self.peer_before
        for component, container in (("manager", BUSINESS_NAME), ("broker", BROKER_NAME)):
            runtime = inspected(container)
            assert runtime["State"]["Running"] and runtime["Image"] == peers[component][1]

    def check_failed_ha_candidate(self, current):
        business = inspected(BUSINESS_NAME)
        broker = inspected(BROKER_NAME)
        ha = inspected(HA_NAME)
        ledger_before = current.read_bytes()
        config = Path(os.environ["R902_NATIVE_HA_CONFIG"])
        def mqtt_entry():
            script = (
                "import json; "
                "entries=json.load(open('/config/.storage/core.config_entries'))['data']['entries']; "
                "print(next(item['entry_id'] for item in entries if item['domain'] == 'mqtt'))"
            )
            return docker("exec", HA_NAME, "python", "-c", script).stdout.strip()

        entry_before = mqtt_entry()
        docker("stop", "-t", "12", HA_NAME)
        docker("rm", HA_NAME)
        candidate = os.environ["R902_NATIVE_HA_B"]
        docker("run", "--name", HA_NAME, "--network", NETWORK, "--entrypoint", "/bin/false",
               "-v", f"{config}:/config", candidate, check=False)
        failed = inspected(HA_NAME)
        assert failed["Image"] == image_id(candidate)
        assert failed["State"]["Status"] == "exited" and failed["State"]["ExitCode"] != 0
        docker("rm", HA_NAME)
        docker("run", "-d", "--name", HA_NAME, "--network", NETWORK, "-p", "127.0.0.1:38123:8123",
               "-v", f"{config}:/config", self.bindings["homeassistant"])
        from urllib.error import URLError
        from urllib.request import urlopen

        def ready():
            try:
                with urlopen("http://127.0.0.1:38123/auth/providers", timeout=2) as reply:
                    return reply.status == 200
            except (URLError, ConnectionResetError, TimeoutError):
                return False

        await_ready(ready, duration=120)
        restored = inspected(HA_NAME)
        assert restored["State"]["Running"] and restored["Image"] == ha["Image"]
        assert mqtt_entry() == entry_before
        assert inspected(BUSINESS_NAME)["Id"] == business["Id"]
        assert inspected(BROKER_NAME)["Id"] == broker["Id"]
        assert self.registrations() == ["node_ci_receipt", "node_r902_new"]
        assert current.read_bytes() == ledger_before
        return failed["Image"], restored["Image"]
