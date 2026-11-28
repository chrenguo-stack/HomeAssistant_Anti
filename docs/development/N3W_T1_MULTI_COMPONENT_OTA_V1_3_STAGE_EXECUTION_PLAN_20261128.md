# N3-W T1 Core Stack OTA V1.3 — Stage S1 多组件整套提交阶段执行计划 (2026-11-28)

> 本计划遵循 `docs/development/templates/STAGE_EXECUTION_PLAN_TEMPLATE.md` 规范。
> 产品架构上位权威：`docs/development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.3_20261123.md`。
> 路线编排交接权威：`docs/development/N3W_T1_CORE_STACK_OTA_V1_3_POST_BROKER_ROADMAP_AND_NEW_CHAT_HANDOFF_20261128.md`。
> 技术详细设计权威：`docs/development/N3W_T1_MULTI_COMPONENT_OTA_V1_3_ARCHITECTURE_AND_DESIGN_20261128.md`。

---

## 1. 计划身份

```text
PLAN_ID=N3W_T1_CORE_STACK_OTA_V1_3_MULTI_COMPONENT_OTA_PLAN_20261128
PLAN_VERSION=1.0
PLAN_STATUS=DRAFT

LONG_TERM_GOAL=完成 T1_Core_Stack OTA V1.3 全栈四组件（Manager、HomeAssistant、Broker、Updater）及多组件整套提交的产品级交付
STAGE_GOAL=完成多组件整套提交 OTA（Broker+Manager 纯本机路径与含 HA 绑定 U 盘路径）的详细设计、源码实现、跨组件模拟与 Docker 隔离验证、systemd 触发与 IPC 解耦升级、备用 T1 实机物理验收及闭环归档，同时保证既有 Manager V2、HA V1.3、Broker V1.3 零回归

TARGET_REPOSITORY=chrenguo-stack/HomeAssistant_Anti
BRANCH=feat/t1-multi-component-ota-v1-3-20261128
BASE_BRANCH=feat/t1-broker-ota-v1-3-20261127
BASE_BROKER_STAGE_CLOSURE_HEAD=973c7de
TASK_CHAIN_MUTATION_ALLOWED=false
```

- 上位路线 / 产品 authority：`docs/development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.3_20261123.md`
- 技术设计 authority：`docs/development/N3W_T1_MULTI_COMPONENT_OTA_V1_3_ARCHITECTURE_AND_DESIGN_20261128.md`
- 创建原因：Manager V2、Home Assistant V1.3（`R8V13-14`）与 Broker V1.3（`BOTA-09`）均已 `CLOSED_PASS`（`UNARCHIVED_CRITICAL_RESULT_COUNT=0`），按 Post-Broker 路线编排正式启动 Stage S1 多组件整套提交 OTA。
- 适用范围：斐讯 T1 上由 `local/n3w-mosquitto:*`、`local/greenhouse-manager:*`、`local/n3w-homeassistant:*`（`linux/arm64`）组成的已批准 `StackRelease` 多组件组合升级、原子提交、跨组件逆序回滚、宿主恢复与脱敏 IPC 投影。

---

## 2. 范围

### IN_SCOPE
- 统一多组件事务状态机（`stack-upgrade.json`，`S0`–`S9A`/`S9B`）与 5 文件全覆盖跨事务互斥守卫（同步补齐 `HaUsbStateStore` 与 `ha_recovery_deploy._require_idle()` 漏检缺口）。
- `infra/n3w-t1/systemd/n3w-t1-ha-recovery-{startup,retry}.service` 升级为 `ConditionPathExists=|`（同时覆盖 HA、Broker、Stack），并将 2 份 Broker drop-in 收敛进确定性安装包。
- `tools/n3w_t1_core_stack_release.py` 扩展执行顺序、介质策略与 `StackReleaseBundle` 校验（保持旧 API 兼容）。
- Manager 持久化目录（`/var/lib/greenhouse-manager/{manager,n3w}`）静止快照、动态 `/` 容量准入与 `renameat2(RENAME_EXCHANGE)` 幂等原子恢复。
- `StackOtaEngine` 多组件协调引擎（`Broker + Manager` 纯本机路径 + 含 `HA` 绑定 U 盘路径）、`flock`+`/run` 双安全启动许可、Broker 阶段门禁、严格逆序回滚及宿主启动/定时恢复接入。
- V1.3 §6 多组件按影响整套验收器与 V1.3 §5.1 解耦 IPC 投影（旧 `response/1`/`response/2` 严格向后兼容 + 新 `stack_status` `response/3` & `submit_stack`）。
- 完整单元测试、全边界中断/崩溃/重启/成对故障注入模拟矩阵、本地 Docker 集成测试与全量等价 CI。
- （经独立授权后）备用 T1 严格只读预检与分批实机物理验收。

