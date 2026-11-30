# N3-W T1 OTA V1.4 — S1 Source Lineage Audit

日期：2026-11-30
状态：READ_ONLY_SOURCE_AUDIT
用途：为 S1-01 源码 successor/integration candidate 提供精确路径和历史证据；本文件不是合并授权，也不是测试/实机验收。

## 1. 固定提交

| 对象 | 精确提交 |
|---|---|
| V1.4 architecture | 338acf7c2b935a5643696363011c4b09585acc4b |
| main | 36f9f344e7b2783cd65bad3add4b08abcd7dff78 |
| common merge base | 4fde1b7c5cc0aa224fa3574b8b4cc638edd93647 |
| Broker archive | bf98149da1c4d7cf997c87525fb76e7859825b15 |
| Broker product source | dc64425087557fa3d6c3d9e099aa6ba9b8fa980b |
| HA R8 product source | 8bf8a94c071a0db2f6f9f2c12d2f5100b3dadd85 |
| HA R8 archive | 676985216d6b653ff790d9f1109d0bc48ef15bf2 |
| Historical MOTA | f553c174a43f032bed00396e113a0598dc572cc8 |

所有 recursive tree 读取均为 untruncated。

## 2. main 与 Broker archive 的共同祖先差异

| 指标 | 数量 |
|---|---:|
| main 相对共同祖先变更路径 | 23 |
| Broker 相对共同祖先变更路径 | 252 |
| 仅 main 变更 | 19 |
| 仅 Broker 变更 | 248 |
| 双方均变更且最终 blob 不同 | 4 |
| 重叠产品源码内容冲突 | 0 |

四个内容冲突路径：
- docs/development/N3W_CURRENT_STATE.md
- docs/development/N3W_CURRENT_STATE_INDEX.md
- docs/development/N3W_PROJECT_WORKING_CONTEXT.md
- docs/development/templates/STAGE_EXECUTION_PLAN_TEMPLATE.md

处置建议：
1. Current State / Index：以 main 精简现行状态为基础，保留 V1.4/S1 当前坐标；Broker 完整状态与索引快照作为只读历史归档，不把历史长日志直接覆盖当前文件。
2. Project Working Context：保留 main 最新治理、handoff V1.5 与本地开发规则，更新 V1.4 指针；仅吸收仍适用的稳定容量/恢复约束。
3. Stage Execution Plan Template：保留 main 空白通用模板；将 Broker 模板内已关闭的 R8 活动计划实例另存为历史归档，原始 commit/blob 留作来源。
4. KNOWN_FAILURES 不属于上述四个冲突路径，是 Broker-only 变更文件；复核后继承 BOTA-09.2 findings，不擅自分配新 KF 编号。

Broker 相对共同祖先无文件删除。此处为 tree/blob 级比较，不代表 merge、build 或 runtime PASS。

## 3. HA R8 product source 到 Broker product source

HA R8 product source 是 Broker product source 的祖先；commit compare 为 68 commits ahead / 0 behind。精确文件树差异：63 个路径，其中 37 个非文档路径、26 个文档路径。非文档路径分组：14 个 HA / Updater / shared-core 路径，23 个 Broker 专属路径。

### 3.1 HA / Updater / shared-core（14）

- infra/n3w-t1/systemd/n3w-t1-ha-recovery-retry.service
- infra/n3w-t1/systemd/n3w-t1-ha-recovery-startup.service
- tests/tools/test_n3w_t1_core_updater_ha_data_evidence.py
- tests/tools/test_n3w_t1_core_updater_ha_monitoring_evidence.py
- tools/n3w_t1_core_updater.py
- tools/n3w_t1_core_updater_ha_acceptance.py
- tools/n3w_t1_core_updater_ha_data_evidence.py
- tools/n3w_t1_core_updater_ha_recovery_deploy.py
- tools/n3w_t1_core_updater_ha_recovery_startup.py
- tools/n3w_t1_core_updater_ha_usb_state.py
- tools/n3w_t1_core_updater_host.py
- tools/n3w_t1_core_updater_v2.py
- tools/n3w_t1_core_updater_v2_common.py
- tools/n3w_t1_core_updater_v2_state.py

