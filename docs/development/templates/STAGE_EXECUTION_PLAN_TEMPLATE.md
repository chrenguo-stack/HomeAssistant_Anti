# N3-W 阶段执行计划模板 V1.0

`STAGE_EXECUTION_PLAN_TEMPLATE_VERSION=1.0`

> 使用前先阅读 `docs/development/STAGE_EXECUTION_PLAN_STANDARD.md`。
> 本模板只定义任务链；产品技术设计应引用对应 architecture / ADR / source authority，不在这里重复创造。

## 1. 计划身份

```text
PLAN_ID=<stable id>
PLAN_VERSION=<version>
PLAN_STATUS=<DRAFT|ACTIVE|PAUSED|CLOSED>

LONG_TERM_GOAL=<长期目标>
STAGE_GOAL=<本阶段目标>

TASK_CHAIN_MUTATION_ALLOWED=false
```

- 上位路线／产品 authority：<路径或固定链接>
- 创建原因：<为什么需要这个阶段计划>
- 适用范围：<系统/组件/版本>

## 2. 范围

### IN_SCOPE

- <...>

### OUT_OF_SCOPE

- <...>

## 3. 完整任务链

```text
TASK_CHAIN=
<TASK-01>
→ <TASK-02>
→ <TASK-03>
→ <TASK-N>

INITIAL_TASK=<TASK-01>
```

> 这里必须展示整个阶段的后续任务链，不能只写“下一步”。

## 4. 任务节点

### <TASK-01> — <标题>

```text
TASK_ID=<TASK-01>
GOAL=<...>
PRECONDITIONS=<...>
ACTIONS=<...>
EXIT_CRITERIA=<...>
EVIDENCE=<...>
NEXT_TASK=<TASK-02>
STOP_BOUNDARY=<...>
```

### <TASK-02> — <标题>

```text
TASK_ID=<TASK-02>
GOAL=<...>
PRECONDITIONS=<...>
ACTIONS=<...>
EXIT_CRITERIA=<...>
EVIDENCE=<...>
NEXT_TASK=<TASK-03>
STOP_BOUNDARY=<...>
```

<!-- 按实际任务数量继续增加。 -->

## 5. 阶段完成条件

```text
STAGE_EXIT_CRITERIA=
- <...>
- <...>
```

只有满足这些条件后，才能把本计划标记为 `CLOSED` 并进入下一阶段。

## 6. 任务链变更记录

| Revision | Commit | Change | Reason | Current State synchronized |
|---|---|---|---|---|
| <v1> | <sha> | initial chain | <reason> | <yes/no> |

任何增加、删除、重排任务节点或范围变化都必须先修改本文件并留下 Git 记录。

## 7. Current State / Handoff 绑定

计划激活后，在 `N3W_CURRENT_STATE.md` 和新生成 handoff 中维护：

```text
MASTER_TASK_DOCUMENT=<this file>
MASTER_TASK_DOCUMENT_SHA=<current blob or fixed commit>
ACTIVE_STAGE_ID=<...>
CURRENT_TASK_ID=<...>
NEXT_TASK_ID=<...>
TASK_ALIGNMENT=PASS
```

---

# 当前活动计划实例：T1 Core Stack OTA V1.3 / R8 备用 T1 代表性验收

> 本节是当前活动阶段的 master task-chain authority。上面的 V1.0 通用模板骨架继续保留；本节按
> `docs/development/STAGE_EXECUTION_PLAN_STANDARD.md` 建立具体任务链。
> 产品行为、容量算法、事务状态机和安全边界继续以 V1.3 architecture / source authority 为准。

## A. 计划身份

```text
PLAN_ID=N3W_T1_CORE_STACK_OTA_V1_3_R8_PHYSICAL_ACCEPTANCE
PLAN_VERSION=1.0
PLAN_STATUS=CLOSED

LONG_TERM_GOAL=完成 Home Assistant OTA V1.3 的代表性实机成功、故障恢复、完整回滚和中断续办验收
STAGE_GOAL=在备用 T1 上先建立 exact 2026.10.0 前驱基线，再完成 fresh R8 2026.10.0->2026.10.4 全路径验收

TASK_CHAIN_MUTATION_ALLOWED=false
```

- 上位路线／产品 authority：`docs/development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.3_20261123.md`
- 当前状态 authority：`docs/development/N3W_CURRENT_STATE.md`
- R8 predecessor preparation source alignment：`docs/development/N3W_T1_OTA_V1_2_R8_EXISTING_TRANSACTION_PREDECESSOR_PREPARATION_SOURCE_ALIGNMENT_20261123.md`
- 创建原因：原路线中的“fresh R8 / V1.3 transaction”需要拆成两个独立事务，避免把“建立 10.0 测试起点”和“正式 R8 10.0→10.4 代表性升级”混为同一事务。
- 适用范围：备用 T1、Home Assistant 单组件 OTA V1.3、R8 代表性实机验收。
- Broker OTA：`DEFERRED_UNTIL_HA_OTA_ACCEPTANCE_CLOSED`。

## B. 范围

### IN_SCOPE