### OUT_OF_SCOPE
- 修改已验收的 Manager V2、HA USB V1.3、Broker V1.3 单组件业务行为（仅补齐统一互斥与启动条件兼容）。
- `T1_Core_Updater` 自身签名自更新与 checker 升级链路（**Stage S2 `UOTA-01`–`UOTA-07`**）。
- R9 普通用户 UI 端到端产品验收（**Stage S3 `R9-01`–`R9-06`**）。
- R10 合并至正式主仓库 `chrenguo-stack/HomeAssistant` `main`、刷新 `infra/n3w-t1/production/t1-core-stack-current.json`、打发布标签或推送生产 T1（**Stage S4 `R10-01`–`R10-05`**）。

---

## 3. 完整任务链

```text
TASK_CHAIN=
MOTA-01 (只读审计 + 多组件整套提交详细设计文档 + Stage S1 执行计划)
→ MOTA-02 (Stack 状态机、5 文件统一互斥、systemd ConditionPathExists=| 修复、Manager 静止备份与多组件动态容量准入)
→ MOTA-03 (StackOtaEngine 协调引擎：Broker+Manager 纯本机路径 & 含 HA 绑定 U 盘路径、逆序回滚与宿主恢复接入)
→ MOTA-04 (V1.3 §6 多组件按影响整套验收器 + V1.3 §5.1 解耦 IPC 投影与 Manager 客户端适配)
→ MOTA-05 (全边界中断/崩溃/重启模拟矩阵 + 观察链路 vs 业务故障成对注入 + 本地 Docker 集成验证)
→ MOTA-06 (本地全量等价 CI + 独立源码复核 + 确定性 ha-recovery.pyz 与 systemd 候选包构建)
→ MOTA-07 (备用 T1 严格只读预检与候选组合冻结 — 需单独明确授权)
→ MOTA-08 (备用 T1 分批实机物理验收：整套提交 / 跨组件逆序回滚 / SIGKILL+真实 reboot 续办 — 需单独明确授权)
→ MOTA-09 (独立追溯审计、Stage S1 最终验收结论、同步 N3W_CURRENT_STATE.md 与阶段闭环)

INITIAL_TASK=MOTA-01
```

---

## 4. 任务节点

### MOTA-01 — 只读审计 + 详细设计文档 + 阶段执行计划
```text
TASK_ID=MOTA-01
GOAL=完成现有 stack_release、Manager/HA/Broker 状态机、IPC 与 systemd 触发单元的只读审计，产出可落地的详细设计与 Stage S1 执行计划
PRECONDITIONS=BOTA-09 CLOSED_PASS (UNARCHIVED_CRITICAL_RESULT_COUNT=0)，已从 feat/t1-broker-ota-v1-3-20261127 切出 feat/t1-multi-component-ota-v1-3-20261128
ACTIONS=1. 只读审计 8 处核心缺口；2. 编写《多组件整套提交详细设计文档》与本阶段执行计划；3. 通过公开仓库安全扫描并推送至 HomeAssistant_Anti
EXIT_CRITERIA=两份文档归档入仓、public-repository-safety PASS、无任何产品源码或 T1 修改、用户审阅确认方案
EVIDENCE=N3W_T1_MULTI_COMPONENT_OTA_V1_3_ARCHITECTURE_AND_DESIGN_20261128.md + 本计划文档
NEXT_TASK=MOTA-02
STOP_BOUNDARY=推送后停机，等待用户审阅确认方案并明确拍板后方可启动 MOTA-02（不修改产品源码、不触碰备用 T1）
```