### 3.2 Broker 专属（23）

- infra/n3w-t1/systemd/n3wfc4-broker-activation.service.d/ota-broker-recovery.conf
- infra/n3w-t1/systemd/n3wfc4-broker-certificate-lifecycle.service.d/ota-broker-recovery.conf
- infra/n3w-t1/upgrades/broker-2.1.4-compatibility-review.json
- infra/n3w-t1/upgrades/broker-2.1.4.json
- tests/tools/test_n3w_t1_broker_ota_bota07_readonly_preflight.py
- tests/tools/test_n3w_t1_broker_ota_bota08_batch1.py
- tests/tools/test_n3w_t1_broker_ota_bota08_batch2.py
- tests/tools/test_n3w_t1_broker_ota_bota08_batch3.py
- tests/tools/test_n3w_t1_core_updater_a2.py
- tests/tools/test_n3w_t1_core_updater_broker_acceptance.py
- tests/tools/test_n3w_t1_core_updater_broker_compatibility.py
- tests/tools/test_n3w_t1_core_updater_broker_engine.py
- tests/tools/test_n3w_t1_core_updater_broker_state_and_backup.py
- tests/tools/test_n3w_t1_ota_r8v13_13_executors.py
- tools/execution_packages/n3w/t1_broker_ota_bota07/N3W_T1_BROKER_OTA_BOTA07_READONLY_PREFLIGHT_20261127.py
- tools/execution_packages/n3w/t1_broker_ota_bota08/N3W_T1_BROKER_OTA_BOTA08_BATCH1_DEPLOY_AND_COMMIT_20261127.py
- tools/execution_packages/n3w/t1_broker_ota_bota08/N3W_T1_BROKER_OTA_BOTA08_BATCH2_ROLLBACK_AND_CAPACITY_20261127.py
- tools/execution_packages/n3w/t1_broker_ota_bota08/N3W_T1_BROKER_OTA_BOTA08_BATCH3_SIGKILL_AND_REBOOT_20261127.py
- tools/execution_packages/n3w/t1_ota_r8v13_13/N3W_T1_R8V13_13_KF159_PYZ_REPLACEMENT_AND_TX_E4_CLOSURE_20261127.py
- tools/n3w_t1_core_updater_broker.py
- tools/n3w_t1_core_updater_broker_acceptance.py
- tools/n3w_t1_core_updater_broker_backup.py
- tools/n3w_t1_core_updater_broker_state.py

### 3.3 文档（26）

