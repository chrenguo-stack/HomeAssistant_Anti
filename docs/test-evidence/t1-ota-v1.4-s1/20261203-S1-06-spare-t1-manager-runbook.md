# S1-06 备用 T1 Manager OTA 安装指令

PR #12 的 `592bdeb15b49d45c8181e84972dae7587dad2a75` 已通过 29 个 GitHub Actions 工作流。原生 ARM64 三组件运行与三镜像工件回下载、Manager A-to-B 四项作业和 HA 恢复包精确绑定均成功。本手册只覆盖 Manager 单组件的首次一键验证。执行实机写入前，需绑定本手册所列镜像、备用 T1 当前前代、签名发布和相应授权。

[Manager 验证 ZIP](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47000671087/artifacts/15669841047) · [下载备用入口](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47000671087) · [Manager A-to-B](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47000670642) · [恢复包 CI](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47000670713)

| 绑定项 | 值 |
| --- | --- |
| Manager ZIP SHA-256 | `7ecfb55c8b94e3a0b9d5688945c6ce483f63aeafdb4fa1892dd43eea6fdf3a72` |
| `manager-arm64.tar` SHA-256 | `bdce6ec84e1e81d3ba48d9d34445712fc125d9c6ee6c663188be98a10ec0294e` |
| 目标标签 | `local/greenhouse-manager:fresh-592bdeb15b49` |
| 目标 ARM64 镜像 ID | `sha256:108bef2380f4ba27ce9a4134d79bc64554ed7a2681fc6dadfa3e2ead946e39f1` |
| `recovery/manifest.json` SHA-256 | `4d8241d71c1b5637c84b19425d001d61a42dffdca6f58b78183b4e27f805e6e8` |
| `recovery/ha-recovery.pyz` SHA-256 | `8de14e2e5a63ce382dfa340e6c3d2196e36a16a64604a50a05dd6301aa50eb99` |

## 1. Mac 下载、校验并上传

用已登录的 GitHub 下载原始 ZIP。备用入口在运行页底部 **Artifacts**，选名称以 `n3w-t1-manager-ota-candidate-` 开头的文件。浏览器若自动解压，需重新保留原始 ZIP。下面键入 ZIP 的完整路径和已核实的备用 T1 SSH 目标，目标格式为 `用户名@地址`。确认 SSH 主机密钥为已登记的备用 T1 密钥。

```sh
(
  set -e
  printf 'ZIP 完整路径: '
  IFS= read -r ota_zip
  printf '备用 T1 SSH 目标: '
  IFS= read -r t1_ssh
  printf '%s\n' "$t1_ssh" | LC_ALL=C grep -Eq '^[a-zA-Z0-9][a-zA-Z0-9._-]*@[a-zA-Z0-9][a-zA-Z0-9._-]*
  printf '%s  %s\n' '7ecfb55c8b94e3a0b9d5688945c6ce483f63aeafdb4fa1892dd43eea6fdf3a72' "$ota_zip" | shasum -a 256 -c -
  stage=$(ssh -o StrictHostKeyChecking=yes "$t1_ssh" 'umask 077 && mktemp -d "$HOME/n3w-ota-592bdeb1.XXXXXXXX"')
  printf '%s\n' "$stage" | LC_ALL=C grep -Eq '^/[a-zA-Z0-9/_.-]+
  scp -o StrictHostKeyChecking=yes "$ota_zip" "${t1_ssh}:$stage/candidate.zip"
  ssh -t -o StrictHostKeyChecking=yes "$t1_ssh" "cd '$stage' && exec bash"
)
```

## 2. 在备用 T1 核验文件并采集前代

上一段最后进入备用 T1 的临时目录。以下步骤只解包到该目录，并读取运行镜像、账本、恢复文件和 systemd 状态。