- V1.3 exact source / CI / package 闭环及其已取得证据；
- V1.3 updater 在备用 T1 的部署与旧事务兼容接管；
- 旧维护事务安全终结及进入 fresh transaction 前的运行环境收敛；
- 事务 A：`2026.10.4 -> 2026.10.0` 前驱基线准备与完整 U0-U13 终态；
- exact、健康 `2026.10.0` 基线确认；
- 事务 B：真正的 fresh R8 `2026.10.0 -> 2026.10.4` 正常成功路径；
- target / predecessor / protected-data backup 三类动态容量不足验收；
- 真实安装、启动、业务验收和恢复类 fault injection；
- 完整 U13B rollback；
- 关键持久化边界的中断 / 断电续办；
- R8 V1.3 最终验收结论和证据归档。

### OUT_OF_SCOPE

- Broker OTA 的首次开发与验收；
- 多组件 Core Stack 整套提交验收；
- PR merge、release、生产发布；
- 与 R8 当前验收无关的功能扩展。

## C. 完整任务链

```text
TASK_CHAIN=
R8V13-01 V1.3 exact CI/package closure
→ R8V13-02 V1.3 updater 部署到备用 T1
→ R8V13-03 现有旧 U1 只读 rebind
→ R8V13-04 旧 U1 -> V1.3 动态容量 U4 兼容性验证
→ R8V13-05 结束旧维护事务并收敛 fresh transaction 前运行环境
→ R8V13-06 事务 A fresh PREPARE：2026.10.4 -> 2026.10.0 到 U4
→ R8V13-07 事务 A INSTALL/cutover：U5 -> U13A 或自动 U13B
→ R8V13-08 exact 2026.10.0 健康前驱基线确认
→ R8V13-09 事务 B fresh R8：2026.10.0 -> 2026.10.4 正常成功路径
→ R8V13-10 动态容量不足 fault injection
→ R8V13-11 恢复 / 真实故障 fault injection
→ R8V13-12 完整 U13B rollback 验收
→ R8V13-13 关键中断 / 断电续办验收
→ R8V13-14 R8 V1.3 最终验收结论

INITIAL_TASK=R8V13-01
CURRENT_TASK=STAGE_CLOSED
NEXT_TASK=STAGE_CLOSED_OR_R9_PRODUCT_ACCEPTANCE
```

> 事务 A 和事务 B 是两个独立、fresh 的产品事务。任何 terminal transaction 都不得被复活以替代后续 fresh transaction。

## D. 任务节点

### R8V13-01 — V1.3 exact CI/package closure

```text
TASK_ID=R8V13-01
GOAL=冻结用于 R8 实机验收的 exact V1.3 source、CI 与 package authority
PRECONDITIONS=V1.3 architecture 已冻结，源码实现完成
ACTIONS=exact source review；适用测试；CI；artifact/package checksum binding
EXIT_CRITERIA=源码、CI、package 同一 authority 闭环且无未解释失败
EVIDENCE=PR #824；N3W_CURRENT_STATE.md；V1.3 source/package closure records
NEXT_TASK=R8V13-02
STOP_BOUNDARY=无 exact package 或 CI 未闭环时不得实机部署
STATUS=PASS
```

### R8V13-02 — V1.3 updater 部署到备用 T1

```text
TASK_ID=R8V13-02
GOAL=只替换/收敛 V1.3 updater 控制面，不越过当时 HA transaction 边界
PRECONDITIONS=R8V13-01 PASS；备用 T1 fresh read-only rebind；exact artifact 绑定
ACTIONS=部署 exact updater；验证 systemd/socket/timer 和运行时非漂移
EXIT_CRITERIA=updater exact；HA/Manager/Broker 保持健康；HA transaction 未被越界推进
EVIDENCE=V1.3 updater live deployment / KF-144 repair evidence
NEXT_TASK=R8V13-03
STOP_BOUNDARY=运行时或事务身份漂移立即停止
STATUS=PASS
```

### R8V13-03 — 现有旧 U1 只读 rebind

```text
TASK_ID=R8V13-03
GOAL=重新确认旧事务、USB、运行时、目标材料和授权状态
PRECONDITIONS=R8V13-02 PASS
ACTIONS=只读核对 transaction / USB UUID / image refs / service health / authority residues
EXIT_CRITERIA=旧事务真实 durable state 与 exact evidence 一致
EVIDENCE=R8 live rebind records / Current State
NEXT_TASK=R8V13-04
STOP_BOUNDARY=不得因 rebind 结果自行重建或重放事务
STATUS=PASS
```

### R8V13-04 — 旧 U1 → V1.3 动态容量 U4 兼容性验证

```text
TASK_ID=R8V13-04
GOAL=证明 pre-V1.3 / existing transaction 可被 V1.3 动态容量实现安全接管并到达 U4
PRECONDITIONS=R8V13-03 PASS；exact transaction materials 可验证
ACTIONS=兼容接管；per-operation capacity checks；U3/U4 identity/material verification
EXIT_CRITERIA=到达兼容 U4；材料 exact；未伪造历史容量事实；运行时健康
EVIDENCE=V1.3 dynamic USB capacity / schema-v2 U3->U4 live acceptance records
NEXT_TASK=R8V13-05
STOP_BOUNDARY=兼容合同不满足时不得进入 install
STATUS=PASS
```

### R8V13-05 — 结束旧维护事务并收敛 fresh transaction 前运行环境