- docs/development/KNOWN_FAILURES_AND_REGRESSION_GUARDS.md
- docs/development/N3W_CURRENT_STATE.md
- docs/development/N3W_CURRENT_STATE_INDEX.md
- docs/development/N3W_T1_BOTA092_LOCAL_VALIDATION_ROUTE_RESTORATION_20261129.md
- docs/development/N3W_T1_BOTA092_NATIVE_LINUX_ATTEMPT01_ENVIRONMENT_CORRECTION_20261129.md
- docs/development/N3W_T1_BOTA092_NATIVE_LINUX_VALIDATION_ENTRY_20261129.md
- docs/development/N3W_T1_BOTA092_NATIVE_LINUX_VALIDATION_PASS_CANDIDATE_BINDING_20261129.md
- docs/development/N3W_T1_BOTA092_S5_DEPLOYMENT_CLOSURE_20261129.md
- docs/development/N3W_T1_BOTA092_S5_READONLY_BASELINE_EVIDENCE_20261129.md
- docs/development/N3W_T1_BOTA092_S6_BOOT_HEALTH_GATE_FINDING_20261129.md
- docs/development/N3W_T1_BROKER_OTA_V1_3_ARCHITECTURE_AND_DESIGN_20261127.md
- docs/development/N3W_T1_BROKER_OTA_V1_3_BOTA06_CLOSURE_AND_BOTA07_HANDOFF_20261127.md
- docs/development/N3W_T1_BROKER_OTA_V1_3_BOTA07_READONLY_PREFLIGHT_CLOSURE_20261127.md
- docs/development/N3W_T1_BROKER_OTA_V1_3_BOTA08_BATCH1_COMMIT_CLOSURE_20261127.md
- docs/development/N3W_T1_BROKER_OTA_V1_3_BOTA08_BATCH2_ROLLBACK_AND_CAPACITY_CLOSURE_20261127.md
- docs/development/N3W_T1_BROKER_OTA_V1_3_BOTA08_BATCH3_SIGKILL_AND_REBOOT_CLOSURE_20261127.md
- docs/development/N3W_T1_BROKER_OTA_V1_3_BOTA091_LIVE_REVERIFY_PROGRESS_20261129.md
- docs/development/N3W_T1_BROKER_OTA_V1_3_BOTA092_NATIVE_LINUX_VALIDATION_PENDING_MINI_HANDOFF_20261129.md
- docs/development/N3W_T1_BROKER_OTA_V1_3_BOTA092_STARTUP_DISPATCH_REPAIR_PROGRESS_20261129.md
- docs/development/N3W_T1_BROKER_OTA_V1_3_BOTA09_FINAL_ACCEPTANCE_CLOSURE_20261127.md
- docs/development/N3W_T1_BROKER_OTA_V1_3_STAGE_EXECUTION_PLAN_20261127.md
- docs/development/N3W_T1_CORE_STACK_OTA_V1_3_POST_BROKER_ROADMAP_AND_NEW_CHAT_HANDOFF_20261128.md
- docs/development/N3W_T1_OTA_V1_3_R8V13_13_INTERRUPTION_AND_REBOOT_CLOSURE_20261127.md
- docs/development/N3W_T1_OTA_V1_3_R8V13_14_FINAL_ACCEPTANCE_CLOSURE_20261127.md
- docs/development/N3W_T1_OTA_V1_3_R8_BASELINE_67698521_A2_VERIFICATION_AND_PRE_R9_HARDENING_20261128.md
- docs/development/templates/STAGE_EXECUTION_PLAN_TEMPLATE.md

这些路径保留了 HA R8、pre-R9 修复、BOTA-07/08/09.2 测试和执行包的历史来源。历史执行包留存不等于允许重新执行。

## 4. Broker archive 与历史 MOTA

- Broker product source dc644250... 到 Broker archive bf98149... 的增量是六份文档；未改变精确产品源码。
- Broker archive bf98149... 到历史 MOTA f553c... 的增量是四份文档；未发现新增多组件协调器源码。
- 历史 MOTA 执行链保持 STOPPED；不恢复旧授权。

## 5. Mac 本地分支仅作历史旁证

操作员提供的本地分支 HEAD：
- Broker local b6f506fbd1efd20c0eee2bc244b36d7ea32f1625：Broker archive 前 52 commits。
- fix/r8 local de7748da1d6fc99b2b7bb9869aa6b83fc7cda303：Broker archive 前 80 commits。
- review/r8 local b42fd47125f4641827f3ac9dd90ce6f98b476693：Broker archive 前 118 commits。

三个提交均为 Broker archive 的祖先。未取得完整 git status / ignored / untracked 输出，因此本地工作区清洁状态 UNKNOWN。旧工作区未被修改、删除、reset、reclone 或 fast-forward；GitHub 是 S1 远端工作区与源码权威。

## 6. 候选集成策略（尚未执行）

建议创建独立 S1 source-successor branch，以 V1.4 S1 review branch 为第一父提交、Broker archive bf98149... 为第二父提交，保留双方提交历史；按第 2 节处理四个文档冲突。不要直接合并 Broker PR #7 到 main。

这是重要分支集成，当前尚未执行，必须取得用户明确授权。PR #8 是 V1.4 架构文档 PR；PR #9 是本计划/状态 stacked review PR。两者均未合并。

## 7. 审计边界

本报告只证明精确 Git tree、commit ancestry 与路径差异。它不证明候选 merge 可构建、测试可通过、T1 实机可运行或产品可发布。后续候选必须独立执行源码复核、包内入口/依赖/manifest/systemd 审查、适用 CI 和隔离实验室回归。