### MOTA-02 — 状态机、统一互斥、systemd 触发修复、Manager 备份与动态容量
```text
TASK_ID=MOTA-02
GOAL=落地 stack-upgrade.json 持久状态机、5 文件统一互斥、systemd ConditionPathExists=| 修复、Manager 静止备份/原子恢复与 StackReleaseBundle 规划扩展
PRECONDITIONS=MOTA-01 方案获用户确认，PLAN_STATUS 更新为 ACTIVE
ACTIONS=1. 扩展 tools/n3w_t1_core_stack_release.py（build_stack_execution_plan 与 StackReleaseBundle）；2. 实现 tools/n3w_t1_core_updater_stack_state.py（S0-S9A/S9B、无密文守卫、flock+/run 活锁许可）；3. 实现 tools/n3w_t1_core_updater_manager_backup.py（动态 / 测容、SQLite quick_check、renameat2 幂等原子交换）；4. 补齐 V2StateStore/HaUsbStateStore/BrokerStateStore/ha_recovery_deploy 五文件统一互斥；5. 更新 infra/n3w-t1/systemd/n3w-t1-ha-recovery-{startup,retry}.service 为 ConditionPathExists=|；6. 编写 RED->GREEN 单元测试
EXIT_CRITERIA=新增状态机/互斥/备份/systemd 单元测试全绿，且既有 425+ 回归测试零失败
EVIDENCE=对应源码 + systemd 单元 + tests/tools/test_n3w_t1_core_updater_stack_state_and_backup.py 全绿结果
NEXT_TASK=MOTA-03
STOP_BOUNDARY=仅本地源码与单测，不触碰备用 T1
```

### MOTA-03 — StackOtaEngine 协调引擎与宿主自治恢复接入
```text
TASK_ID=MOTA-03
GOAL=实现多组件整套提交与严格逆序回滚协调引擎（覆盖 LOCAL_ONLY 与 USB_REQUIRED 两条路径），并接入宿主开机/定时恢复循环与三项 Boot-Guard
PRECONDITIONS=MOTA-02 PASS
ACTIONS=1. 实现 tools/n3w_t1_core_updater_stack.py（prepare、install、advance_or_recover、status、三项 check_* 守卫），包含 Broker 阶段门禁、单次 Services 重启、HA 绑定 U 盘双向容量与旧镜像释放边界、逆序幂等回滚；2. 接入 tools/n3w_t1_core_updater_ha_recovery_startup.py（恢复循环、三项 --check-*、stack_ 错误码白名单）与 tools/n3w_t1_core_updater.py CLI；3. 扩展 ha_recovery_deploy.py 打包清单（4 个新 stack 模块 + 2 份 Broker drop-in）；4. 编写协调引擎与恢复接入单测
EXIT_CRITERIA=Broker+Manager 与含 HA 组合的正向提交/逆序回滚单测全绿，无孤立模块，既有回归零退化
EVIDENCE=对应源码 + tests/tools/test_n3w_t1_core_updater_stack_engine.py 全绿结果
NEXT_TASK=MOTA-04
STOP_BOUNDARY=仅本地源码与单测，不触碰备用 T1
```

### MOTA-04 — V1.3 §6 整套验收器与 V1.3 §5.1 解耦 IPC 投影
```text
TASK_ID=MOTA-04
GOAL=实现 V1.3 §6 多组件按影响整套验收器（三值裁决）与 V1.3 §5.1 恢复/观察解耦 IPC（兼顾旧 Manager 向后兼容）
PRECONDITIONS=MOTA-03 PASS
ACTIONS=1. 实现 tools/n3w_t1_core_updater_stack_acceptance.py（Q1/Q2/Q3 按影响矩阵、先收数再主动探针顺序、PASS/PROVEN_FAIL/EVIDENCE_UNAVAILABLE 有界补验）；2. 扩展 tools/n3w_t1_core_updater_ha_ipc.py（跨文件状态投影、response/1&2 兼容、新增 stack_status response/3 与受限 submit_stack、status_detail_degraded 隔离降级、只读查询不变量）；3. 适配 host/greenhouse-manager/src/greenhouse_manager/runtime/t1_ota_ipc.py 与相关 Manager 单测
EXIT_CRITERIA=验收器正反对照测试、IPC 兼容与降级解耦测试、Manager 客户端测试全绿
EVIDENCE=对应源码 + tests/tools/test_n3w_t1_core_updater_stack_acceptance.py + IPC/Manager 测试全绿结果
NEXT_TASK=MOTA-05
STOP_BOUNDARY=仅本地源码与单测，不触碰备用 T1
```