```text
TASK_ID=R8V13-05
GOAL=终结旧维护事务，并建立后续 fresh HA transaction 所需的 monitoring / Manager self-test 健康运行环境
PRECONDITIONS=旧事务已证明无法作为正式 R8 fresh transaction 继续复用
ACTIONS=安全退休旧事务；Manager successor；candidate monitoring activation；Manager->Broker->HA self-test
EXIT_CRITERIA=旧事务 terminal；不得复用；HA 仍 exact 10.4；Manager successor healthy；monitoring self-test PASS
EVIDENCE=KF-144 through KF-147 closure；monitoring self-test SHA256；Current State
NEXT_TASK=R8V13-06
STOP_BOUNDARY=不得从 terminal 旧事务直接进入正式 R8
STATUS=PASS
```

### R8V13-06 — 事务 A fresh PREPARE：2026.10.4 → 2026.10.0 到 U4

```text
TASK_ID=R8V13-06
GOAL=创建新的普通 HA U0-U13 predecessor-preparation transaction，并只推进到 fresh U4 READY_TO_INSTALL
PRECONDITIONS=R8V13-05 PASS；当前 HA exact 10.4 healthy；candidate monitoring 已激活；exact 10.0 target authority 可用
ACTIONS=post-activation readonly proof；candidate materialization；fresh U1；fresh prepare authority；U2；U3；U4
EXIT_CRITERIA=新的 ACTIVE U4_READY_TO_INSTALL；target/predecessor exact verified+fsynced；无 install authority；10.0 image 未加载；10.4 runtime 保持健康
EVIDENCE=KF-148 through KF-151；N3W_T1_V1_3_FRESH_HA_PREPARE_RESUME_20261123_05.sh；transaction 463c8065eea5ada915074194058ee45880ddab2c94d06715c82f09fb84481969；fresh U4 receipt
NEXT_TASK=R8V13-07
STOP_BOUNDARY=STOP_BEFORE_INSTALL；本任务不授权 INSTALL/cutover
STATUS=PASS
```

### R8V13-07 — 事务 A INSTALL/cutover：U5 → U13A 或自动 U13B

```text
TASK_ID=R8V13-07
GOAL=用既有 U0-U13 状态机把备用 T1 从 10.4 安全准备为 R8 所需的 exact 10.0
PRECONDITIONS=R8V13-06 PASS；fresh install/cutover authorization 单独取得；U4 rebind exact
ACTIONS=INSTALL intent / authority；U5-U12；成功 commit U13A；失败按既有恢复链自动 U13B
EXIT_CRITERIA=成功则 U13A + healthy 10.0；失败则 U13B + healthy exact 10.4，且不得留下停机系统
EVIDENCE=transaction ledger；USB recovery materials；runtime / protected-data / monitoring evidence；PR #824 physical comments；exact recovery artifact
NEXT_TASK=R8V13-08
STOP_BOUNDARY=若 U13B，则先处理事务 A 失败原因并完成修复重新验收；不得把已恢复的 10.4 当作正式 R8 起点
STATUS=PASS
CURRENT_SUBSTATE=U13A_COMMITTED_CLOSED_PASS
TRANSACTION_A_ID=86b2fb28429672f6bd27269a62549d774e50814e1e428d6a79a8de531eb0cea0
TRANSACTION_A_STATUS=COMMITTED
TRANSACTION_A_PHASE=U13A_COMMITTED
TRANSACTION_A_FILE_SHA256=7de77da1a77b68d2cebd2e4fb66cfd437af454daed6af8e7310307b9bffbb94c
TRANSACTION_A_FAILURE_CODE=null
TRANSACTION_A_RECOVERY_REQUIRED=false
TRANSACTION_A_ATTEMPTS=2
TRANSACTION_A_TERMINAL_NO_REPLAY=true
AUTHORIZATION_CLAIMED=true
AUTHORIZATION_CONSUMED=true
AUTHORIZATION_REPLAY_ALLOWED=false
AUTHORIZATION_ID_SHA256=ce90b8725e3849209ad6a2efbacff83f404db467160864e4450eb983bfea17fd
KF_155_SOURCE_REPAIR_HEAD=c47d24294306be1b121aaadaf7c03f3d144e46b4
KF_155_STATUS=GUARDED
LIVE_RECOVERY_PYZ_SHA256=507b23c92fcd853fa06340c713e247da28bcce5c572e466bae8ba3bcff029bd0
CLOSURE_DOC=docs/development/N3W_T1_OTA_V1_3_R8V13_07_U11_PENDING_ACCEPTANCE_REENTRY_DUAL_BUG_ROOT_CAUSE_AND_SOURCE_REPAIR_20261126.md
R8V13_08_BLOCKED=false
```

### R8V13-08 — exact 2026.10.0 健康前驱基线确认