```sh
(
  set -e
  umask 077
  printf '%s  %s\n' '7ecfb55c8b94e3a0b9d5688945c6ce483f63aeafdb4fa1892dd43eea6fdf3a72' candidate.zip | sha256sum --strict -c -
  mkdir payload
  python3 -I -m zipfile -e candidate.zip payload
  cd payload
  sha256sum --strict -c SHA256SUMS
  printf '%s  %s\n' '4d8241d71c1b5637c84b19425d001d61a42dffdca6f58b78183b4e27f805e6e8' recovery/manifest.json | sha256sum --strict -c -
  sudo python3 -I - "$PWD/recovery/ha-recovery.pyz" <<'PY'
import hashlib
import json
import platform
import subprocess
import sys
from pathlib import Path

pyz = Path(sys.argv[1])
assert hashlib.sha256(pyz.read_bytes()).hexdigest() == "8de14e2e5a63ce382dfa340e6c3d2196e36a16a64604a50a05dd6301aa50eb99"
assert platform.machine() in {"aarch64", "arm64"}
sys.path.insert(0, str(pyz.resolve()))
from n3w_t1_core_updater_ha_recovery_deploy import DESTINATIONS
from n3w_t1_core_updater_host import LocalHost
from n3w_t1_core_updater_product_intent import ProductIntents
from n3w_t1_core_updater_v2_state import V2StateStore

manifest = json.loads(pyz.with_name("manifest.json").read_bytes())
store = V2StateStore()
records, active = store.read_transaction_snapshot()
snapshot = LocalHost()._observe_runtime_bindings_v2()
recovery = {}
for name, relative in DESTINATIONS.items():
    path = Path("/") / relative
    if path.is_symlink() or (path.exists() and not path.is_file()):
        recovery[name] = "UNEXPECTED"
    elif not path.exists():
        recovery[name] = "MISSING"
    else:
        observed = hashlib.sha256(path.read_bytes()).hexdigest()
        recovery[name] = "MATCH" if observed == manifest["files"][name] else "DIFFERENT"
signed = store.root / "signed-releases"
units = ("n3w-t1-ha-recovery-retry.timer", "n3w-t1-ha-ota-ipc.socket")
print(json.dumps({
    "architecture": platform.machine(),
    "active_ledger": active,
    "queued_product_intent": ProductIntents(store).pending(),
    "ledger_states": {name: record.get("status") if record else None for name, record in records.items()},
    "image_binding_modes": snapshot["image_binding_modes"],
    "running": {
        name: {field: info[field] for field in ("image_ref", "image_id", "platform", "runtime_contract_sha256")}
        for name, info in snapshot["runtime"].items()
    },
    "recovery_files": recovery,
    "unit_active": {
        unit: subprocess.run(["systemctl", "is-active", unit], capture_output=True, text=True).stdout.strip()
        for unit in units
    },
    "authority_files_present": {
        name: (signed / name).is_file()
        for name in ("trust.json", "accepted-release.json", "manager-product-approval.json")
    },
}, sort_keys=True, indent=2))
PY
)
```

**本次执行停点。** 请交回最后的 JSON，供核定精确前代、运行 Manager 的一键能力和恢复程序安装方式。前代新鲜记录、目标签名发布及本设备授权齐备后才执行第三节。若预检失败，请保留第一条错误。活动账本或排队意图需要先明确其终态。恢复文件为 `DIFFERENT` 或 `UNEXPECTED` 时，由现有版本决定适用的受控替换包。

## 3. 授权后安装宿主恢复程序

适用于已确认的首次安装或现有恢复文件与候选逐字节一致的情况。已装旧版的备用 T1 走单独绑定源版本、目标版本和回退文件的升级指令。当前 ZIP 的 `install` 会拒绝不同现有文件。

在第二节临时目录执行。授权记录须包含本设备、当前前代、Manager 目标、适用的停机和宿主恢复文件回退方案。复核活动账本为空、没有排队意图和未核对的产品批准后执行。

```sh
sudo python3 -I "$PWD/payload/recovery/ha-recovery.pyz" install --manifest-sha256 4d8241d71c1b5637c84b19425d001d61a42dffdca6f58b78183b4e27f805e6e8
```

预期 `installed=true` 和 `units_started=false`。安装器启用持久化，运行态仍需按本次授权启动。确认服务启动范围后执行以下命令。

```sh
sudo systemctl start n3w-t1-ha-ota-ipc.socket n3w-t1-ha-recovery-retry.timer
sudo systemctl is-active n3w-t1-ha-ota-ipc.socket n3w-t1-ha-recovery-retry.timer
sudo systemctl is-enabled n3w-t1-ha-recovery-startup.service n3w-t1-ha-recovery-retry.timer n3w-t1-ha-ota-ipc.socket
```

若当前 Manager/HA 已激活 OTA IPC 和状态界面，使用已核验配置。若仍需激活，先运行正式恢复入口的候选激活预检。预期 `CANDIDATE_ACTIVATION_PREFLIGHT_PASS`。激活会涉及服务切换，需在适用的停机授权内执行，并要求前代 Manager 已具有一键请求能力。

```sh
sudo python3 -I "$PWD/payload/recovery/ha-recovery.pyz" check-candidate-activation --manifest-sha256 4d8241d71c1b5637c84b19425d001d61a42dffdca6f58b78183b4e27f805e6e8 &&
sudo python3 -I "$PWD/payload/recovery/ha-recovery.pyz" activate-candidate-runtime --manifest-sha256 4d8241d71c1b5637c84b19425d001d61a42dffdca6f58b78183b4e27f805e6e8
```

## 4. 批准签名候选并在 HA 点一次升级

由已批准的测试发布方在可信 HTTPS 来源准备 Ed25519 签名索引、精确清单、兼容性材料和绑定的 Manager tar。宿主管理入口配置测试信任策略、当前接受组合和到期的 Manager 批准记录。现有 ZIP 为镜像与恢复验证材料。签名清单需与本手册的 tar 摘要、实际三组件前代、测试有效期和作用域匹配后才具备安装准入。可信来源和宿主批准仍是此阶段输入。

