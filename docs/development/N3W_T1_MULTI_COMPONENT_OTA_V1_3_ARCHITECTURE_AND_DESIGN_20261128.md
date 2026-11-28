# N3-W T1 Core Stack OTA V1.3 — 多组件整套提交详细设计文档 (2026-11-28)

```text
DOCUMENT_STATUS=DESIGN_DRAFT_FOR_REVIEW
STAGE_ID=N3W_T1_CORE_STACK_OTA_V1_3_MULTI_COMPONENT_OTA
TARGET_REPOSITORY=chrenguo-stack/HomeAssistant_Anti
BRANCH=feat/t1-multi-component-ota-v1-3-20261128
BASE_BRANCH=feat/t1-broker-ota-v1-3-20261127
BASE_HANDOFF_HEAD=973c7de
CONVERGED_PRODUCT_SOURCE_HEAD=626f6c80a650ba58f96d69a510a03090df7ae8d8
LIVE_RECOVERY_PYZ_SHA256=6d49417ee2917cfc17c85ef3032e1ae4dfbd17e2d95751bead970bb4fca94686
PRODUCT_ARCHITECTURE_AUTHORITY=docs/development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.3_20261123.md
ROADMAP_HANDOFF_AUTHORITY=docs/development/N3W_T1_CORE_STACK_OTA_V1_3_POST_BROKER_ROADMAP_AND_NEW_CHAT_HANDOFF_20261128.md
LIVE_T1_MUTATION=false
PRODUCTION_ROLLOUT_AUTHORIZED=false
```

---

## 1. 目标、范围与非目标

### 1.1 设计目标
在已完成并物理验收的三套单组件能力（Manager Generic V2、Home Assistant V1.3 `R8V13-14 CLOSED_PASS`、Broker V1.3 `BOTA-09 CLOSED_PASS`）基础上，完成 **T1_Core_Stack OTA V1.3 多组件整套提交（Stack Release OTA）** 的工程详细设计：
- 以“已批准的三组件兼容组合（`StackRelease`）”作为单一发布与事务单位，仅替换确需变更的组件；
- 按固定依赖顺序（`broker -> manager -> homeassistant`）逐组件切换，单组件通过仅记录阶段进展，**整套按影响验收通过后一次原子提交**；
- 任一后续组件切换或整套验收失败（以及中途 `SIGKILL` / 真实断电重启）时，宿主自治按依赖逆序（`homeassistant -> manager -> broker`）回滚全部已动组件与数据至升级前完整兼容组合；
- 严格执行 V1.3 双终态合同（对外仅 `SUCCESS` / `FAILURE`）与 §5.1 恢复/观察强制解耦，同时彻底修复全新出厂设备的 systemd `ConditionPathExists=|` 恢复触发与跨事务互斥缺口。

### 1.2 本阶段范围内（Stage S1 `MOTA-01`–`MOTA-09`）
- 统一多组件事务状态机（`stack-upgrade.json`，schema `gh.n3w-t1-core-updater-stack-transaction/1`，阶段 `S0`–`S9A`/`S9B`）与 5 文件全覆盖跨组件互斥锁。
- 两条按组件组合精准分流的介质与动态容量策略：
  - `LOCAL_ONLY`（仅含 `broker + manager`，不含 HA 镜像变更）：纯本机 `/` 逐动作动态容量准入，**不要求 U 盘**。
  - `USB_REQUIRED`（含 HA 镜像变更：`broker + homeassistant`、`manager + homeassistant`、`broker + manager + homeassistant`）：强制绑定 16GB/14GiB U 盘 + 逐动作动态容量准入（USB 与本机 `/` 双向测量）。
- Manager 持久化数据目录（`/var/lib/greenhouse-manager/manager`、`/var/lib/greenhouse-manager/n3w`，`999:999`）的静止快照、动态 `/` 容量准入与幂等原子恢复（`STAGING -> PUBLISHED -> CLEANED` + `renameat2(RENAME_EXCHANGE)`）。
- 统一多组件协调引擎：复用现有 `LocalHost`、`broker_backup`、`broker_acceptance`、`ha_mounted_media`、`ha_backup`、`ha_acceptance`、`ha_monitoring_evidence`、`ha_data_evidence` 与 `a1_policy` 原语，不破坏现有单组件路径与 425+ 既有回归。
- Systemd 恢复触发器升级（`ConditionPathExists=|` 同时覆盖 HA/Broker/Stack）、三项 `ExecCondition` 启动/证书守卫接入 Stack 事务，以及基于 `flock` + `/run` tmpfs 的断电与 `SIGKILL` 双安全临时启动许可。
- V1.3 §6 多组件按影响整套验收器与 V1.3 §5.1 脱敏解耦 IPC 投影（保持旧版 `response/1`、`response/2` 100% 向后兼容，新增 `stack_status` `response/3` 与受限 `submit_stack`）。

### 1.3 非目标（下游独立阶段）
- 不修改已闭环的单组件 Manager V2、HA USB V1.3、Broker V1.3 既有业务语义（仅补齐统一的跨事务互斥守卫）。
- 不在本阶段实现 `T1_Core_Updater` 自身 Ed25519 签名自更新与 checker 升级（归属 **Stage S2 `UOTA-01`–`UOTA-07`**）。
- 不在本阶段做 R9 普通用户 UI 端到端产品验收（归属 **Stage S3 `R9-01`–`R9-06`**）。
- 不在本阶段合并至正式主仓库 `chrenguo-stack/HomeAssistant` `main`、刷新生产权威清单 `infra/n3w-t1/production/t1-core-stack-current.json` 或触碰生产 T1（归属 **Stage S4 `R10-01`–`R10-05`**）。

---

## 2. 现有代码只读审计与缺口清单

本节基于分支 `feat/t1-broker-ota-v1-3-20261127`（`973c7de`）的逐文件只读审计，共确认 **8 处具体工程缺口**：