```text
TASK_ID=R8V13-08
GOAL=证明事务 A 成功后得到的 10.0 是合法、健康、可作为正式 R8 起点的前驱基线
PRECONDITIONS=R8V13-07 reached U13A
ACTIONS=只读核对 HA exact ref/portable identity；Manager/Broker peer health；HA data / monitoring / protected state；transaction terminal
EXIT_CRITERIA=healthy exact 10.0 baseline=true；事务 A terminal 且不再复用
EVIDENCE=docs/development/N3W_T1_OTA_V1_3_R8V13_08_EXACT_2026_10_0_READONLY_BASELINE_CLOSURE_20261126.md
NEXT_TASK=R8V13-09
STOP_BOUNDARY=10.0 基线不健康不得开始正式 R8
STATUS=PASS
READONLY_EXECUTOR=tools/execution_packages/n3w/t1_ota_r8v13_08/N3W_T1_R8V13_08_EXACT_2026_10_0_READONLY_BASELINE_CONFIRM_20261126.py
READONLY_EXECUTOR_COMMIT=64560d004757beb578d218a4cacdf977cabfbf18
READONLY_EXECUTOR_SHA256=7d47873d7a71e39e73476ee8e45726b15667e88132638bccbebcf9568c49fa39
HEALTHY_EXACT_2026_10_0_BASELINE=true
HA_RUNNING_REF=local/n3w-homeassistant:2026.10.0-0c73235a
HA_RUNNING_ID=sha256:c261fa53f30508951833492ba2a19af6cfbb6aa8f2806b531d8f5c6599265306
HA_PORTABLE_IDENTITY_VERDICT=VERIFIED
OLD_2026_10_4_IMAGE_PRESENT=false
LIVE_2026_10_0_LAUNCH_SHA256=6df314ff886a9960c1ee9c52928391d4d36cc288242425bccb16ad1c00c8209d
PROTECTED_DATA_BASELINE_COMPARE=PASS
PROTECTED_DATA_FRESH_SAMPLE_SHA256=1425c9d3d507704a2fcfd92dae9614247236acf5d2124a5ce579c3ee81e39500
MANAGER_BROKER_HA_SELF_TEST=PASS
MANAGER_BROKER_HA_SELF_TEST_SHA256=c6e5fd6caac555cc5a416a1fc71ec9b65e42b55b9cac197605956d0d7b863073
BOUND_USB_UUID=b72ac2fc-79a0-4fb8-888e-f35b0114f959
BOUND_USB_AVAILABLE_BYTES=18336690176
ROOT_AVAILABLE_BYTES=4676640768
T1_MUTATION=false
R8V13_09_AUTO_ADVANCE=false
```

### R8V13-09 — 事务 B fresh R8：2026.10.0 → 2026.10.4 正常成功路径

```text
TASK_ID=R8V13-09
GOAL=从产品入口完整证明 V1.3 正常 OTA 成功路径
PRECONDITIONS=R8V13-08 PASS；fresh transaction；exact 10.4 release authority；独立实机授权
ACTIONS=PREPARE；动态容量准入；INSTALL；cutover；业务验收；durable commit
EXIT_CRITERIA=U13A_COMMITTED；HA exact 10.4 healthy；受影响功能正常；受保护数据正确；用户终态为升级成功
EVIDENCE=docs/development/N3W_T1_OTA_V1_3_R8V13_09_TX_B_PREPARE_U4_CLOSURE_20261126.md; docs/development/N3W_T1_OTA_V1_3_R8V13_09_TX_B_U13B_ROLLED_BACK_AND_ROOT_CAUSE_20261126.md; docs/development/N3W_T1_OTA_V1_3_R8V13_09_TX_B_U13A_COMMITTED_CLOSURE_20261126.md
NEXT_TASK=R8V13-10
STOP_BOUNDARY=事务 B Attempt 02 已终态不可重放；进入 R8V13-10 前须完成归档并获得单独授权
STATUS=PASS
CURRENT_SUBSTATE=U13A_COMMITTED_CLOSED_PASS
KF_156_KF_157_SOURCE_REPAIR_HEAD=b5dafbd4c28e3647a52e9af4b9f3142ea57cb6a5
LIVE_RECOVERY_PYZ_SHA256=0357cdd27139aad8fbb768d59e69ae5b6ec45cacc2a0b7603ff0c7a3140c28c3
TRANSACTION_B_ATTEMPT01_ID=c6f8f9a04f04215a894cb47f0c07f87e125c35e841394de006e3bbee56cc10fb
TRANSACTION_B_ATTEMPT01_TERMINAL_FILE_SHA256=ab3ae24fbc830676cd17df09795f7c1ba23eeced25ba1f73fea291290e7cbb5b
TRANSACTION_B_ATTEMPT01_TERMINAL_NO_REPLAY=true
TRANSACTION_B_ATTEMPT02_ID=f16cc8ee83c01671b95a7e8b8a6d15de2b24a804a103ed0a9d2d04f476c6805d
TRANSACTION_B_ATTEMPT02_U4_FILE_SHA256=a33fe5928ee0132251d3c5b85e022c71388abcbf6a1ccd92b1ffd7c0544a1142
TRANSACTION_B_ATTEMPT02_TERMINAL_FILE_SHA256=24008b661dcf55dd02bab09ae898b1de1da02d397c8dff9e67e1590a73250f55
TRANSACTION_B_ATTEMPT02_STATUS=COMMITTED
TRANSACTION_B_ATTEMPT02_PHASE=U13A_COMMITTED
TRANSACTION_B_ATTEMPT02_FAILURE_CODE=null
TRANSACTION_B_ATTEMPT02_RECOVERY_REQUIRED=false
TRANSACTION_B_ATTEMPT02_TERMINAL_NO_REPLAY=true
TRANSACTION_B_ATTEMPT02_AUTHORIZATION_ID_SHA256=b4156107cb73195f34800a57bb3a8f1a93ba836eb92169cd88fd9bbfd4ee085a
PREPARE_TO_U4_ELAPSED_SECONDS=1061
INSTALL_TO_TERMINAL_ELAPSED_SECONDS=1470
ACCEPTANCE_ATTEMPTS=3
USB_CAPACITY_EVENT_OPERATIONS=["target_archive", "predecessor_archive", "protected_data_backup"]
HA_RUNNING_REF=local/n3w-homeassistant:2026.10.4-5881590f
HA_RUNNING_ID=sha256:31bc185bfa185ed3dddce2f5bab867eb7d4ae96302bfd8b7f839fb0a9d5b7365
HA_PORTABLE_IDENTITY_VERDICT=VERIFIED
OTA_INSTALLED_VERSION=2026.10.4
OLD_2026_10_0_IMAGE_PRESENT=false
POST_COMMIT_LAUNCH_SHA256=987189ccd61c0784db089b08e51a9ad3ff317372ad8a952dcda7a03a6d844c70
PROTECTED_DATA_BASELINE_COMPARE=PASS
MANAGER_BROKER_HA_SELF_TEST=PASS
BOOT_GUARD_CHECK_APPLICATION_START=PASS
USB_AVAILABLE_BYTES_AFTER=11764826112
ROOT_AVAILABLE_BYTES_AFTER=4681273344
KF_156_STATUS=GUARDED
KF_157_STATUS=GUARDED
R8V13_10_BLOCKED=false
R8V13_10_AUTO_ADVANCE=false
```