等待已启动的宿主定时器完成签名验证和暂存。在 HA 确认“系统更新”中出现 Manager 目标 `fresh-592bdeb15b49`，只点一次相应「升级」。按钮缺失或版本、SHA-256 不匹配时停止。宿主在安装入口重新核验授权、签名、容量、镜像内容、原服务和可恢复性。升级过程持续供电，等待终态。

## 5. 验收和故障处置

```sh
sudo python3 -I /opt/n3w-t1-core-updater/ha-recovery.pyz --product-status-with-history
sudo python3 -I /opt/n3w-t1-core-updater/ha-recovery.pyz product-update manager status
```

- `COMMITTED` 且界面显示升级成功时，核查 Manager 镜像 ID 为表中目标，HA、Broker 镜像 ID 与第二节一致，确认 HA 状态、采样/MQTT 和告警恢复正常。重跑第二节中的 Python 只读探针即可获得实测镜像 ID。保存开始时间、终态、事务摘要与本次健康观察。
- `ROLLED_BACK` 时，保持设备运行并核查 Manager 已恢复前代 ID，HA、Broker 仍与前代一致，三组件健康恢复。将该次按回滚记录，交回状态输出。
- `REJECTED`、升级未开始或批准超期时，保留设备与日志，查明拒绝原因后重新核定候选。
- 正在处理、正在恢复或结果待核对时，保留现行事务和定时器，读取状态并等待接管。持续异常时提供状态和宿主日志，人工处置须先核定实际阶段与原件。

```sh
sudo journalctl -u n3w-t1-ha-recovery-retry.service -n 150 --no-pager
sudo journalctl -u n3w-t1-ha-ota-ipc.service -n 80 --no-pager
```