### MOTA-05 — 全边界中断模拟矩阵、成对故障注入与 Docker 集成测试
```text
TASK_ID=MOTA-05
GOAL=用确定性模拟与本地 Docker 集成测试彻底验证多组件全生命周期的中断续办、跨组件回滚、成对故障注入与终态不可重放
PRECONDITIONS=MOTA-04 PASS
ACTIONS=1. 构建确定性模拟矩阵：Broker 成功 + Manager 失败逆序全回滚、Broker+Manager 成功 + HA 失败三组件逆序全回滚（含缺原盘 RECOVERY_MEDIA_REQUIRED 续办）、S5/S6/S7/S8 各关键边界 SIGKILL 与跨 reboot 恢复、DATA_RESTORE PUBLISHED 二次 SIGKILL 零重复覆盖、终态 S9A/S9B 不可重放；2. 构建 V1.3 §9 成对故障注入测试（观察链路/status 损坏但恢复正常 vs 观察链路正常但业务损坏）；3. 运行本地 Docker 隔离集成测试验证真实 Broker + Manager 数据目录与安全探针
EXIT_CRITERIA=全部中断模拟、成对故障注入与 Docker 集成测试 0 失败，双终态合同无违例
EVIDENCE=tests/tools/test_n3w_t1_core_updater_stack_simulation.py 与全绿测试记录
NEXT_TASK=MOTA-06
STOP_BOUNDARY=仅本地模拟与 VM Docker 隔离环境，不触碰备用 T1
```

### MOTA-06 — 本地全量等价 CI、独立源码复核与确定性候选包构建
```text
TASK_ID=MOTA-06
GOAL=在收敛代码头上运行全量等价 CI（含全部 Manager/HA/Broker/Stack 回归）、完成独立安全/架构源码复核，构建并锁定确定性部署候选包
PRECONDITIONS=MOTA-05 PASS
ACTIONS=1. 运行全量 tools + greenhouse-manager pytest（TMPDIR=/dev/shm）与 Docker 隔离集成测试；2. 运行 public-repository-safety 全仓扫描与 systemd-analyze verify；3. 独立核查权限边界、无密文落盘、模块可达性（零孤立模块）；4. 构建确定性 ha-recovery.pyz 与完整 systemd/drop-in 候选包并记录 exact SHA256 与 manifest；5. 归档 MOTA-06 复核与 MOTA-07 交接报告
EXIT_CRITERIA=全量测试 0 失败、安全扫描 PASS、systemd verify PASS、候选包 SHA256 锁定、UNARCHIVED_CRITICAL_RESULT_COUNT=0
EVIDENCE=MOTA-06 复核构建闭环文档 + 候选包 SHA256
NEXT_TASK=MOTA-07
STOP_BOUNDARY=硬停机边界：进入备用 T1 只读预检 MOTA-07 前必须停机并请求用户明确授权
```

### MOTA-07 — 备用 T1 严格只读预检（需单独授权）
```text
TASK_ID=MOTA-07
GOAL=零写入核查备用 T1 实时三组件基线、/ 与 U 盘空间、Manager/Broker 数据目录大小与权限、systemd 单元状态，并冻结实机验收候选 StackRelease 清单
PRECONDITIONS=MOTA-06 CLOSED_PASS 且获得用户明确只读预检授权
ACTIONS=在备用 T1 上运行受控纯 Python 3.9 stdlib 只读预检脚本（T1_MUTATION=false），核验基线并冻结候选组合清单（Broker+Manager 及按需含 HA）
EXIT_CRITERIA=备用 T1 基线满足全部多组件准入条件、HARD_BLOCKERS=NONE、T1_MUTATION=false、报告归档入仓
EVIDENCE=MOTA-07 只读预检闭环报告 + 冻结候选清单 SHA256
NEXT_TASK=MOTA-08
STOP_BOUNDARY=硬停机边界：只读预检 PASS 不构成写入授权；进入 MOTA-08 实机验收前必须停机并请求分批实机写入/重启授权
```

### MOTA-08 — 备用 T1 分批实机物理验收（需单独授权）
```text
TASK_ID=MOTA-08
GOAL=在备用 T1 真机上分批验证多组件整套提交、跨组件逆序全量回滚（含数据金丝雀消除）以及跨组件边界 SIGKILL + 真实 systemctl reboot 自治续办
PRECONDITIONS=MOTA-07 CLOSED_PASS 且获得用户明确分批实机写入/重启授权
ACTIONS=分批执行并逐批归档（UNARCHIVED_CRITICAL_RESULT_COUNT=0 后方可进入下一批）：
- Batch 1：部署收敛后确定性 ha-recovery.pyz + systemd ConditionPathExists=| 单元，执行正常 Broker+Manager 整套提交（S9A_COMMITTED）与整套 §6 验收 + IPC stack_status 核验；
- Batch 2：执行“Broker 切换成功、Manager 故障注入”跨组件全量逆序回滚（S9B_ROLLED_BACK），验证 Manager/Broker 金丝雀消除、原版完整恢复、0 匿名卷、终态不重放与容量不足 fail-closed；
- Batch 3：执行跨组件边界 SIGKILL（S5/S6/S8 PUBLISHED 二次中断）+ 真实 systemctl reboot 开机自治恢复与终态跨重启不可变性验证；
- Batch 4（可选，按届时单独授权）：含绑定 U 盘的 Broker+Manager+HA 三组件整套提交或跨组件逆序全回滚验收
EXIT_CRITERIA=全部授权批次实机 PASS，备用 T1 收敛至健康基线，无孤立容器/匿名卷泄漏，所有实机证据归档入仓
EVIDENCE=MOTA-08 各批次实机验收闭环文档与全部终态事务 SHA256
NEXT_TASK=MOTA-09
STOP_BOUNDARY=实机全部批次证据归档至 UNARCHIVED_CRITICAL_RESULT_COUNT=0 后方可进入 MOTA-09
```