### R8V13-10 — 动态容量不足 fault injection

```text
TASK_ID=R8V13-10
GOAL=证明 V1.3 不依赖固定 reserve，并在每个大文件动作前按真实 payload 与最新 free bytes fail-closed
PRECONDITIONS=R8V13-09 正常成功路径已建立基线；fault injection 方案和授权明确
ACTIONS=分别覆盖 target、predecessor export、protected-data backup；覆盖停服后内部空间不足；验证允许的同事务继续/必须 fresh PREPARE 的边界
EXIT_CRITERIA=不足空间不会越过对应写入/加载边界；已停服务自动恢复健康前代；无伪成功
EVIDENCE=docs/development/N3W_T1_OTA_V1_3_R8V13_10_DYNAMIC_CAPACITY_FAULT_INJECTION_CLOSURE_20261126.md
NEXT_TASK=R8V13-11
STOP_BOUNDARY=不得通过删除用户 USB 历史数据或复活 terminal transaction 制造空间
STATUS=PASS
CURRENT_SUBSTATE=CLOSED_PASS
KF_158_SOURCE_REPAIR_HEAD=ac2b183bc7fea636e5f65a2cd53d6d5971805e43
LIVE_RECOVERY_PYZ_SHA256=26afb32ebc02d929818f2263d7b624f294c892692913f2de8cf732980911d3dd
TX_C1_ID=454288a11c9c86a0db0528435d6f42343d25e3db0ae996b814c3f6eee0d18065
TX_C1_TERMINAL_FILE_SHA256=bc72906bfed83e808b78c2e1f5a83a522435ca3981f0b34b97e52f37d1b6ceba
TX_C2_ID=639141c68ae19180352ab26d7c9bb27d3a544ba264b9e19e5e16d5dd253b458e
TX_C3_ID=70f017c9f0a1ed4a3ae159f719660be7d76251dc2a0238dc32ee35b7de13b2c5
TX_C3_TERMINAL_FILE_SHA256=97d484b88d5c5c44f10b6f0e894daf444aef1d5b148d12bbcffc39342305ab45
TX_C4_ID=e32c73efe2d8cba2f4339b552eedbfa1a3d0592a0eb21a8e1a4565b139598a86
TX_C4_TERMINAL_FILE_SHA256=49bad2b25fea9368feb47ced862156916adb326d401de37ddbe5cc644f4c855d
TX_C4_FAILURE_CODE=ha_usb_install_materials_unavailable
TX_C4_PRE_CUTOVER_RESTORED=true
HA_RUNNING_REF=local/n3w-homeassistant:2026.10.0-0c73235a
HA_RUNNING_ID=sha256:c261fa53f30508951833492ba2a19af6cfbb6aa8f2806b531d8f5c6599265306
FINAL_LAUNCH_SHA256=6df314ff886a9960c1ee9c52928391d4d36cc288242425bccb16ad1c00c8209d
FINAL_SELF_TEST_SHA256=a33018658ec00b45b22beb93a802acad1d70f21700ba7552c150548cc440343d
BOOT_GUARD_CHECK=PASS
BALLOONS_ABSENT=true
HISTORICAL_USB_DIRS_COUNT=8
HISTORICAL_USB_DELETED=false
USB_AVAILABLE_BYTES_AFTER=297136128
ROOT_AVAILABLE_BYTES_AFTER=4681990144
KF_158_STATUS=GUARDED
R8V13_11_BLOCKED=false
R8V13_11_AUTO_ADVANCE=false
```

### R8V13-11 — 恢复 / 真实故障 fault injection

