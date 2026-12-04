> **SUPERSEDED — HISTORICAL HANDOFF ONLY (2026-12-01).**
>
> This V1.4 independent architecture-review handoff is superseded by the approved V1.4.1 architecture and the S1-01 baseline/archive closure on [PR #12](https://github.com/chrenguo-stack/HomeAssistant_Anti/pull/12), current archive commit [3927da3e](https://github.com/chrenguo-stack/HomeAssistant_Anti/commit/3927da3e8469d8eef588b4867faa3104a8859a45).
>
> **Do not follow the startup prompt in §4 or treat the S1-01 / ACTIVE_EXECUTION_SOURCE_HEAD=UNBOUND coordinates below as current.** The active authority is the [V1.4.1 S1 plan](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/3927da3e8469d8eef588b4867faa3104a8859a45/docs/development/N3W_T1_SINGLE_COMPONENT_OTA_V1_4_S1_STAGE_EXECUTION_PLAN_20261130.md), [Current State](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/3927da3e8469d8eef588b4867faa3104a8859a45/docs/development/N3W_CURRENT_STATE.md), and [S1-01 mini handoff](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/3927da3e8469d8eef588b4867faa3104a8859a45/docs/development/N3W_T1_OTA_V1_4_1_S1_01_MINI_HANDOFF_20261130.md). PR #12 is the sole active implementation branch; S1-02 is ready but not started.
>
> PR #14 remains OPEN / DRAFT only for historical traceability. It is not an active implementation or task-entry point and grants no merge, deployment, or release authority.
>
> ---
>
# N3-W · T1_Core_Stack OTA V1.4 架构复核交接

2026-11-30 ｜ mini-handoff-template V1.2 ｜ 独立审阅工作线

## 1. 当前任务与停点

- 用户要求先审阅仓库中的 V1.4，架构没有问题后，再独立审核指定历史对话及其产物。
- 已完成固定提交下 V1.4 全文（426 行）审阅，并对照 V1.3 的恢复补验及在途修复条款。单次单组件、全局互斥、按本笔前代独立回滚的主线自洽。
- 当前可继续只读核对。两处产品行为边界仍待判定，详见 3A。它们是文档审阅发现，尚无源码或实机故障复现。
- 历史对话及其 PR、CI、证据台账的独立审计尚未开始。历史对话末尾的 PASS 及五项修改建议均待核验。

## 2. GitHub 续接入口

仓库为 [chrenguo-stack/HomeAssistant_Anti](https://github.com/chrenguo-stack/HomeAssistant_Anti)。2026-11-30 已重新核对 main 与 PR #8、#10、#12、#13。四个 PR 均为 OPEN / DRAFT、未合并，base 均为表中 main。下表中的提交与远端 head 一致。

本轮独立复核交接归档分支为 `docs/n3w-v14-architecture-review-handoff-20261130`，仓库路径为 `docs/development/N3W_T1_V14_ARCHITECTURE_REVIEW_MINI_HANDOFF_20261130.md`。

| 对象 | 固定入口或历史坐标 |
|---|---|
| 架构审阅基准 | [V1.4 全文](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/338acf7c2b935a5643696363011c4b09585acc4b/docs/development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.4_20261130.md)，commit `338acf7c2b935a5643696363011c4b09585acc4b`；历史归档入口 PR #8 |
| 模板 | mini-handoff-template V1.2，已读取 blob `3d57e9a2283acda660357d89c82de623cee4d972` |
| S1 Master Task Document | [S1 阶段执行计划](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/661f8051e6caf4aa7c8604a1a8e67b7e89c87308/docs/development/N3W_T1_SINGLE_COMPONENT_OTA_V1_4_S1_STAGE_EXECUTION_PLAN_20261130.md)，历史 PR #10 head `661f8051e6caf4aa7c8604a1a8e67b7e89c87308`，plan blob `de861153e5040e64c922e942b9d9e5e088dd29f9` |
| Current Stage / Task | 本会话为独立架构审阅。已核对 PR #10 计划和 PR #12 候选树的 Current State / State Index。产品阶段 S1，CURRENT_TASK 与 NEXT_TASK 均为 S1-01，CLOSURE_PENDING；ACTIVE_EXECUTION_SOURCE_HEAD=UNBOUND。本轮仅核实任务坐标 |
| main、产品候选 | 历史 main `36f9f344e7b2783cd65bad3add4b08abcd7dff78`；[PR #12](https://github.com/chrenguo-stack/HomeAssistant_Anti/pull/12) 历史候选 `a93987d29254470770949f13c435382611190f48` |
| 状态入口 | 在上述候选树读取 `docs/development/N3W_CURRENT_STATE.md`、`docs/development/N3W_CURRENT_STATE_INDEX.md` 与 `docs/development/KNOWN_FAILURES_AND_REGRESSION_GUARDS.md`，分别核对其适用谱系 |
| 历史源码与闭环 | V1.4 §11.1 有 HA R8 / pre-R9、BOTA-09.2 closure 及 MOTA 原计划的固定链接。§9.1 记录 Broker 产品源码 `dc64425087557fa3d6c3d9e099aa6ba9b8fa980b`、归档 `bf98149da1c4d7cf997c87525fb76e7859825b15`、历史 MOTA `f553c174a43f032bed00396e113a0598dc572cc8` |
| 待审历史交接 | [PR #13](https://github.com/chrenguo-stack/HomeAssistant_Anti/pull/13)，历史分支 `docs/n3w-t1-v1-4-s1-mini-handoff-20261130`，历史 head `d4be24831f0cf26ffa682bf179f2d0fc6798d9e6`；本次为定位读取其交接 blob `167a5ae1d5163e27785a6d21af8c69dd31f97f91` |
| 待审证据 | PR #13 树中 `docs/test-evidence/index.jsonl` 的 EV-20261130-001/002；[PR #13 Safety run 46386516334](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46386516334)。本轮未核验运行结果 |

历史产品任务链为 S1-01 谱系绑定 → 02 签名准入 → 03 互斥与终态 → 04 Manager 恢复 → 05 HA/Broker → 06 统一入口 → 07 实验室回归 → 08 阶段归档 → S2 Updater 自更新 → S3 R9 → S4 R10。它用于定位被审材料，当前下一动作见第 3 节。

## 3. 下一步

- **下一动作**　针对 3A 的两条时序，逐项查找固定版本的继承合同和 S1 计划条款，记录“已有确定规则及出处”或“仍需决定的产品行为”。优先读取与恢复、准入有关的条款。
- **允许范围**　只读审阅。两项均有足够依据关闭，或用户明确接受澄清后，再审历史对话及产物。届时分别核验任务坐标、变更范围与授权、CI 归因和证据归属；若需判断完整对话中的行为，须取得相应原始消息或操作记录。现有用户引文只覆盖开头与结尾。
- **暂停边界**　若条款仍不能决定设备行为，向用户报告待定问题。历史建议不自动授权修改 PR、推进 S1、合并、部署或操作 T1、板卡、USB。对历史 PR #12 同一 SHA 不主动重启 CI 轮询。
- **需要用户操作**　开始只读核对无需用户操作；现有合同不足时由用户决定产品策略。

## 3A. 条件补充信息

1. **前代恢复后的取证续办**（V1.4 §4 第 11 项、§5、§5.1–5.2、§7）。前代已经运行，健康证据暂缺，持久补验预算耗尽；随后证据源恢复。核对由谁识别条件变化、何时可再次取证、何时持久记录 FAILURE 并解除写保护。验收须保留运行服务，避免重放快照，并维持 status 只读。
2. **PREPARE 与 INSTALL 之间的撤回**（§2.3、§2.5、§3、§4）。缓存包及签名有效，发布项随后撤回，INSTALL 时可能离线。核对最终授权确认时点、索引新鲜度及无法确认时的行为。分别检查停服前已知撤回，以及获准切换后断网两种时序。
3. **待审主张**。原对话提出修正 supplement 标记、澄清 CI 检查上限、补充 PR #13 自身定位、收窄 EV-001 的 proven、说明 Draft 证据门跳过。审核时应区分旧文档的固定身份和编辑后的新身份，并分别核对历史失败运行、后续运行和 Draft 门的实际输出。

```text
TARGET=固定提交 338acf7c2b935a5643696363011c4b09585acc4b 的 V1.4 合同
EXACT_SOURCE_HEAD=338acf7c2b935a5643696363011c4b09585acc4b（架构文档）
MUTATION_OR_RECOVERY_ACTION=N/A
AUTHORIZATION_SOURCE=用户本轮指定先审架构、通过后再审历史对话及产物
AUTHORIZATION_SCOPE=只读审阅
AUTHORIZATION_STATE=N/A
AUTHORIZATION_REPLAY_ALLOWED=N/A
LAST_SUCCESSFUL_STEP=完成 V1.4 全文审阅并定位两处待澄清边界
ACTUAL_CHANGES_ALREADY_MADE=本地交接与独立远端文档分支同步；本次远端变更范围仅为本交接
FRESH_REBIND_REQUIRED=true
STOP_CONDITION=架构合同仍待决定时暂缓后续审计；证据漂移时暂停对应结论
```

## 4. 新会话启动语

```text
继续“温室环境监测系统（ESP32-C6）”N3-W 独立复核。请先读本交接 3A 和 chrenguo-stack/HomeAssistant_Anti 固定提交 338acf7c2b935a5643696363011c4b09585acc4b 下的 T1_Core_Stack OTA V1.4。

当前任务是判定两处架构边界：前代服务恢复且补验耗尽后的续办，以及 PREPARE 后发布项撤回时的 INSTALL 准入。按第 2 节固定坐标读取 V1.3 继承条款、S1 Master Plan、Current State、State Index 及相关 KF/closure。区分正式合同、下位实现选择和历史交接陈述。逐项给出原文位置、时序与结论。

只有架构问题已澄清后才进入历史对话及产物审计。届时 fresh rebind main、架构分支、PR #8/#10/#12/#13、Broker 归档与精确产品源码、历史 MOTA，记录实际差异。历史 S1-01 是被审项目坐标；本次继续只读复核，不执行产品任务链。遇证据或授权漂移，暂停受影响的判断。
```

## 5. mini handoff 完整性检查

以下计数按本次审阅计算。两项待澄清结果随本交接归档。对齐结论覆盖上述 GitHub 引用与产品任务坐标；架构问题及历史证据审计仍待完成。实机标志仅描述本次任务范围。

```text
MINI_HANDOFF_TEMPLATE_VERSION=1.2
MINI_HANDOFF_COMPLETE=PASS
TEAM_SHARED_WORKSPACE=GITHUB
GITHUB_STATE_ALIGNED=true
IMPORTANT_CHAT_ONLY_ARTIFACT_COUNT=0
UNARCHIVED_CRITICAL_RESULT_COUNT=0
LIVE_OR_PHYSICAL_MUTATION_PENDING=false
PRODUCTION_RECOVERY_IN_PROGRESS=false
UNCONSUMED_ONE_SHOT_AUTHORIZATION=false
ROLLBACK_STATE_AMBIGUOUS=false
CURRENT_STATE_AMBIGUOUS=false
SUPPLEMENT_REQUIRED=true
SUPPLEMENT_COMPLETE=true
FORMAL_HANDOFF_RECOMMENDED=false
FRESH_REBIND_REQUIRED=true
MASTER_TASK_DOCUMENT_BOUND=true
TASK_ALIGNMENT=PASS
NEXT_ACTION_EXPLICIT=true
NEXT_TASK_CHAIN_EXPLICIT=true
STOP_BOUNDARY_EXPLICIT=true
```