### 缺口 1：`tools/n3w_t1_core_stack_release.py` 仅为静态差分器，未接入运行时与目标材料
- **实查代码**：`tools/n3w_t1_core_stack_release.py:10-196`。
- **现状问题**：
  1. `COMPONENTS = ("manager", "homeassistant", "broker")`（`L13`）未表达依赖执行顺序；`build_upgrade_plan()` 仅输出无序的 `component_actions` 字典，缺少 `install_order`、`rollback_order` 和 `media_policy`（`LOCAL_ONLY` vs `USB_REQUIRED`）。
  2. `StackRelease` 的每个组件仅含 `{image, platform, identity:{kind, sha256}}`，不携带 `ComponentTarget` 所需字段（`target_archive_size_bytes`、`compatibility_evidence`、`rollback_compatible`、`expected_predecessor_image_ref`），也无 `min_updater_version`。
  3. 当前除 `n3w_t1_core_updater_ha_recovery_deploy.py:81` 打包清单与单测外，没有任何运行时执行器调用该模块。
- **收敛方案**：保留 `validate_release()` / `build_upgrade_plan()` 100% 兼容，在其上扩展 `build_stack_execution_plan()`（计算 `install_order`、`rollback_order`、`media_policy`、`changed_components`、`kept_components`）与 `StackReleaseBundle` 校验（绑定每项变更组件的 `ComponentTarget`、`target_archive_size_bytes` 与 `min_updater_version`）。

### 缺口 2：跨组件事务互斥存在不对称漏洞
- **实查代码**：
  - `tools/n3w_t1_core_updater_v2_state.py:135-162`（检查 `upgrade.json`、`manager-upgrade.json`、`homeassistant-usb-upgrade.json`、`broker-upgrade.json`）。
  - `tools/n3w_t1_core_updater_broker_state.py:379-400`（检查上述 4 文件）。
  - `tools/n3w_t1_core_updater_ha_usb_state.py:1040-1055`：**漏洞** — `HaUsbStateStore.prepare_new()` 仅检查 `upgrade.json` 和 `manager-upgrade.json`，**未检查 `broker-upgrade.json`**！
  - `tools/n3w_t1_core_updater_ha_recovery_deploy.py:571-578`：**漏洞** — `_require_idle()` 同样漏检 `broker-upgrade.json`！
- **风险**：若 Broker OTA 或未来的 Stack OTA 正处于活动/恢复中，HA USB PREPARE 或控制面部署可能绕过互斥检查并行启动，破坏共享宿主机状态。
- **收敛方案**：在 `V2StateStore` 中提供统一的 5 文件活跃事务检查方法（覆盖 `upgrade.json`、`manager-upgrade.json`、`homeassistant-usb-upgrade.json`、`broker-upgrade.json`、`stack-upgrade.json`），所有四个 Store 的 `prepare_new()` 与 `ha_recovery_deploy._require_idle()` 统一调用该单一事实源。

### 缺口 3：systemd 恢复触发单元与打包清单未覆盖纯 Broker / 多组件场景
- **实查代码**：
  - `infra/n3w-t1/systemd/n3w-t1-ha-recovery-startup.service:5` 与 `n3w-t1-ha-recovery-retry.service:4` 均硬编码单条 `ConditionPathExists=/var/lib/n3w-t1-core-updater/homeassistant-usb-upgrade.json`。
  - `tools/n3w_t1_core_updater_ha_recovery_deploy.py:67-79`：`DESTINATIONS` 仅含 11 份文件，缺少 `n3wfc4-broker-activation.service.d/ota-broker-recovery.conf` 与 `n3wfc4-broker-certificate-lifecycle.service.d/ota-broker-recovery.conf`（`BOTA-08` 期间需单独安装）。
  - `tools/n3w_t1_core_updater_ha_recovery_startup.py:1542-1610`：三项 `--check-*` 守卫、`main()` 恢复循环与 `stderr` 安全错误码白名单（`L1609` 仅放行 `ha_*|broker_*`）均未纳入 `stack-upgrade.json`。
- **收敛方案**：
  1. 将 `startup.service` 与 `retry.service` 改为 systemd OR 触发语法：
     ```ini
     ConditionPathExists=|/var/lib/n3w-t1-core-updater/homeassistant-usb-upgrade.json
     ConditionPathExists=|/var/lib/n3w-t1-core-updater/broker-upgrade.json
     ConditionPathExists=|/var/lib/n3w-t1-core-updater/stack-upgrade.json
     ```
  2. 将 2 份 Broker drop-in 收敛进 `ha_recovery_deploy.py` 确定性安装包（完整保护全新出厂设备），三项 `ExecCondition` 与 `main()` 恢复循环统一感知 `stack-upgrade.json`，`stderr` 白名单扩展为 `(?:ha|broker|stack)_[a-z0-9_]{1,190}`。

### 缺口 4：单组件引擎无法直接串联为“整套原子提交”
- **实查代码**：
  - `tools/n3w_t1_core_updater_broker.py:438-445`：`BrokerOtaEngine` 在 `B8` 通过后立即提交 `B10A_COMMITTED`，且要求 `pre_peer_runtime`（Manager、HA）不变。
  - `tools/n3w_t1_core_updater_v2.py:457-703`：`MultiComponentCoreUpdater`（Manager）为单次同步调用，成功即写 `COMMITTED`，无宿主自治恢复循环，回滚失败会写出 `FAILED_EMERGENCY`。
  - `tools/n3w_t1_core_updater_ha_recovery_startup.py:731-746,1054-1066`：`LocalHaPredecessorRuntime` 强绑定 `predecessor_start["images"]` 中全部 3 个组件镜像，`quiesce_for_data_restore()` 强校验 Broker 镜像未变。
- **风险**：若直接串联调用三套单组件引擎，Broker 或 Manager 会提前提交；一旦后续组件（Manager 或 HA）失败，已提交组件不会自动逆序回滚，直接违背 V1.3 §2 与 §5 架构红线。
- **收敛方案**：引入独立的顶层 **`StackOtaEngine` + `StackStateStore`（`stack-upgrade.json`）** 持有整套发布事务主权，底层直接复用已验收的 Host / Backup / Acceptance / USB 媒体原语，保留三套单组件引擎原样用于单组件 OTA 与既有回归。