```text
TASK_ID=R8V13-11
GOAL=证明真实安装、启动、业务验收与恢复故障由产品状态机处理，而非 checker 假失败主导
PRECONDITIONS=正常路径和动态容量基线已成立；每个 fault 有预定义预期结果
ACTIONS=覆盖 archive/identity drift、target load/start failure、业务验收失败、protected-data rollback、recovery-health failure
EXIT_CRITERIA=每类故障都得到预期 fail-closed 或自动恢复；恢复责任不因 status/checker 辅助异常中断
EVIDENCE=docs/development/N3W_T1_OTA_V1_3_R8V13_11_FAULT_INJECTION_AND_RECOVERY_CLOSURE_20261126.md
NEXT_TASK=R8V13-12
STOP_BOUNDARY=未知故障不得直接标记产品失败，先区分 product failure 与 executor/checker regression
STATUS=PASS
CURRENT_SUBSTATE=CLOSED_PASS
LIVE_RECOVERY_PYZ_SHA256=26afb32ebc02d929818f2263d7b624f294c892692913f2de8cf732980911d3dd
TX_D1_ID=43dac75536acb22e482129766b777119f25e7a1a33523dde64360864f6692f72
TX_D1_TERMINAL_FILE_SHA256=ba333090033152052fc6d723ccf3bd99b1e7f9bf6436310087f9cdf49b17ac1c
TX_D1_SUBCASE_1A_PRESTOP_ARCHIVE_DRIFT=PASS
TX_D1_SUBCASE_1B_POST_RELEASE_LOAD_FAIL_TO_U13B=PASS
TX_D2_ID=ce8133db68c57058166e84983dca53b21cd7842f5b5f8fc380bacfd5349106e2
TX_D2_TERMINAL_FILE_SHA256=f78fdb0c59b019657ce7c54fd4f6cdfb03a76ec63e3e789f9ae0a7b7e3c96ec2
TX_D2_U11_ACCEPTANCE_FAILURE=PASS
TX_D2_PROTECTED_DATA_CANARY_REVERTED=true
TX_D2_IPC_OUTAGE_ISOLATED=true
TX_D2_U11_BOOT_GUARD_BLOCKED=true
TX_D2_RECOVERY_HEALTH_PENDING_RETRIES=2
```

### R8V13-12 — 完整 U13B rollback 验收

```text
TASK_ID=R8V13-12
GOAL=从已进入破坏性边界的代表性失败证明完整旧版恢复
PRECONDITIONS=R8V13-11 已选定可触发真实 rollback 的代表性故障
ACTIONS=执行失败路径；恢复 exact predecessor image；必要时恢复 protected HA data；重建业务健康；durable U13B
EXIT_CRITERIA=U13B_ROLLED_BACK；旧版 exact + healthy；数据恢复正确；用户终态为升级失败，系统已自动恢复原版本
EVIDENCE=docs/development/N3W_T1_OTA_V1_3_R8V13_12_FULL_U13B_ROLLBACK_CLOSURE_20261126.md
NEXT_TASK=R8V13-13
STOP_BOUNDARY=业务尚未恢复时不得把 rollback 标记完成
STATUS=PASS
CURRENT_SUBSTATE=CLOSED_PASS
LIVE_RECOVERY_PYZ_SHA256=26afb32ebc02d929818f2263d7b624f294c892692913f2de8cf732980911d3dd
TX_D2_ID=ce8133db68c57058166e84983dca53b21cd7842f5b5f8fc380bacfd5349106e2
TX_D2_TERMINAL_FILE_SHA256=f78fdb0c59b019657ce7c54fd4f6cdfb03a76ec63e3e789f9ae0a7b7e3c96ec2
TX_D2_STATUS=ROLLED_BACK
TX_D2_PHASE=U13B_ROLLED_BACK
TX_D2_FAILURE_CODE=ha_usb_target_acceptance_evidence_unavailable
TX_D2_RECOVERY_REQUIRED=false
TX_D2_TARGET_RELEASE_STEP=RELEASED
TX_D2_DATA_RESTORE_STEP=PUBLISHED
TX_D2_INODE_EXCHANGE=orig:73|staged:92|live:92
TX_D2_PREDECESSOR_LOAD_SHA256=77f9019474c5256bfb249bb381743cbf0f18c4341236f0b61205a67139d64686
TX_D2_TERMINAL_NO_REPLAY=true
HA_RUNNING_REF=local/n3w-homeassistant:2026.10.0-0c73235a
HA_RUNNING_ID=sha256:c261fa53f30508951833492ba2a19af6cfbb6aa8f2806b531d8f5c6599265306
TARGET_2026_10_4_STATUS=NOT_FOUND
NORMALIZED_LAUNCH_SHA256=6df314ff886a9960c1ee9c52928391d4d36cc288242425bccb16ad1c00c8209d
NEW_LIVE_LAUNCH_SHA256=fd2122b06198ddefb4641b07fac7e06289a46bed9fc24f2aaf0419395ba6958c
CANARY_ABSENT=true
PROTECTED_DATA_COMPARE=PASS
FINAL_SELF_TEST_SHA256=8dab783df5871289819680021daade4a72994df4771187f395dd3762479d84e4
IPC_FINAL_PHASE=ROLLED_BACK
IPC_FINAL_ERROR_CODE=ha_usb_target_acceptance_evidence_unavailable
BOOT_GUARD_CHECK=PASS
USB_AVAILABLE_BYTES_AFTER=13376274432
ROOT_AVAILABLE_BYTES_AFTER=4677107712
R8V13_13_BLOCKED=false
R8V13_13_AUTO_ADVANCE=false
```