### MOTA-09 — 独立追溯审计与 Stage S1 闭环
```text
TASK_ID=MOTA-09
GOAL=完成源码头、确定性部署包、测试证据与实机事务的独立追溯审计，输出 Stage S1 最终验收结论，同步 N3W_CURRENT_STATE.md 并关闭 Stage S1
PRECONDITIONS=MOTA-08 CLOSED_PASS 且 UNARCHIVED_CRITICAL_RESULT_COUNT=0
ACTIONS=独立核对源码头、ha-recovery.pyz 字节级可复现性、已知故障防护与全部实机终态事务；更新 N3W_CURRENT_STATE.md 与本计划状态为 CLOSED；产出 Stage S2（UOTA）交接摘要
EXIT_CRITERIA=全部 STAGE_EXIT_CRITERIA 满足，UNARCHIVED_CRITICAL_RESULT_COUNT=0
EVIDENCE=Stage S1 最终验收结论文档 + N3W_CURRENT_STATE.md 同步提交
NEXT_TASK=STAGE_CLOSED (下游独立授权：Stage S2 UOTA 执行器签名自更新 -> Stage S3 R9 -> Stage S4 R10)
STOP_BOUNDARY=阶段闭环停机，不自动进入 Stage S2 (UOTA) / Stage S3 (R9) / Stage S4 (R10)
```

---

## 5. 阶段完成条件

```text
STAGE_EXIT_CRITERIA=
- 多组件整套提交详细设计与 S0-S9A/S9B 状态机严格满足 V1.3 产品架构与 module-lifecycle-rules.md（零孤立模块）
- 5 文件统一跨事务互斥守卫与 systemd ConditionPathExists=| 触发修复全部落地并经测试与真机验证
- 已验收的 Manager Generic V2、Home Assistant V1.3、Broker V1.3 全量回归测试零退化
- 全边界中断/崩溃/重启模拟矩阵、观察链路 vs 业务故障成对注入测试与本地 Docker 隔离集成测试全部 PASS
- IPC 严格满足 V1.3 §5.1 恢复/观察解耦（stack_status response/3 + status_detail_degraded）且旧版 response/1&2 零破坏
- 备用 T1 分批实机验收通过多组件正常整套提交、前项成功/末项失败跨组件全量逆序回滚及 SIGKILL + 真实 reboot 自治续办
- 对外终态合同严格仅两种（SUCCESS/COMMITTED 或 FAILURE/ROLLED_BACK），无第三终态暴露
- 源码、测试、确定性候选包、实机终态事务与归档记录完全绑定，UNARCHIVED_CRITICAL_RESULT_COUNT=0
```

---

## 6. 任务链变更记录

| Revision | Commit | Change | Reason | Current State synchronized |
|---|---|---|---|---|
| v1.0 | `PENDING` | 初始 Stage S1 多组件整套提交 OTA 执行计划（`MOTA-01`–`MOTA-09`） | Post-Broker 路线交接后按编排正式启动 `MOTA-01` 只读审计与详细设计 | 待用户审阅确认后在激活 `MOTA-02` 时同步 |

任何增加、删除、重排任务节点或范围变化都必须先修改本文件并留下 Git 记录。

---

## 7. Current State / Handoff 绑定

本计划经用户审阅确认并由 `DRAFT` 转为 `ACTIVE` 后，将在 `docs/development/N3W_CURRENT_STATE.md` 中绑定：

```text
MASTER_TASK_DOCUMENT=docs/development/N3W_T1_MULTI_COMPONENT_OTA_V1_3_STAGE_EXECUTION_PLAN_20261128.md
ACTIVE_STAGE_ID=N3W_T1_CORE_STACK_OTA_V1_3_MULTI_COMPONENT_OTA
CURRENT_TASK_ID=MOTA-02
NEXT_TASK_ID=MOTA-03
TASK_ALIGNMENT=PASS
```