### 缺口 5：Manager 持久化目录缺乏静止快照与幂等原子恢复
- **实查代码**：`infra/n3w-t1/production/docker-compose.fresh.yml:82-87` 与 `tools/n3w_t1_core_updater_a1_policy.py:19-37`。
- **现状问题**：Manager 读写两个宿主机挂载目录（`uid=999, gid=999`）：
  - `/var/lib/greenhouse-manager/manager`（`manager-state.sqlite3` 及 `-wal`/`-shm`）
  - `/var/lib/greenhouse-manager/n3w`（`replay.sqlite3`、`relay-authorization.sqlite3`、`relay-keys/`）
  现有 Generic V2 切换 Manager 镜像前**不备份这两个目录**。在多组件升级中，若新版 Manager 启动后执行了数据库写入或迁移，随后自身验收失败或下游 HA 验收失败，仅回切 Manager 镜像而不恢复 Manager 数据目录，可能导致旧版 Manager 无法打开新 schema 或残留半提交状态。
- **收敛方案**：新增专注模块 `tools/n3w_t1_core_updater_manager_backup.py`，复用 Broker 备份验证成熟的同一套模式：
  - 在 `n3wfc4-services-activation.service` 静止后，只读递归测量两目录真实字节数（拒绝符号链接与非普通文件/目录）+ 校验 `999:999` 与安全权限 + 执行 SQLite `PRAGMA quick_check`；
  - 动态测量 `/` 剩余空间（`available >= 2 * measured_bytes + 64 MiB`），在 `/var/lib/n3w-t1-core-updater/stack-backups/<tx-id>/manager/` 落盘完整副本与 SHA256 清单并 `fsync`；
  - 回滚时若 `manager.writes_possible == True`，分别对两目录执行 `STAGING -> PUBLISHED -> CLEANED` 的同文件系统 `renameat2(RENAME_EXCHANGE)` 幂等原子交换，严禁在 `PUBLISHED` 后二次覆盖。

### 缺口 6：Broker/Services 临时启动许可在 `SIGKILL` 场景下存在残留窗口
- **实查代码**：`tools/n3w_t1_core_updater_broker.py:118-136` vs `tools/n3w_t1_core_updater_ha_usb_state.py:928-951`。
- **现状对比**：
  - Broker 的 `_controlled_broker_start_window()` 在 `/run/n3w-t1-core-updater/allow-broker-start.token` 写普通文件；真实 `reboot` 时 `/run`（tmpfs）自动清空，但若进程被 `SIGKILL` 杀掉，`finally:` 不会运行，该文件会残留到下一次清理。
  - HA 的 `allow_target_start()` 对许可文件持 `fcntl.LOCK_EX`，被 `SIGKILL` 时 Linux 内核**立即释放文件锁**，但文件路径在 `/var/lib`（非 tmpfs）。
- **收敛方案**：Stack 事务的 Broker/Services 启动许可采用 **“`/run/n3w-t1-core-updater/` tmpfs + `fcntl.LOCK_EX` 活锁”双保险**：
  - 进程被 `SIGKILL` 时内核瞬时释放 `flock` -> `ExecCondition` 立即拒绝非受控启动；
  - 主机 `reboot` 时 `/run` tmpfs 自动清空 -> 开机首启必被 Boot-Guard 拦住并移交宿主恢复引擎。

### 缺口 7：IPC 对 Broker/Stack 事务不可见，且尚未满足 V1.3 §5.1 解耦与向后兼容约束
- **实查代码**：
  - `tools/n3w_t1_core_updater_ha_ipc.py:290-358,453-539`：仅读取 `HaUsbStateStore`，将 `FAILED_EMERGENCY` 映射为 `ERROR`，且异常时整包覆写为 `phase="ERROR"`；无 `status_detail_degraded`、无分组件进度、无 `usb_eject_safe`。
  - `host/greenhouse-manager/src/greenhouse_manager/runtime/t1_ota_ipc.py:154-169`：**关键兼容性约束** — 现有已部署 Manager 客户端对 `operation="status"`（`response/1`）和 `operation="status_with_version"`（`response/2`）执行**严格精确键集合校验**（`set(response) != expected` 直接报 `ota_ipc_response_invalid`）！
- **收敛方案**：
  1. 严格保持 `response/1` 与 `response/2` 键集合 100% 不变，避免破坏备机当前运行的 Manager（`fresh-1cae18039eee`），同时将核心状态投影升级为**跨文件感知**（优先级：`stack-upgrade.json` 活跃 > `broker-upgrade.json` 活跃 > `homeassistant-usb-upgrade.json` 活跃 > 最近终态），并将内部 `FAILED_EMERGENCY` 投影为过程态 `RECOVERING` 而非第三终态。
  2. 新增 `operation="stack_status"`（schema `gh.n3w-t1-core-stack-ota-ipc-response/3`）与受限 `operation="submit_stack"`：严格遵循 V1.3 §5.1，先从宿主持久状态文件算出核心状态（`active_scope`、`phase`、`status`、`terminal_outcome`、`recovery_required`、`error_code`、`components_progress`、`usb_eject_safe`），再在独立 `try/except` 中填充附加字段（`installed_versions`、`usb_capacity_check_state`、`progress_detail`）；附加字段读取失败时仅置 `status_detail_degraded=true`，**绝不覆盖或降级核心恢复状态**。
  3. 同步升级 `host/greenhouse-manager/src/greenhouse_manager/runtime/t1_ota_ipc.py` 支持 `stack_status` 并对旧宿主自动回退至 `status_with_version` -> `status`。

### 缺口 8：整套按影响验收与脆弱日志耦合解耦
- **实查代码**：`tools/n3w_t1_core_updater_host.py:625-717`（`_mqtt_authenticated` 依赖 `docker logs --tail 10000` 正则匹配），以及 `BOTA-08` 实机经验（`B8` 探测短时踢线 HA/Manager MQTT 会话）。
- **现状问题**：多组件升级后，不能要求各组件分别校验“同行组件未变”，也不应以脆弱的 10,000 行日志正则作为提交否决项。
- **收敛方案**：按 V1.3 §6 实现 `tools/n3w_t1_core_updater_stack_acceptance.py`，对整套目标组合一次性回答“三问”（装对了吗 / 动过的功能恢复了吗 / 碰过的数据还在吗），使用已验收的 `LocalHaMonitoringEvidence`（自然遥测优先、预验自检兜底）、`HaProtectedDataEvidence`、Broker 实时 TLS/负向安全探针（注意：执行完主动 MQTT 探针后允许有界等待或先完成业务收数再做探测，避免探针复用 client_id 干扰刚恢复的会话！）与 `PASS` / `PROVEN_FAIL` / `EVIDENCE_UNAVAILABLE` 三值裁决。