### R8V13-13 — 关键中断 / 断电续办验收

```text
TASK_ID=R8V13-13
GOAL=证明在关键持久化边界前后中断后可自动识别真实状态、续办或恢复且不重复破坏性动作
PRECONDITIONS=正常成功与完整 rollback 路径均已成立
ACTIONS=覆盖首次停服、旧镜像释放、恢复数据写入、服务启动、最终提交等关键边界前后中断
EXIT_CRITERIA=重启后不重放已消费授权、不重复删除/恢复；提交前可恢复，提交后尊重已持久终态
EVIDENCE=docs/development/N3W_T1_OTA_V1_3_R8V13_13_INTERRUPTION_AND_REBOOT_CLOSURE_20261127.md
NEXT_TASK=R8V13-14
STOP_BOUNDARY=任何无法唯一归类的 durable state 先只读取证，不盲目重试
STATUS=PASS
CURRENT_SUBSTATE=CLOSED_PASS
KF_159_SOURCE_REPAIR_HEAD=8bf8a94c071a0db2f6f9f2c12d2f5100b3dadd85
KF_159_STATUS=GUARDED
LIVE_RECOVERY_PYZ_SHA256=a9339b217b72d537d5895cc90c06fe0a8fe6f40476abf790ae5e174cbe1c8e15
LIVE_RECOVERY_PYZ_SIZE=509280
TEN_NON_PYZ_INSTALLED_EXACT=true
TX_E1_ID=dd1e8b3683da96ed6b8394f96160a09e9738c48152e81a43bcc8fe2c03242ac7
TX_E1_TERMINAL_FILE_SHA256=a08806386e09687c7d81fb3130d84b0221aae63f3e347a52878ae772beffe046
TX_E2_ID=4f7f9b7e91a35fd93a68add0dc09463b5854bae1333e866d003a74ea61f4dafa
TX_E2_TERMINAL_FILE_SHA256=b7737f51bcd5ac6adb044a39384a14e3413f0f2a2e8b4eb0edb854072a10049e
TX_E3_ID=0edccc61cec913b78c9e45d2009ef34eee4db9597b2f9451a8e500b062ecfffd
TX_E3_TERMINAL_FILE_SHA256=c7554758f11088e39c0d019faaf36eb5c263e0226d324d6b35836daacfb31fa1
TX_E3_REBOOT_1_BOOT_ID_CHANGE=11e64568-9969-454a-b755-eaedec3848f9->50ee67eb-157e-4ace-9cca-76718cecf459
TX_E3_FILE_SHA256_UNCHANGED=true
TX_E4_ID=6d0f36d1dfa8584477f2046bad5cb3ccf5458fea75b27da34a49c71e3758f102
TX_E4_TERMINAL_FILE_SHA256=f99faf6ddf1858649ed52cb5b9a940a691001487fe4b56681cd5b02daa2ba2ba
TX_E4_REBOOT_2_BOOT_ID_CHANGE=50ee67eb-157e-4ace-9cca-76718cecf459->12f3f772-55b3-4f25-accc-3f6e7498914a
TX_E4_POST_REBOOT_HOST_USB_MOUNTED=false
TX_E4_INODE_CHAIN=pre:92|pub:32|final:32
TX_E4_PRECOMMIT_CANARY_ABSENT=true
TX_E4_PREDECESSOR_LOAD_SHA256=6502b8cdbf706d746e32311fdaa39ffc5ca703d76f766806bbb21d3c71278d1f
HA_RUNNING_REF=local/n3w-homeassistant:2026.10.4-5881590f
HA_RUNNING_ID=sha256:31bc185bfa185ed3dddce2f5bab867eb7d4ae96302bfd8b7f839fb0a9d5b7365
TARGET_2026_10_0_STATUS=NOT_FOUND
NORMALIZED_LAUNCH_SHA256=f2e9a8c07afe2887ebfd31ef176a74040251ed592ea866ef083708b63e4e20a1
NEW_LIVE_LAUNCH_SHA256=fde7b0a0fa8e67eb263c371752276f507328b00b817fbe151217cf693346afb0
FINAL_PROTECTED_DATA_COMPARE=PASS
FINAL_SELF_TEST_SHA256=7f9037be027e1665f81487deb0fad64d1466183c22369b8033ae507b93881984
BOOT_GUARD_CHECK=PASS
USB_AVAILABLE_BYTES_AFTER=5194285056
ROOT_AVAILABLE_BYTES_AFTER=4671590400
```

### R8V13-14 — R8 V1.3 最终验收结论