日志仅在授权渠道回传脱敏片段。后续 Broker 与 HA 验证需要各自的签名候选、前代检查及授权。

  printf '%s  %s\n' '7ecfb55c8b94e3a0b9d5688945c6ce483f63aeafdb4fa1892dd43eea6fdf3a72' "$ota_zip" | shasum -a 256 -c -
  stage=$(ssh -o StrictHostKeyChecking=yes "$t1_ssh" 'umask 077 && mktemp -d "$HOME/n3w-ota-592bdeb1.XXXXXXXX"')
  case "$stage" in /*) ;; *) exit 1 ;; esac
  case "$stage" in *[!a-zA-Z0-9/_.-]*) exit 1 ;; esac
  scp -o StrictHostKeyChecking=yes "$ota_zip" "$t1_ssh:$stage/candidate.zip"
  ssh -t -o StrictHostKeyChecking=yes "$t1_ssh" "cd '$stage' && exec bash"
)
```

## 2. 在备用 T1 核验文件并采集前代

上一段最后进入备用 T1 的临时目录。以下步骤只解包到该目录，并读取运行镜像、账本、恢复文件和 systemd 状态。

```sh
(
  set -e
  umask 077
  printf '%s  %s\n' '7ecfb55c8b94e3a0b9d5688945c6ce483f63aeafdb4fa1892dd43eea6fdf3a72' candidate.zip | sha256sum --strict -c -
  mkdir payload
  python3 -I -m zipfile -e candidate.zip payload
  cd payload
  sha256sum --strict -c SHA256SUMS
  printf '%s  %s\n' '4d8241d71c1b5637c84b19425d001d61a42dffdca6f58b78183b4e27f805e6e8' recovery/manifest.json | sha256sum --strict -c -
  sudo python3 -I - "$PWD/recovery/ha-recovery.pyz" <<'PY'
import hashlib
import json
import platform
import subprocess
import sys
from pathlib import Path

pyz = Path(sys.argv[1])
assert hashlib.sha256(pyz.read_bytes()).hexdigest() == "8de14e2e5a63ce382dfa340e6c3d2196e36a16a64604a50a05dd6301aa50eb99"
assert platform.machine() in {"aarch64", "arm64"}
sys.path.insert(0, str(pyz.resolve()))
from n3w_t1_core_updater_ha_recovery_deploy import DESTINATIONS
from n3w_t1_core_updater_host import LocalHost
from n3w_t1_core_updater_product_intent import ProductIntents
from n3w_t1_core_updater_v2_state import V2StateStore

manifest = json.loads(pyz.with_name("manifest.json").read_bytes())
store = V2StateStore()
records, active = store.read_transaction_snapshot()
snapshot = LocalHost()._observe_runtime_bindings_v2()
recovery = {}
for name, relative in DESTINATIONS.items():
    path = Path("/") / relative
    if path.is_symlink() or (path.exists() and not path.is_file()):
        recovery[name] = "UNEXPECTED"
    elif not path.exists():
        recovery[name] = "MISSING"
    else:
        observed = hashlib.sha256(path.read_bytes()).hexdigest()
        recovery[name] = "MATCH" if observed == manifest["files"][name] else "DIFFERENT"
signed = store.root / "signed-releases"
units = ("n3w-t1-ha-recovery-retry.timer", "n3w-t1-ha-ota-ipc.socket")
print(json.dumps({
    "architecture": platform.machine(),
    "active_ledger": active,
    "queued_product_intent": ProductIntents(store).pending(),
    "ledger_states": {name: record.get("status") if record else None for name, record in records.items()},
    "image_binding_modes": snapshot["image_binding_modes"],
    "running": {
        name: {field: info[field] for field in ("image_ref", "image_id", "platform", "runtime_contract_sha256")}
        for name, info in snapshot["runtime"].items()
    },
    "recovery_files": recovery,
    "unit_active": {
        unit: subprocess.run(["systemctl", "is-active", unit], capture_output=True, text=True).stdout.strip()
        for unit in units
    },
    "authority_files_present": {
        name: (signed / name).is_file()
        for name in ("trust.json", "accepted-release.json", "manager-product-approval.json")
    },
}, sort_keys=True, indent=2))
PY
)
```

**本次执行停点。** 请交回最后的 JSON，供核定精确前代、运行 Manager 的一键能力和恢复程序安装方式。前代新鲜记录、目标签名发布及本设备授权齐备后才执行第三节。若预检失败，请保留第一条错误。活动账本或排队意图需要先明确其终态。恢复文件为 `DIFFERENT` 或 `UNEXPECTED` 时，由现有版本决定适用的受控替换包。

## 3. 授权后安装宿主恢复程序

适用于已确认的首次安装或现有恢复文件与候选逐字节一致的情况。已装旧版的备用 T1 走单独绑定源版本、目标版本和回退文件的升级指令。当前 ZIP 的 `install` 会拒绝不同现有文件。

在第二节临时目录执行。授权记录须包含本设备、当前前代、Manager 目标、适用的停机和宿主恢复文件回退方案。复核活动账本为空、没有排队意图和未核对的产品批准后执行。

```sh
sudo python3 -I "$PWD/payload/recovery/ha-recovery.pyz" install --manifest-sha256 4d8241d71c1b5637c84b19425d001d61a42dffdca6f58b78183b4e27f805e6e8
```

预期 `installed=true` 和 `units_started=false`。安装器启用持久化，运行态仍需按本次授权启动。确认服务启动范围后执行以下命令。

```sh
sudo systemctl start n3w-t1-ha-ota-ipc.socket n3w-t1-ha-recovery-retry.timer
sudo systemctl is-active n3w-t1-ha-ota-ipc.socket n3w-t1-ha-recovery-retry.timer
sudo systemctl is-enabled n3w-t1-ha-recovery-startup.service n3w-t1-ha-recovery-retry.timer n3w-t1-ha-ota-ipc.socket
```

若当前 Manager/HA 已激活 OTA IPC 和状态界面，使用已核验配置。若仍需激活，先运行正式恢复入口的候选激活预检。预期 `CANDIDATE_ACTIVATION_PREFLIGHT_PASS`。激活会涉及服务切换，需在适用的停机授权内执行，并要求前代 Manager 已具有一键请求能力。

```sh
sudo python3 -I "$PWD/payload/recovery/ha-recovery.pyz" check-candidate-activation --manifest-sha256 4d8241d71c1b5637c84b19425d001d61a42dffdca6f58b78183b4e27f805e6e8 &&
sudo python3 -I "$PWD/payload/recovery/ha-recovery.pyz" activate-candidate-runtime --manifest-sha256 4d8241d71c1b5637c84b19425d001d61a42dffdca6f58b78183b4e27f805e6e8
```

## 4. 批准签名候选并在 HA 点一次升级

由已批准的测试发布方在可信 HTTPS 来源准备 Ed25519 签名索引、精确清单、兼容性材料和绑定的 Manager tar。宿主管理入口配置测试信任策略、当前接受组合和到期的 Manager 批准记录。现有 ZIP 为镜像与恢复验证材料。签名清单需与本手册的 tar 摘要、实际三组件前代、测试有效期和作用域匹配后才具备安装准入。可信来源和宿主批准仍是此阶段输入。

等待已启动的宿主定时器完成签名验证和暂存。在 HA 确认“系统更新”中出现 Manager 目标 `fresh-592bdeb15b49`，只点一次相应「升级」。按钮缺失或版本、SHA-256 不匹配时停止。宿主在安装入口重新核验授权、签名、容量、镜像内容、原服务和可恢复性。升级过程持续供电，等待终态。

## 5. 验收和故障处置

```sh
sudo python3 -I /opt/n3w-t1-core-updater/ha-recovery.pyz --product-status-with-history
sudo python3 -I /opt/n3w-t1-core-updater/ha-recovery.pyz product-update manager status
```

- `COMMITTED` 且界面显示升级成功时，核查 Manager 镜像 ID 为表中目标，HA、Broker 镜像 ID 与第二节一致，确认 HA 状态、采样/MQTT 和告警恢复正常。重跑第二节中的 Python 只读探针即可获得实测镜像 ID。保存开始时间、终态、事务摘要与本次健康观察。
- `ROLLED_BACK` 时，保持设备运行并核查 Manager 已恢复前代 ID，HA、Broker 仍与前代一致，三组件健康恢复。将该次按回滚记录，交回状态输出。
- `REJECTED`、升级未开始或批准超期时，保留设备与日志，查明拒绝原因后重新核定候选。
- 正在处理、正在恢复或结果待核对时，保留现行事务和定时器，读取状态并等待接管。持续异常时提供状态和宿主日志，人工处置须先核定实际阶段与原件。

```sh
sudo journalctl -u n3w-t1-ha-recovery-retry.service -n 150 --no-pager
sudo journalctl -u n3w-t1-ha-ota-ipc.service -n 80 --no-pager
```

日志仅在授权渠道回传脱敏片段。后续 Broker 与 HA 验证需要各自的签名候选、前代检查及授权。

  scp -o StrictHostKeyChecking=yes "$ota_zip" "$t1_ssh:$stage/candidate.zip"
  ssh -t -o StrictHostKeyChecking=yes "$t1_ssh" "cd '$stage' && exec bash"
)
```

## 2. 在备用 T1 核验文件并采集前代

上一段最后进入备用 T1 的临时目录。以下步骤只解包到该目录，并读取运行镜像、账本、恢复文件和 systemd 状态。

```sh
(
  set -e
  umask 077
  printf '%s  %s\n' '7ecfb55c8b94e3a0b9d5688945c6ce483f63aeafdb4fa1892dd43eea6fdf3a72' candidate.zip | sha256sum --strict -c -
  mkdir payload
  python3 -I -m zipfile -e candidate.zip payload
  cd payload
  sha256sum --strict -c SHA256SUMS
  printf '%s  %s\n' '4d8241d71c1b5637c84b19425d001d61a42dffdca6f58b78183b4e27f805e6e8' recovery/manifest.json | sha256sum --strict -c -
  sudo python3 -I - "$PWD/recovery/ha-recovery.pyz" <<'PY'
import hashlib
import json
import platform
import subprocess
import sys
from pathlib import Path

pyz = Path(sys.argv[1])
assert hashlib.sha256(pyz.read_bytes()).hexdigest() == "8de14e2e5a63ce382dfa340e6c3d2196e36a16a64604a50a05dd6301aa50eb99"
assert platform.machine() in {"aarch64", "arm64"}
sys.path.insert(0, str(pyz.resolve()))
from n3w_t1_core_updater_ha_recovery_deploy import DESTINATIONS
from n3w_t1_core_updater_host import LocalHost
from n3w_t1_core_updater_product_intent import ProductIntents
from n3w_t1_core_updater_v2_state import V2StateStore

manifest = json.loads(pyz.with_name("manifest.json").read_bytes())
store = V2StateStore()
records, active = store.read_transaction_snapshot()
snapshot = LocalHost()._observe_runtime_bindings_v2()
recovery = {}
for name, relative in DESTINATIONS.items():
    path = Path("/") / relative
    if path.is_symlink() or (path.exists() and not path.is_file()):
        recovery[name] = "UNEXPECTED"
    elif not path.exists():
        recovery[name] = "MISSING"
    else:
        observed = hashlib.sha256(path.read_bytes()).hexdigest()
        recovery[name] = "MATCH" if observed == manifest["files"][name] else "DIFFERENT"
signed = store.root / "signed-releases"
units = ("n3w-t1-ha-recovery-retry.timer", "n3w-t1-ha-ota-ipc.socket")
print(json.dumps({
    "architecture": platform.machine(),
    "active_ledger": active,
    "queued_product_intent": ProductIntents(store).pending(),
    "ledger_states": {name: record.get("status") if record else None for name, record in records.items()},
    "image_binding_modes": snapshot["image_binding_modes"],
    "running": {
        name: {field: info[field] for field in ("image_ref", "image_id", "platform", "runtime_contract_sha256")}
        for name, info in snapshot["runtime"].items()
    },
    "recovery_files": recovery,
    "unit_active": {
        unit: subprocess.run(["systemctl", "is-active", unit], capture_output=True, text=True).stdout.strip()
        for unit in units
    },
    "authority_files_present": {
        name: (signed / name).is_file()
        for name in ("trust.json", "accepted-release.json", "manager-product-approval.json")
    },
}, sort_keys=True, indent=2))
PY
)
```

**本次执行停点。** 请交回最后的 JSON，供核定精确前代、运行 Manager 的一键能力和恢复程序安装方式。前代新鲜记录、目标签名发布及本设备授权齐备后才执行第三节。若预检失败，请保留第一条错误。活动账本或排队意图需要先明确其终态。恢复文件为 `DIFFERENT` 或 `UNEXPECTED` 时，由现有版本决定适用的受控替换包。

## 3. 授权后安装宿主恢复程序

适用于已确认的首次安装或现有恢复文件与候选逐字节一致的情况。已装旧版的备用 T1 走单独绑定源版本、目标版本和回退文件的升级指令。当前 ZIP 的 `install` 会拒绝不同现有文件。

在第二节临时目录执行。授权记录须包含本设备、当前前代、Manager 目标、适用的停机和宿主恢复文件回退方案。复核活动账本为空、没有排队意图和未核对的产品批准后执行。

```sh
sudo python3 -I "$PWD/payload/recovery/ha-recovery.pyz" install --manifest-sha256 4d8241d71c1b5637c84b19425d001d61a42dffdca6f58b78183b4e27f805e6e8
```

预期 `installed=true` 和 `units_started=false`。安装器启用持久化，运行态仍需按本次授权启动。确认服务启动范围后执行以下命令。

```sh
sudo systemctl start n3w-t1-ha-ota-ipc.socket n3w-t1-ha-recovery-retry.timer
sudo systemctl is-active n3w-t1-ha-ota-ipc.socket n3w-t1-ha-recovery-retry.timer
sudo systemctl is-enabled n3w-t1-ha-recovery-startup.service n3w-t1-ha-recovery-retry.timer n3w-t1-ha-ota-ipc.socket
```

若当前 Manager/HA 已激活 OTA IPC 和状态界面，使用已核验配置。若仍需激活，先运行正式恢复入口的候选激活预检。预期 `CANDIDATE_ACTIVATION_PREFLIGHT_PASS`。激活会涉及服务切换，需在适用的停机授权内执行，并要求前代 Manager 已具有一键请求能力。

```sh
sudo python3 -I "$PWD/payload/recovery/ha-recovery.pyz" check-candidate-activation --manifest-sha256 4d8241d71c1b5637c84b19425d001d61a42dffdca6f58b78183b4e27f805e6e8 &&
sudo python3 -I "$PWD/payload/recovery/ha-recovery.pyz" activate-candidate-runtime --manifest-sha256 4d8241d71c1b5637c84b19425d001d61a42dffdca6f58b78183b4e27f805e6e8
```

## 4. 批准签名候选并在 HA 点一次升级

由已批准的测试发布方在可信 HTTPS 来源准备 Ed25519 签名索引、精确清单、兼容性材料和绑定的 Manager tar。宿主管理入口配置测试信任策略、当前接受组合和到期的 Manager 批准记录。现有 ZIP 为镜像与恢复验证材料。签名清单需与本手册的 tar 摘要、实际三组件前代、测试有效期和作用域匹配后才具备安装准入。可信来源和宿主批准仍是此阶段输入。

等待已启动的宿主定时器完成签名验证和暂存。在 HA 确认“系统更新”中出现 Manager 目标 `fresh-592bdeb15b49`，只点一次相应「升级」。按钮缺失或版本、SHA-256 不匹配时停止。宿主在安装入口重新核验授权、签名、容量、镜像内容、原服务和可恢复性。升级过程持续供电，等待终态。

## 5. 验收和故障处置

```sh
sudo python3 -I /opt/n3w-t1-core-updater/ha-recovery.pyz --product-status-with-history
sudo python3 -I /opt/n3w-t1-core-updater/ha-recovery.pyz product-update manager status
```

- `COMMITTED` 且界面显示升级成功时，核查 Manager 镜像 ID 为表中目标，HA、Broker 镜像 ID 与第二节一致，确认 HA 状态、采样/MQTT 和告警恢复正常。重跑第二节中的 Python 只读探针即可获得实测镜像 ID。保存开始时间、终态、事务摘要与本次健康观察。
- `ROLLED_BACK` 时，保持设备运行并核查 Manager 已恢复前代 ID，HA、Broker 仍与前代一致，三组件健康恢复。将该次按回滚记录，交回状态输出。
- `REJECTED`、升级未开始或批准超期时，保留设备与日志，查明拒绝原因后重新核定候选。
- 正在处理、正在恢复或结果待核对时，保留现行事务和定时器，读取状态并等待接管。持续异常时提供状态和宿主日志，人工处置须先核定实际阶段与原件。

```sh
sudo journalctl -u n3w-t1-ha-recovery-retry.service -n 150 --no-pager
sudo journalctl -u n3w-t1-ha-ota-ipc.service -n 80 --no-pager
```

日志仅在授权渠道回传脱敏片段。后续 Broker 与 HA 验证需要各自的签名候选、前代检查及授权。

  printf '%s  %s\n' '7ecfb55c8b94e3a0b9d5688945c6ce483f63aeafdb4fa1892dd43eea6fdf3a72' "$ota_zip" | shasum -a 256 -c -
  stage=$(ssh -o StrictHostKeyChecking=yes "$t1_ssh" 'umask 077 && mktemp -d "$HOME/n3w-ota-592bdeb1.XXXXXXXX"')
  case "$stage" in /*) ;; *) exit 1 ;; esac
  case "$stage" in *[!a-zA-Z0-9/_.-]*) exit 1 ;; esac
  scp -o StrictHostKeyChecking=yes "$ota_zip" "$t1_ssh:$stage/candidate.zip"
  ssh -t -o StrictHostKeyChecking=yes "$t1_ssh" "cd '$stage' && exec bash"
)
```

## 2. 在备用 T1 核验文件并采集前代

上一段最后进入备用 T1 的临时目录。以下步骤只解包到该目录，并读取运行镜像、账本、恢复文件和 systemd 状态。

```sh
(
  set -e
  umask 077
  printf '%s  %s\n' '7ecfb55c8b94e3a0b9d5688945c6ce483f63aeafdb4fa1892dd43eea6fdf3a72' candidate.zip | sha256sum --strict -c -
  mkdir payload
  python3 -I -m zipfile -e candidate.zip payload
  cd payload
  sha256sum --strict -c SHA256SUMS
  printf '%s  %s\n' '4d8241d71c1b5637c84b19425d001d61a42dffdca6f58b78183b4e27f805e6e8' recovery/manifest.json | sha256sum --strict -c -
  sudo python3 -I - "$PWD/recovery/ha-recovery.pyz" <<'PY'
import hashlib
import json
import platform
import subprocess
import sys
from pathlib import Path

pyz = Path(sys.argv[1])
assert hashlib.sha256(pyz.read_bytes()).hexdigest() == "8de14e2e5a63ce382dfa340e6c3d2196e36a16a64604a50a05dd6301aa50eb99"
assert platform.machine() in {"aarch64", "arm64"}
sys.path.insert(0, str(pyz.resolve()))
from n3w_t1_core_updater_ha_recovery_deploy import DESTINATIONS
from n3w_t1_core_updater_host import LocalHost
from n3w_t1_core_updater_product_intent import ProductIntents
from n3w_t1_core_updater_v2_state import V2StateStore

manifest = json.loads(pyz.with_name("manifest.json").read_bytes())
store = V2StateStore()
records, active = store.read_transaction_snapshot()
snapshot = LocalHost()._observe_runtime_bindings_v2()
recovery = {}
for name, relative in DESTINATIONS.items():
    path = Path("/") / relative
    if path.is_symlink() or (path.exists() and not path.is_file()):
        recovery[name] = "UNEXPECTED"
    elif not path.exists():
        recovery[name] = "MISSING"
    else:
        observed = hashlib.sha256(path.read_bytes()).hexdigest()
        recovery[name] = "MATCH" if observed == manifest["files"][name] else "DIFFERENT"
signed = store.root / "signed-releases"
units = ("n3w-t1-ha-recovery-retry.timer", "n3w-t1-ha-ota-ipc.socket")
print(json.dumps({
    "architecture": platform.machine(),
    "active_ledger": active,
    "queued_product_intent": ProductIntents(store).pending(),
    "ledger_states": {name: record.get("status") if record else None for name, record in records.items()},
    "image_binding_modes": snapshot["image_binding_modes"],
    "running": {
        name: {field: info[field] for field in ("image_ref", "image_id", "platform", "runtime_contract_sha256")}
        for name, info in snapshot["runtime"].items()
    },
    "recovery_files": recovery,
    "unit_active": {
        unit: subprocess.run(["systemctl", "is-active", unit], capture_output=True, text=True).stdout.strip()
        for unit in units
    },
    "authority_files_present": {
        name: (signed / name).is_file()
        for name in ("trust.json", "accepted-release.json", "manager-product-approval.json")
    },
}, sort_keys=True, indent=2))
PY
)
```

**本次执行停点。** 请交回最后的 JSON，供核定精确前代、运行 Manager 的一键能力和恢复程序安装方式。前代新鲜记录、目标签名发布及本设备授权齐备后才执行第三节。若预检失败，请保留第一条错误。活动账本或排队意图需要先明确其终态。恢复文件为 `DIFFERENT` 或 `UNEXPECTED` 时，由现有版本决定适用的受控替换包。

## 3. 授权后安装宿主恢复程序

适用于已确认的首次安装或现有恢复文件与候选逐字节一致的情况。已装旧版的备用 T1 走单独绑定源版本、目标版本和回退文件的升级指令。当前 ZIP 的 `install` 会拒绝不同现有文件。

在第二节临时目录执行。授权记录须包含本设备、当前前代、Manager 目标、适用的停机和宿主恢复文件回退方案。复核活动账本为空、没有排队意图和未核对的产品批准后执行。

```sh
sudo python3 -I "$PWD/payload/recovery/ha-recovery.pyz" install --manifest-sha256 4d8241d71c1b5637c84b19425d001d61a42dffdca6f58b78183b4e27f805e6e8
```

预期 `installed=true` 和 `units_started=false`。安装器启用持久化，运行态仍需按本次授权启动。确认服务启动范围后执行以下命令。

```sh
sudo systemctl start n3w-t1-ha-ota-ipc.socket n3w-t1-ha-recovery-retry.timer
sudo systemctl is-active n3w-t1-ha-ota-ipc.socket n3w-t1-ha-recovery-retry.timer
sudo systemctl is-enabled n3w-t1-ha-recovery-startup.service n3w-t1-ha-recovery-retry.timer n3w-t1-ha-ota-ipc.socket
```

若当前 Manager/HA 已激活 OTA IPC 和状态界面，使用已核验配置。若仍需激活，先运行正式恢复入口的候选激活预检。预期 `CANDIDATE_ACTIVATION_PREFLIGHT_PASS`。激活会涉及服务切换，需在适用的停机授权内执行，并要求前代 Manager 已具有一键请求能力。

```sh
sudo python3 -I "$PWD/payload/recovery/ha-recovery.pyz" check-candidate-activation --manifest-sha256 4d8241d71c1b5637c84b19425d001d61a42dffdca6f58b78183b4e27f805e6e8 &&
sudo python3 -I "$PWD/payload/recovery/ha-recovery.pyz" activate-candidate-runtime --manifest-sha256 4d8241d71c1b5637c84b19425d001d61a42dffdca6f58b78183b4e27f805e6e8
```

## 4. 批准签名候选并在 HA 点一次升级

由已批准的测试发布方在可信 HTTPS 来源准备 Ed25519 签名索引、精确清单、兼容性材料和绑定的 Manager tar。宿主管理入口配置测试信任策略、当前接受组合和到期的 Manager 批准记录。现有 ZIP 为镜像与恢复验证材料。签名清单需与本手册的 tar 摘要、实际三组件前代、测试有效期和作用域匹配后才具备安装准入。可信来源和宿主批准仍是此阶段输入。

等待已启动的宿主定时器完成签名验证和暂存。在 HA 确认“系统更新”中出现 Manager 目标 `fresh-592bdeb15b49`，只点一次相应「升级」。按钮缺失或版本、SHA-256 不匹配时停止。宿主在安装入口重新核验授权、签名、容量、镜像内容、原服务和可恢复性。升级过程持续供电，等待终态。

## 5. 验收和故障处置

```sh
sudo python3 -I /opt/n3w-t1-core-updater/ha-recovery.pyz --product-status-with-history
sudo python3 -I /opt/n3w-t1-core-updater/ha-recovery.pyz product-update manager status
```

- `COMMITTED` 且界面显示升级成功时，核查 Manager 镜像 ID 为表中目标，HA、Broker 镜像 ID 与第二节一致，确认 HA 状态、采样/MQTT 和告警恢复正常。重跑第二节中的 Python 只读探针即可获得实测镜像 ID。保存开始时间、终态、事务摘要与本次健康观察。
- `ROLLED_BACK` 时，保持设备运行并核查 Manager 已恢复前代 ID，HA、Broker 仍与前代一致，三组件健康恢复。将该次按回滚记录，交回状态输出。
- `REJECTED`、升级未开始或批准超期时，保留设备与日志，查明拒绝原因后重新核定候选。
- 正在处理、正在恢复或结果待核对时，保留现行事务和定时器，读取状态并等待接管。持续异常时提供状态和宿主日志，人工处置须先核定实际阶段与原件。

```sh
sudo journalctl -u n3w-t1-ha-recovery-retry.service -n 150 --no-pager
sudo journalctl -u n3w-t1-ha-ota-ipc.service -n 80 --no-pager
```

日志仅在授权渠道回传脱敏片段。后续 Broker 与 HA 验证需要各自的签名候选、前代检查及授权。

## 现有 BOTA09.2 恢复程序的受控替换

操作员预检报告有四个不同的文件。此设备分支应使用受控替换检查。备用 T1 完成第 2 节后，在原 `n3w-ota-592bdeb1.*` 临时目录使用已下载的 `spare_recovery_replacement.py`。工具 SHA-256 为 `94dd4c718c027e11d534ccc1133224c4792af9f67edc6020507f497f4ef58c42`。[固定源码文件](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/06697a37d0d247098e85203a9710fd05d61f1950/tools/execution_packages/n3w/t1_ota_s1_06/spare_recovery_replacement.py)

```sh
printf '%s  %s\n' '94dd4c718c027e11d534ccc1133224c4792af9f67edc6020507f497f4ef58c42' spare_recovery_replacement.py | sha256sum --strict -c - &&
python3 -I ./spare_recovery_replacement.py check --recovery-dir "$PWD/payload/recovery"
```

交回 `PREDECESSOR_MATCH` 或 `PREDECESSOR_DRIFT` 的完整 JSON。该命令核对备用 T1 主机公钥指纹、健康前代、无活动和排队事务及 13 个恢复文件。它会同时输出四个不同文件的现行、历史和目标摘要。用户已上传的目标包可继续使用。

现场检查通过后，单次授权文件才可用于 `apply`。工具在宿主事务锁内重核全部前置条件，保存并回读四个原文件，暂停 OTA 定时器和 IPC，原子发布每个文件，重载 systemd 并恢复 OTA 控制单元。写入中途可捕获的错误会回退至经验证的原件。进程被强制终止或掉电时，使用同一原件备份和另行批准的 `restore`，前提为实机健康、账本仍空和现行文件均可识别。此阶段结束后才配置测试签名材料和中间 Manager 的安装准入。[中间 Manager ZIP](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47008340676/artifacts/15672692977)