---

## 3. 核心架构设计决策

### 3.1 系统拓扑与切换优化（单次 Services 重启 + Broker 阶段门禁）

T1 的 systemd 服务依赖拓扑为：
```text
n3wfc4-broker-ingress-guard.service
  └── n3wfc4-broker-activation.service      (仅管 broker)
        └── n3wfc4-services-activation.service  (同单元管 manager + homeassistant)
```
由于 `manager` 与 `homeassistant` 共享同一个 systemd 单元，且依赖 `broker`，本设计采用**固定顺序 + Broker 阶段门禁 + 单次 Services 启停**策略：

1. **安装顺序**：严格 `broker` -> `manager` -> `homeassistant`（仅执行 `UPGRADE` 组件，`KEEP` 组件只核对身份与合同，绝不修改绑定或镜像）。
2. **Broker 阶段门禁（当 `broker` 变更时）**：
   - 在 `S5` 停服并完成所有待变更组件的静止备份后，`S6` 先切换 `GH_BROKER_IMAGE`、标记 `components.broker.writes_possible=True`，拉起 `n3wfc4-broker-activation.service`（此时 `services` 仍处于静止态），立即执行 **Broker 阶段安全门禁**（容器身份、零多余匿名 volume、loopback-1883、ingress guard、TLS 1.2+ `armbian:8883` 握手与错误 SNI 拒绝、1883/8883 匿名与错密码拒绝、1883/8883 认证连接、DynSec 语义一致）。
   - **安全与效率双重收益**：
     - 若新版 Broker 不合格，此时 `GH_MANAGER_IMAGE` 尚未改写、内部旧 HA 镜像尚未释放，回滚只需还原 Broker 数据与绑定并拉起原 Services，**无需耗时 15 分钟从 U 盘重导 HA 旧镜像**；
     - 若 Broker 阶段门禁通过，接着完成 `manager` 绑定切换和/或 `homeassistant` 镜像释放导入与绑定切换，然后**仅启动一次 `n3wfc4-services-activation.service`** 进入整套验收 `S7`，相比逐组件反复启停 Services 停机时长直接减半！
3. **回滚顺序**：严格按已动集合逆序 **`homeassistant` -> `manager` -> `broker`**：
   - 先停 Services（及 Broker，若 `broker` 已动或需静止回滚）；
   - 仅对 `touched == True` 的组件执行回滚；仅对 `writes_possible == True` 的组件执行数据原子还原（未启动过新版则跳过无意义的数据回写，符合 V1.3 §5 表格第 1 行）；
   - 每个组件的数据恢复状态独立持久化（`STAGING -> EXCHANGE_PENDING/PUBLISHED -> CLEANED`），二次 `SIGKILL` 后严格跳过已 `PUBLISHED` 的目录，绝不重复覆盖；
   - 全部已动组件绑定与数据还原完毕后，按正序拉起前代 Broker（如已停）-> 前代 Services，并通过停服前验证过的前代取证路径确认全栈健康后，原子落盘 `S9B_ROLLED_BACK`。

### 3.2 介质策略与两层动态容量准入（V1.3 §4）

| 组件变更组合 | `media_policy` | 是否要求 U 盘 | 动态容量准入动作（每步实时 `statvfs`，禁止复用快照或通用固定大 reserve） |
|---|---|---|---|
| `broker + manager`（不含 HA 变更） | `LOCAL_ONLY` | **否** | ① `broker_target_load`（`/`：`3*tar + 128 MiB`）<br>② `manager_target_load`（`/`：`3*tar + 128 MiB`）<br>③ 停服后 `broker_data_backup`（`/`：`2*measured + 64 MiB`）<br>④ 停服后 `manager_data_backup`（`/`：`2*measured + 64 MiB`） |
| `broker + homeassistant`<br>`manager + homeassistant`<br>`broker + manager + homeassistant` | `USB_REQUIRED` | **是**（16GB 规格 / 实测可用总量 ≥ 14 GiB，UUID 绑定，`N3W-OTA/<tx-id>/` 隔离写入，绝不删改盘上其他文件或历史目录） | ① 非 HA 组件 `target_image_load`（`/` 逐个动态测量，**保留前代镜像不删**）<br>② `ha_target_archive`（USB：`exact_size + bounded_overhead`）<br>③ `ha_predecessor_archive`（先只读 `docker image save` 计数，再测 USB free bytes 后导出）<br>④ 停服后非 HA 静止备份（`/` 逐个先测后备）<br>⑤ 停服后 `ha_protected_data_backup`（静止只读计数后测 USB free bytes 再创建加密备份）<br>⑥ 释放内部旧 HA 镜像前后重测 `/`（沿用 V1.3 单镜像/双镜像峰值公式） |

- **停服前容量不足**：稳定阻塞在准备阶段并输出面向用户的容量提示，后台定时任务只重测剩余空间不重复写盘；若为 USB 空间不足，允许原盘释空后续办或换盘发起 fresh PREPARE（沿用 HA V1.3 §4.1 规则）。
- **停服后容量不足**：禁止进入任何镜像/绑定切换，立即按 pre-cutover 恢复责任重启健康前代全栈，并落盘 `S9B_ROLLED_BACK`（携带明确容量不足错误码），绝不把系统留在停机状态。

### 3.3 多组件事务状态机（`S0`–`S9A`/`S9B`）

持久化文件：`/var/lib/n3w-t1-core-updater/stack-upgrade.json`（`0600`，`root:root`，`schema="gh.n3w-t1-core-updater-stack-transaction/1"`，沿用 `_check_no_secrets` 严禁任何敏感字段名入库，`KF-160` 回归防护）。
允许的顶层 `status` 严格收敛为 4 值：`ACTIVE`、`RECOVERING`、`COMMITTED`、`ROLLED_BACK`（**禁止 `FAILED_EMERGENCY` 成为产物终态**）。