```text
TASK_ID=R8V13-14
GOAL=汇总同一 V1.3 candidate 的正常成功、容量失败、真实恢复、U13B 和中断续办证据
PRECONDITIONS=R8V13-09 through R8V13-13 均满足各自 exit criteria
ACTIONS=独立复核证据；核对源码/包/live transaction binding；归档遗留项；形成发布前 R8 结论
EXIT_CRITERIA=能够明确给出 PASS 或 BLOCKED；所有关键证据可追溯；无未归档关键结果
EVIDENCE=docs/development/N3W_T1_OTA_V1_3_R8V13_14_FINAL_ACCEPTANCE_CLOSURE_20261127.md
NEXT_TASK=STAGE_CLOSED_OR_R9_PRODUCT_ACCEPTANCE
STOP_BOUNDARY=Broker OTA、merge、release、生产发布不由本计划自动授权
STATUS=PASS
CURRENT_SUBSTATE=CLOSED_PASS
FINAL_ACCEPTANCE_VERDICT=PASS
FINAL_CONVERGED_PRODUCT_SOURCE_HEAD=8bf8a94c071a0db2f6f9f2c12d2f5100b3dadd85
FINAL_LIVE_RECOVERY_PYZ_SHA256=a9339b217b72d537d5895cc90c06fe0a8fe6f40476abf790ae5e174cbe1c8e15
STAGE_EXIT_CRITERIA_MET=8/8
UNARCHIVED_CRITICAL_RESULT_COUNT=0
BROKER_OTA_AUTO_AUTHORIZED=false
MERGE_AUTO_AUTHORIZED=false
RELEASE_AUTO_AUTHORIZED=false
PRODUCTION_ROLLOUT_AUTO_AUTHORIZED=false
```

## E. 阶段完成条件

```text
STAGE_EXIT_CRITERIA=
- 事务 A 已建立并验证 exact healthy 2026.10.0 前驱基线
- 事务 B fresh R8 2026.10.0->2026.10.4 正常成功路径 U13A 验收通过
- target / predecessor / protected-data backup 动态容量不足均有 fail-closed 实机证据
- 代表性真实故障进入并完成 U13B 自动恢复，旧版和受保护数据健康
- 关键持久化边界中断/断电后续办与恢复验收通过
- 产品最终用户终态只有“升级成功”或“升级失败，系统已自动恢复原版本”
- 源码、CI、artifact、实机事务与归档证据相互对应
- UNARCHIVED_CRITICAL_RESULT_COUNT=0
```

只有满足上述条件后，才能把本活动计划标记为 `CLOSED` 并进入后续产品级验收。Broker OTA 仍是后续独立工作。

## F. 任务链变更记录

| Revision | Commit | Change | Reason | Current State synchronized |
|---|---|---|---|---|
| 1.0 | b7f9b90b4f2aed5d76f07a699c4416cd70c05603 | 建立 R8/V1.3 master task chain；把原单一 “fresh R8 transaction” 明确拆为事务 A 基线准备与事务 B 正式 R8 | 当前 live HA 已是 10.4，而正式 R8 起点必须是健康 exact 10.0；两个目的不能共用同一 transaction 语义 | yes |

## G. Current State / Handoff 绑定

当前坐标冻结为：

```text
MASTER_TASK_DOCUMENT=docs/development/templates/STAGE_EXECUTION_PLAN_TEMPLATE.md
ACTIVE_STAGE_ID=N3W_T1_CORE_STACK_OTA_V1_3_R8_PHYSICAL_ACCEPTANCE
STAGE_STATUS=CLOSED
CURRENT_TASK_ID=STAGE_CLOSED
NEXT_TASK_ID=STAGE_CLOSED_OR_R9_PRODUCT_ACCEPTANCE
TASK_CHAIN_STATUS=CLOSED_PASS
TASK_CHAIN_MUTATION_ALLOWED=false
```

`R8V13-13`（关键中断 / 断电续办验收）与 `R8V13-14`（R8 V1.3 最终验收结论）已全部正式 **CLOSED_PASS**，阶段计划 **`N3W_T1_CORE_STACK_OTA_V1_3_R8_PHYSICAL_ACCEPTANCE` 正式 `CLOSED`（`8/8 STAGE_EXIT_CRITERIA` 满足）**。在 `R8V13-13` 中，通过 `Tx E1`（`U7` `SIGKILL`）、`Tx E2`（`U10` 释放旧镜像后 `SIGKILL`）、`Tx E3`（`U13A_COMMITTED` 后真实 `systemctl reboot` #1 文件零漂移）和 `Tx E4`（`U11` 真实 `systemctl reboot` #2，宿主机不挂 U 盘暴露并修复 P0 产品缺陷 **`KF-159`**，单文件替换 `ha-recovery.pyz` 至 `a9339b21...` 后在 `ro,noload` 下自主回滚并在 `PUBLISHED` 后二次 `SIGKILL` 落定 `U13B_ROLLED_BACK`，`inode 92 -> 32 -> 32` 无重复交换、canary 清除、`PROTECTED_DATA_COMPARE=PASS`），全部 5 类持久化中断边界均实机闭环，且 `KF-155` 至 `KF-159` 全部为 **`GUARDED`**。当前备用 T1 健康运行 exact `2026.10.4-5881590f`（`SELF_TEST=7f9037be...`，`BOOT_GUARD_RC=0`，U 盘剩余 `4.84 GiB`，`/` 剩余 `4.35 GiB`）。后续最终 CI/artifact 打包、R9 产品级验收、Broker OTA、PR merge、release 与生产发布均需另行显式授权。

