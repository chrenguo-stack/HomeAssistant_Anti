"""Run the frozen status dispatcher with observations of disposable services."""
from pathlib import Path
import subprocess
import sys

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
ipc.serve_activated_ha_ipc(ipc.HaUsbStateStore(work / "state"), lambda: {})