| V1.3 §3 产品阶段 | Stack 工程阶段 | 宿主动作 | 关键边界 | 崩溃 / 真实重启默认恢复动作 |
|---|---|---|---|---|
| ① 在线准备 | `S0_DISCOVERED` | 校验 `StackReleaseBundle`、`build_stack_execution_plan`、兼容性审查与 `min_updater_version` | 停服前 | 无副作用；保持旧栈运行 |
| ① 在线准备 | `S1_PREPARE_REQUESTED` | 取全局目录锁；5 文件互斥检查；采集当前全栈基线（3 组件镜像/ID/合同、Docker volumes、binding modes） | 停服前 | 停服前安全中止为 `S9B_ROLLED_BACK` |
| ① 在线准备 | `S2_STAGING_MATERIALS` | 按 `media_policy` 逐项动态容量准入与材料准备：非 HA 组件 `docker load`（保留前代）+ 便携身份校验；若含 HA 则绑定 UUID U 盘、写入并回读验证 target 与 predecessor 归档 | 停服前 | 若为 USB 空间不足阻塞则稳定等待/允许替换；其他中断清理未完状态回退 `S9B_ROLLED_BACK`，旧栈零影响 |
| ① 在线准备 | `S3_READY_TO_INSTALL` | 全部目标材料与前代基线就绪；旧栈持续健康服务；等待单次安装授权 | 停服前 | 稳定等待态，不自动推进 |
| ② 建立恢复点 | `S4_INSTALL_REVALIDATING` | 重核全栈基线、证书生命周期空闲、配对窗关闭（`tcp_47112 == 0`）、停服前冻结 V1.3 §6 验收基线（HA 历史 + Manager 配对样本、自然遥测/自检资格、DynSec 语义摘要、A1 策略）；认领并消费单次安装授权 | 停服前 | 授权未消费前失败可保持旧栈并终结为 `S9B_ROLLED_BACK`；若已消费但未停服，校验旧栈完整后安全落盘 `S9B_ROLLED_BACK` |
| ② 建立恢复点 | `S5_QUIESCED_RECOVERY_POINT` | **【关键时刻 1：首次停服】** 先持久化 `recovery_required=True` 与 `predecessor_start` 全栈启动合同 -> 停 Services（若 `broker` 变更则取证书锁并停 Broker）-> 逐项动态测容并生成静止备份（Broker 本地、Manager 本地、HA U 盘加密备份）-> 校验全部备份清单后持久化 `recovery_point_complete=True` | **Boundary 1（首次停服）** | 任一组件尚未改写绑定、`writes_possible` 全为 `False` -> 跳过数据回写，按序重启前代 Broker（若停）+ Services，验健后写 `S9B_ROLLED_BACK` |
| ③ 切换与试运行 | `S6_CUTOVER_EXECUTING` | 持久子步骤 `cutover_step` 严格有序推进：<br>1. `BROKER_SWITCH`（若变更）：改 `GH_BROKER_IMAGE` -> 验增量 -> `broker.writes_possible=True` -> 活锁许可启 Broker -> **Broker 阶段门禁**<br>2. `HA_RELEASE_LOAD_BIND`（若变更）：**【关键时刻 2：旧 HA 镜像释放】** 复核恢复点与 `/` 空间 -> `ha_predecessor_release_intent` -> 删旧 HA 容器与镜像 -> 测 `/` -> 从 U 盘导入目标 HA -> 改 `GH_HOMEASSISTANT_IMAGE`（含 `GH_N3W_T1_OTA_INSTALLED_VERSION`）<br>3. `MANAGER_BIND`（若变更）：改 `GH_MANAGER_IMAGE` -> 验增量<br>4. `SERVICES_START`：对已动应用组件标 `writes_possible=True` -> 活锁许可启 Services | **Boundary 2（Broker 写入 / HA 镜像释放 / 应用写入）** | 开机/重启由 Boot-Guard 拦住盲启；恢复引擎核对 `cutover_step` 与现场容器/镜像/绑定事实，因切流中断无法证实安全前进，直接转入 `S8_ROLLING_BACK` 按已动集合逆序全量回滚（若旧 HA 已删且原盘暂缺，保持 `RECOVERING / RECOVERY_MEDIA_REQUIRED` 等待原盘） |
| ④ 验收与结束 | `S7_STACK_ACCEPTANCE` | 运行 V1.3 §6 整套按影响验收器（有界重试，默认 `max_acceptance_attempts=3`，重试计数跨进程重启与主机重启不重置） | 提交前 | 重启后若目标全栈运行且仍有剩余重试次数则继续补验；若 `PROVEN_FAIL` 或预算耗尽或服务未运行，转入 `S8_ROLLING_BACK` |
| ④ 验收与结束 | `S8_ROLLING_BACK` | 持久子步骤 `rollback_step` 按依赖逆序幂等执行：`QUIESCE_ALL` -> `ROLLBACK_HOMEASSISTANT`（若动：释目标镜像 -> 载前代镜像 -> 原子还原 `/config` -> 还原绑定）-> `ROLLBACK_MANAGER`（若动：原子还原 `manager`+`n3w` -> 还原绑定）-> `ROLLBACK_BROKER`（若动：原子还原 `/var/lib/n3wfc4-broker` -> 还原绑定）-> `START_PREDECESSOR_STACK` -> `VERIFY_PREDECESSOR_HEALTH` | 幂等逆序回滚 | 从持久化子步骤续跑；任何已标记 `PUBLISHED` 的目录绝不二次覆盖；已删旧 HA 镜像且缺盘时保持 `RECOVERING / RECOVERY_MEDIA_REQUIRED`（`retry.service` 在 `PrivateMounts=yes` 下以 `ro,noload` 挂载续办） |
| ④ 验收与结束 | `S9A_COMMITTED` | **【关键时刻 3：单次整套提交】** 原子写入 `status=COMMITTED, recovery_required=False, failure_code=None, committed_at_unix=...`；释放证书锁；标记 `usb_eject_safe=True` | **Boundary 3（持久终态 SUCCESS）** | 跨 `reboot` 与重试绝对不可变、零重放；绝不再回滚 |
| ④ 验收与结束 | `S9B_ROLLED_BACK` | 前代全栈验证健康后原子写入 `status=ROLLED_BACK, recovery_required=False, rolled_back_at_unix=...`；释放证书锁；标记 `usb_eject_safe=True` | **Boundary 3（持久终态 FAILURE）** | 跨 `reboot` 与重试绝对不可变、零重放 |

