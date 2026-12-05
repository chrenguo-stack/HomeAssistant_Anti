"""Run the frozen status dispatcher with observations of disposable services."""
import os
from pathlib import Path
import subprocess
import sys
import time

import n3w_t1_core_updater_ha_ipc as ipc


def running_components(_host):
    output = {}
    for name in ("manager", "homeassistant", "broker"):
        status = subprocess.run(
            ["systemctl", "is-active", "--quiet", f"n3w-r903-lab-{name}.service"], check=False,
        )
        output[name] = [f"local/lab/{name}:fixture"] if status.returncode == 0 else []
    return output


ipc.LocalHost.running_component_images = running_components
work = Path(sys.argv[1])
runtime = ipc.HaUsbIpcExecutor(store=ipc.HaUsbStateStore(work / "state"), admission_resolver=None)
server = ipc.UnixSocketHaOtaServer(
    dispatcher=ipc.HaUsbIpcDispatcher(runtime), path=work / "status.sock", expected_peer_uid=999, mode=0o660,
)
server.start()
os.chown(server.path, 0, 999)
while server.is_alive:
    time.sleep(0.5)
raise RuntimeError("frozen IPC dispatcher stopped")