### 3.4 V1.3 §6 多组件按影响整套验收矩阵

整套验收（`S7_STACK_ACCEPTANCE`）严格遵守 V1.3 §6.1–§6.3，只对本次受影响的必检项赋予提交否决权，按三值分类（`PASS` / `PROVEN_FAIL` / `EVIDENCE_UNAVAILABLE`）：

| V1.3 现场问题 | 验收项 | `Broker + Manager` | `Broker + HA` | `Manager + HA` | `Broker + Manager + HA` | 判定与取证方式 |
|---|---|---|---|---|---|---|
| **Q1 装对了吗？** | `stack_identity_and_single_instance`（`CORE`） | 必检 | 必检 | 必检 | 必检 | 3 组件 `(image_ref, image_id, runtime_contract_sha256)` 全部精确匹配预期（目标或保留前代）；每角色严格 1 个运行实例；0 残留停止容器；Docker volume 集合与升级前完全一致（`KF-103`）；已动组件绑定模式为 `dynamic` |
| **Q2 动过的功能恢复了吗？** | `monitoring_path_e2e`（`CORE`） | 必检 | 必检 | 必检 | 必检 | 复用 `LocalHaMonitoringEvidence`：优先匹配本次启动后经 `Manager -> Broker -> HA` 的自然遥测收数；静默时使用停服前已预验的隔离自检（无保留消息、无农户曲线污染） |
| **Q2 动过的功能恢复了吗？** | `ha_application_readiness`（`CONDITIONAL_CORE`） | 必检（随 Services 重启） | 必检 | 必检 | 必检 | HA 应用可达（已被有效应用读数/收数回执覆盖时免重复检查，否则核对 127.0.0.1:8123 响应） |
| **Q2 动过的功能恢复了吗？** | `broker_security_and_transport`（`CONDITIONAL_CORE`） | 必检 | 必检 | 跳过（Broker 未动，仅核 Q1 身份连续性） | 必检 | 复用 `broker_acceptance` 实时探针：TLS 1.2+ `armbian:8883` 握手 + 错误 SNI 拒绝、1883/8883 匿名拒绝、错密码拒绝、1883/8883 认证连通、loopback-only 1883、ingress guard 活跃。**执行顺序**：先完成 `monitoring_path_e2e`，再跑主动 MQTT 探针（避免探针 client_id 短暂踢线影响收数观察） |
| **Q3 碰过的数据还在吗？** | `broker_dynsec_continuity`（`CONDITIONAL_CORE`） | 必检 | 必检 | 跳过 | 必检 | `/var/lib/n3wfc4-broker/dynamic-security.json`（`1883:1883`, `0600`）语义摘要与停服前快照完全一致 |
| **Q3 碰过的数据还在吗？** | `manager_data_and_pairing_continuity`（`CONDITIONAL_CORE`） | 必检 | 必检（随 Services 重挂） | 必检 | 必检 | Manager SQLite（`manager-state.sqlite3`、`replay.sqlite3`、`relay-authorization.sqlite3`）`PRAGMA quick_check=ok` + `HaProtectedDataEvidence` 配对样本一致 + 目录权限 `999:999` |
| **Q3 碰过的数据还在吗？** | `ha_history_and_mount_continuity`（`CONDITIONAL_CORE`） | 必检（随 Services 重挂，核对挂载与基线） | 必检 | 必检 | 必检 | `/config` 绑定挂载来源核对 + `HaProtectedDataEvidence` 保留期内历史样本可读且一致（空基线允许为空） |
| **诊断辅助（非否决）** | `auxiliary_diagnostics`（`DIAGNOSTIC`） | 记录不否决 | 记录不否决 | 记录不否决 | 记录不否决 | 监听端口快照详情、systemd 非核心单元、日志摘要等；读取异常仅标诊断/降级，**绝不触发回滚** |

### 3.5 统一互斥、systemd 恢复触发与 Boot-Guard 编排

1. **统一 5 文件互斥**：
   - 在 `V2StateStore` 中增加 `STACK_ACTIVE_FILE_GUARD = "stack-upgrade.json"` 与 `assert_no_other_active_transaction(exclude: str | None)`，校验除自身外其余全部事务文件均处于终态（`COMMITTED` / `ROLLED_BACK`）或不存在。
   - 同步接入 `V2StateStore.prepare_new()`、`HaUsbStateStore.prepare_new()`、`BrokerStateStore.prepare_new()`、`StackStateStore.prepare_new()` 与 `ha_recovery_deploy._require_idle()`。
2. **systemd 触发单元收敛**（修复 `BOTA-08`/`BOTA-09` 遗留项）：
   - `infra/n3w-t1/systemd/n3w-t1-ha-recovery-startup.service` 与 `n3w-t1-ha-recovery-retry.service` 同时配置 3 条 `ConditionPathExists=|`（OR 语义）：
     - `ConditionPathExists=|/var/lib/n3w-t1-core-updater/homeassistant-usb-upgrade.json`
     - `ConditionPathExists=|/var/lib/n3w-t1-core-updater/broker-upgrade.json`
     - `ConditionPathExists=|/var/lib/n3w-t1-core-updater/stack-upgrade.json`
   - 保持 `startup.service` 轻量快返（如遇含 HA 事务缺挂载盘，返回 `RECOVERY_MEDIA_REQUIRED` 交由具备 `PrivateMounts=yes` 与 `TimeoutStartSec=45min` 的 `retry.service` 在隔离挂载命名空间中以 `ro,noload` 续办）。
3. **三项 `ExecCondition` Boot-Guard 统一感知 Stack 事务**：
   - `--check-broker-start`（`n3wfc4-broker-activation.service.d/ota-broker-recovery.conf`）：当 `broker-upgrade.json` 或 `stack-upgrade.json` 处于 Broker 保护期（`S5`–`S8` 且 `broker` 变更/已停）时，仅在持有有效 `flock` 活锁许可时返回 `0`，否则返回 `1` 阻止盲启。
   - `--check-application-start`（`n3wfc4-services-activation.service.d/ota-ha-recovery.conf`）：当 HA / Broker / Stack 任一事务处于应用保护期（Stack `S5`–`S8`）时，仅在持有有效 `flock` 活锁许可（且若涉及 HA 数据还原已完成 `PUBLISHED` 且前代镜像就绪）时返回 `0`。
   - `--check-broker-cert-lifecycle`（`n3wfc4-broker-certificate-lifecycle.service.d/ota-broker-recovery.conf`）：当 Broker 或 Stack 事务处于 `S4`–`S8`（或 Broker `B4`–`B9`）时返回 `1` 推迟证书自动续期。
4. **`ha-recovery.pyz` 恢复主循环优先级**：
   - `main()` 顺序检查：`StackOtaEngine.advance_or_recover()` -> `HaUsb` `resume_host_recovery` / `_dispatch_pending_candidate` -> `BrokerOtaEngine.advance_or_recover()`（由于全局互斥，任一时刻至多存在一个非终态事务）。

### 3.6 V1.3 §5.1 解耦 IPC 与脱敏状态投影

1. **严格向后兼容旧版协议**：
   - `operation="status"`（`gh.n3w-t1-ha-ota-ipc-response/1`）与 `operation="status_with_version"`（`gh.n3w-t1-ha-ota-ipc-response/2`）保持精确字段集合不变，确保备机现有 Manager 容器零报错运行。
   - 升级内部 `_project_status()`：优先识别活跃的 `stack-upgrade.json` / `broker-upgrade.json` / `homeassistant-usb-upgrade.json`，把 Stack 阶段映射到既有合法 `_ALLOWED_PHASES`（如 `S5`->`PREDECESSOR_RECOVERY_PREPARING`、`S6`->`TARGET_INSTALLED_STARTED`、`S7`->`TARGET_ACCEPTANCE`、`S8`->`RECOVERING`、`S9A`->`COMMITTED`、`S9B`->`ROLLED_BACK`），并把内部 `FAILED_EMERGENCY` 映射为 `RECOVERING`（而非暴露第三终态 `ERROR`）。
2. **新增多组件解耦协议（`response/3`）**：
   - 请求：`{"schema":"gh.n3w-t1-ha-ota-ipc-request/1","operation":"stack_status"}`（只读查询，严禁触发服务重启、发包、介质写入或授权消费）。
   - 响应（`schema="gh.n3w-t1-core-stack-ota-ipc-response/3"`）：
     - **核心事务层（永不被附加字段异常覆盖）**：
       - `accepted` (`true`)、`code` (`"stack_status"`)
       - `active_scope`: `"NONE" | "HA_USB" | "BROKER" | "STACK"`
       - `status`: `"IDLE" | "ACTIVE" | "RECOVERING" | "COMMITTED" | "ROLLED_BACK"`
       - `phase`: 公开阶段名（含 `RECOVERY_MEDIA_REQUIRED` 等过程态）
       - `terminal_outcome`: `null | "SUCCESS" | "FAILURE"`（严格双终态合同）
       - `recovery_required`: `bool`
       - `error_code`: 脱敏公开错误码或 `null`
       - `components_progress`: `{"broker": ..., "manager": ..., "homeassistant": ...}`（状态：`UNCHANGED | PENDING | PREPARED | SWITCHED | VERIFIED | ROLLING_BACK | ROLLED_BACK`）
       - `usb_eject_safe`: `bool | null`（`LOCAL_ONLY` 为 `null`；`USB_REQUIRED` 仅在终态且卸载完成后为 `true`）
     - **隔离附加层（独立 `try/except`，异常时仅设 `status_detail_degraded=true`）**：
       - `status_detail_degraded`: `bool`
       - `installed_versions`: `{"stack": ..., "broker": ..., "manager": ..., "homeassistant": ...}`（失败时填 `null`）
       - `usb_capacity_check_state`: `"NOT_APPLICABLE" | "PASS" | "INSUFFICIENT" | "UNKNOWN"`（**按阶段隔离**：`S6+` 绝不调用 `S1–S3` 准备期提供器！）
       - `progress_detail`: 脱敏进度摘要或 `null`
   - 新增受限提交：`operation="submit_stack"`，仅允许 `action ∈ {"PREPARE", "INSTALL"}` + `target_release_id`，由宿主机独立从 root 保护的 `stack-release-pin.json` + `approved-stack.json` 解析批准清单，Manager/HA 不能传入任意路径、设备名或 URL。

---

## 4. 模块架构规划（严格遵循 `module-lifecycle-rules.md`）

严格遵循 `docs/development/module-lifecycle-rules.md`：优先复用和扩展既有模块，禁止 `_v2`/`_lab`/`_probe` 等版本/阶段后缀，且每个新模块必须直接接入生产入口（`t1-core-updater` CLI、`ha-recovery.pyz` 启动/定时恢复与 IPC 服务、`ha_recovery_deploy.py` `MODULES`），保证零孤立模块：

| 模块路径 | 变更类型 | 核心职责与入口可达性 |
|---|---|---|
| `tools/n3w_t1_core_stack_release.py` | **扩展** | 保持 `validate_release` / `build_upgrade_plan` 兼容；新增 `build_stack_execution_plan`（固定依赖顺序、`media_policy`）与 `StackReleaseBundle` 校验 |
| `tools/n3w_t1_core_updater_v2_state.py` | **扩展** | 新增 5 文件统一跨事务互斥守卫（含 `stack-upgrade.json`） |
| `tools/n3w_t1_core_updater_ha_usb_state.py` | **扩展** | `prepare_new()` 接入统一 5 文件互斥守卫（补齐 `broker-upgrade.json` 与 `stack-upgrade.json` 缺口） |
| `tools/n3w_t1_core_updater_broker_state.py` | **扩展** | `prepare_new()` 接入统一 5 文件互斥守卫（补齐 `stack-upgrade.json`） |
| `tools/n3w_t1_core_updater_stack_state.py` | **新建（专注）** | `stack-upgrade.json` 持久状态机（`S0`–`S9A`/`S9B`、转移不变量、容量事件、`flock`+`/run` 活锁许可、历史归档与无密文校验） |
| `tools/n3w_t1_core_updater_manager_backup.py` | **新建（专注）** | Manager 持久化目录（`manager` + `n3w`）静止测容、动态 `/` 准入、SQLite `quick_check`、SHA256 清单快照与 `renameat2(RENAME_EXCHANGE)` 幂等原子恢复 |
| `tools/n3w_t1_core_updater_stack_acceptance.py` | **新建（专注）** | V1.3 §6 多组件按影响整套验收器（Q1/Q2/Q3 三值裁决，复用 `broker_acceptance`、`LocalHaMonitoringEvidence`、`HaProtectedDataEvidence` 与 `a1_policy`） |
| `tools/n3w_t1_core_updater_stack.py` | **新建（专注）** | `StackOtaEngine`（`prepare`、`install`、`advance_or_recover`、`status`、`check_broker_start`、`check_application_start`、`check_cert_lifecycle_allowed`），支持 `LOCAL_ONLY` 与 `USB_REQUIRED` 双路径及逆序全量回滚 |
| `tools/n3w_t1_core_updater_ha_ipc.py` | **扩展** | 跨事务状态投影 + V1.3 §5.1 解耦 `stack_status`（`response/3`）与受限 `submit_stack`，保持 `response/1`/`response/2` 严格向后兼容 |
| `host/greenhouse-manager/src/greenhouse_manager/runtime/t1_ota_ipc.py` | **扩展** | 客户端支持 `stack_status`（`response/3`）并自动向旧宿主回退；兼容 `status_detail_degraded` |
| `tools/n3w_t1_core_updater_ha_recovery_startup.py` | **扩展** | 接入 `StackOtaEngine` 至 `main()` 恢复循环及三项 `--check-*` 守卫；扩展安全错误码白名单 |
| `tools/n3w_t1_core_updater_ha_recovery_deploy.py` | **扩展** | `_require_idle()` 接入 5 文件互斥；`MODULES` 纳入 4 个新 stack 模块；`DESTINATIONS` 纳入 2 份 Broker drop-in |
| `tools/n3w_t1_core_updater.py` | **扩展** | 暴露 `stack-prepare`、`stack-install`、`stack-recover`、`stack-status` CLI 子命令 |
| `infra/n3w-t1/systemd/n3w-t1-ha-recovery-{startup,retry}.service` | **扩展** | 使用 `ConditionPathExists=|` 同时监听 `homeassistant-usb-upgrade.json`、`broker-upgrade.json` 与 `stack-upgrade.json` |

---

## 5. 待用户拍板确认的设计要点（MOTA-01 审阅门禁）

在启动 `MOTA-02` 编码前，请确认以下 4 项关键设计决策：

1. **顶层协调架构**：采用独立的 `StackOtaEngine`（`stack-upgrade.json`，`S0`–`S9A`/`S9B`）复用底层原语，而非串联调用现有三套单组件引擎（保证单次原子整套提交 + 既有单组件 425+ 回归零退化）。
2. **Manager 静止数据备份**：在多组件升级涉及 Manager 时，纳入 `/var/lib/greenhouse-manager/{manager,n3w}` 的本机动态测容快照与 `renameat2(RENAME_EXCHANGE)` 幂等原子恢复（与 Broker 保持同级数据安全，无 U 盘依赖）。
3. **Broker 阶段门禁 + 单次 Services 重启**：当组合包含 Broker 时，先切 Broker 并通过 Broker 安全门禁，再切 Manager/HA 并单次拉起 Services（停机时间减半，且 Broker 失败时不触碰 Manager 绑定也不触发内部 HA 旧镜像释放）。
4. **`MOTA-08` 备用 T1 实机验收范围**：
   - **默认必测（Batch 1–3）**：基于纯本机路径的 `Broker + Manager` 组合（Batch 1 正常整套提交、Batch 2“Broker 成功 + Manager 故障注入”跨组件全量逆序回滚、Batch 3 跨组件边界 `SIGKILL` + 真实 `systemctl reboot` 续办）；
   - **可选扩展（Batch 4，按届时单独授权决定）**：基于绑定 U 盘路径的 `Broker + Manager + HA` 三组件全栈整套提交与“前两项成功 + HA 故障注入”三组件逆序全回滚（`MOTA-03`–`MOTA-05` 源码与本地模拟矩阵会完整实现并验证这两条路径）。

---

## 6. 安全、治理与下游边界

- **权限隔离不变**：Manager 与 HA 继续运行在非特权容器内，无 Docker socket、无 root 权限，仅能通过 `/run/n3w/t1-ota/ha-ota.sock`（`SO_PEERCRED` UID 999）提交受限意图或查询脱敏状态。
- **零密文落盘（`KF-160` 防护）**：`stack-upgrade.json` 与 `stack_status` 强制经过敏感键校验，绝不落盘或外显 MQTT 密码、证书私钥或原始授权口令；公开仓库扫描 `check_public_repository_safety.py` 每次提交必过。
- **分级授权红线**：`MOTA-01`–`MOTA-06` 全程在本地与云端 VM 内完成，不触碰备用 T1；`MOTA-07`（备用 T1 只读预检）与 `MOTA-08`（备用 T1 实机验收）分别设有硬停机门禁，须获独立明确授权。
- **下游阶段顺承**：`MOTA-09` 阶段闭环并确认 `UNARCHIVED_CRITICAL_RESULT_COUNT=0` 后，再按路线图依次推进 Stage S2（`UOTA` 执行器签名自更新）-> Stage S3（`R9` 普通用户 UI 端到端产品验收）-> Stage S4（`R10` 正式主仓库合并与发布准备）。
