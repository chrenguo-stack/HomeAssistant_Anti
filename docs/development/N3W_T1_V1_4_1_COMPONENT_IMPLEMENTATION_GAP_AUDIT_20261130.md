# N3-W T1 Core Stack OTA V1.4.1 — Manager / HA / Broker 现状审计与差异清单

**日期：** 2026-11-30  
**审计性质：** 只读源码、文档、分支和历史验收证据复核  
**产品架构依据：** [V1.4.1 固定文档](N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.4.1_20261130.md)，commit `efd9865e34d16a748b079d99735e72054912a9e0`，blob `88d1443ca95384d5277a8491c5c7d81af6e94e34`  
**被审整合候选：** PR #12 head `a93987d29254470770949f13c435382611190f48`  
**结论：** 已有大量可复用实现，但尚不能判定三个组件已经符合 V1.4.1。存在若干必须先关闭的执行入口、自动恢复、终态、签名准入和验收差异。

## 1. 固定坐标与当前状态

| 对象 | 固定坐标 / 状态 |
| --- | --- |
| main | `36f9f344e7b2783cd65bad3add4b08abcd7dff78` |
| main Current State | blob `e927e9c2c14838b8caac6d026f05e0b168d20623`；仍声明 V1.2，任务为 UNBOUND |
| main State Index | blob `23f847ac7876110dfe09b3be9e72a81105aed955`；仍声明 V1.2 |
| V1.4 | PR #8，head `338acf7c2b935a5643696363011c4b09585acc4b`，OPEN/DRAFT/未合并 |
| V1.4 S1 Master Plan | PR #10，head `661f8051e6caf4aa7c8604a1a8e67b7e89c87308`，OPEN/DRAFT/未合并；S1-01 active，执行源码 UNBOUND |
| 三组件整合候选 | PR #12，head `a93987d29254470770949f13c435382611190f48`，OPEN/DRAFT/未合并 |
| 交接 | PR #13，head `d4be24831f0cf26ffa682bf179f2d0fc6798d9e6`，OPEN/DRAFT/未合并 |
| V1.4.1 | 本次独立文档分支 `docs/n3w-t1-ota-v1-4-1-20261130`，commit `efd9865e34d16a748b079d99735e72054912a9e0`；尚未进入 main |

PR #8、#10、#12、#13 均未合并。PR #13 记录 PR #12 精确 head 的最后一次 CI 观察为 23 success、4 pending、4 skipped、0 failure；相关 pending 包括 Manager A-to-B 和 HA 2026.10.4 target binding。该精确 head 已达到三次检查上限，本审计没有继续轮询。

## 2. 三组件原始证据

| 组件 | 归档 / 源码 | 已有验收证据 | 证据边界 |
| --- | --- | --- | --- |
| HA | R8 archive `676985216d6b653ff790d9f1109d0bc48ef15bf2`；源码 `8bf8a94c071a0db2f6f9f2c12d2f5100b3dadd85` | R8/A2：HA updater 408 passed、1 skipped；Manager OTA tests 35 passed；相关安全及 systemd 检查通过 | V1.3 R8/A2 历史证据，不自动等同 V1.4.1 验收 |
| Broker | BOTA-09.2 archive `bf98149da1c4d7cf997c87525fb76e7859825b15`；源码 `dc64425087557fa3d6c3d9e099aa6ba9b8fa980b` | S7 `CLOSED_PASS_SCOPED_LAB`；471 pytest passed、2 skipped、1 deselected、9 unittest passed | 指定备用 T1 Broker-only 场景；remote CI 仍为 DEFERRED_NOT_PASS，不是全产品发布验收 |
| Manager | PR #12 候选中的 Generic V2；目标清单 `manager-1cae18039eee-kf144.json` | 指定目标为 IMAGE_ONLY；兼容材料声明无数据库/配置迁移；Manager A-to-B CI 在 PR #13 最后记录时仍 pending | 尚无可据此认定 V1.4.1 Manager 自动恢复和完整产品验收已闭环的证据 |

PR #12 候选产品代码树与 Broker 产品源码 commit `dc644250` 的文件比较显示，非文档差异集中在工作流/治理文件，产品源码保持相同。HA R8 源码到 Broker 产品源码的比较包含 Broker 新增及 HA/host/systemd/test 调整。候选并未因此自动成为 V1.4.1 源码：它仍是 V1.4/S1 候选，尚无 V1.4.1 产品代码修订。

## 3. 已经符合或可以保留的部分

1. **单组件目标模型已有基础。** `ComponentTarget` 一笔只描述一个 `component`；Generic V2 会比较三组件基线，只替换所选组件绑定，并校验 peer runtime。
2. **共享锁和多账本互斥已有基础。** V2、HA USB、Broker 状态存储共用 `/var/lib/n3w-t1-core-updater` 状态根目录锁；V2、HA、Broker 各自的 prepare_new 会交叉检查其他活动账本。
3. **HA 专用恢复链较完整。** 保留 U0–U13/U13B、绑定 USB、镜像与受保护数据备份、数据恢复和启动接管。
4. **Broker 专用恢复链较完整。** 保留 Broker 独立账本、DynSec/数据备份、恢复发布状态、开机恢复分派和 BOTA-09.2 已通过的范围。
5. **HA 已有三值验收。** 新版验收区分 PASS、PROVEN_FAIL、EVIDENCE_UNAVAILABLE；前代恢复后的健康复核与新版三次验收预算分离。
6. **MOTA 没有需要迁移或删除的产品源码。** MOTA 分支与 `f553c174a43f032bed00396e113a0598dc572cc8` 相同；相对 Broker archive 的差异只有四份 MOTA 设计/计划文档，非文档源码差异为零。保留为历史即可。

## 4. V1.4.1 必须处理的代码差异

### P0 — 执行安全与事务正确性

| ID | 组件 | 当前实现 | 与 V1.4.1 的差异 / 处理要求 |
| --- | --- | --- | --- |
| D1 | Manager / 全局 | CLI 仍保留旧 schema 的 legacy `CoreUpdater` plan/apply 路径。legacy `StateStore.prepare_new()` 只检查自己的 `manager-upgrade.json`，不检查 V2、HA、Broker 活动账本。 | 这是共享锁之外的旧写入口旁路。保留历史读取能力，但关闭旧版新事务写入口，或让它受同一全局准入及账本规则约束。 |
| D2 | HA / Broker | Generic V2 的 `ComponentTarget` 接受 manager、homeassistant、broker；通用 CLI 的 V2 plan/apply 对三者均可调用。Host 也允许 HA/Broker 通过通用绑定路径升级。 | V1.4.1 指定 Manager 使用 Generic V2，HA 使用 USB 专用执行器，Broker 使用 Broker 专用执行器。必须禁止通用 V2 对 HA/Broker 写入，避免绕过 HA USB/数据恢复和 Broker 数据备份。 |
| D3 | Manager | `MultiComponentCoreUpdater` 有 apply、rollback、runtime_state、status，但没有与 HA/Broker 等价的自动 recover/advance_or_recover；系统启动恢复分派只调用 HA 和 Broker。 | Manager 事务中断或重启后没有自动接管闭环。增加宿主开机/定时恢复分派，确认前代健康并持久结束事务；不能依赖人工 CLI rollback。 |
| D4 | Manager / legacy Manager | Generic V2 rollback 和 legacy CoreUpdater rollback 都接受 COMMITTED。Generic V2 测试还显式在 apply 已提交后执行 rollback 并期望成功。 | V1.4.1 规定成功提交终结本笔恢复权限，后续事务失败不得撤销先前成功事务。COMMITTED 必须拒绝回滚；同步修改测试。 |
| D5 | Broker | `allow-broker-start.token` 是写入 `/run` 的普通文本文件；ExecCondition 只比对 transaction id。SIGKILL 不执行 finally，可能留下同 boot 有效的旧 token。现有测试覆盖真实 reboot 后 /run 清空，但未覆盖同 boot SIGKILL。 | 改为与 HA 活进程许可相同的文件锁/活进程证明；只有持有许可的当前执行者才能启动 Broker。新增同 boot SIGKILL、残留 token 和错误事务身份回归。 |

### P1 — 准入、验收和统一入口

| ID | 组件 | 当前实现 | 与 V1.4.1 的差异 / 处理要求 |
| --- | --- | --- | --- |
| D6 | Manager | Generic V2 在一次 apply 中执行 runtime 检查及 A1Policy.validate_post；异常直接进入回滚，没有持久三值验收状态或受限补验。 | 按 V1.4.1 建立适用的 PASS / PROVEN_FAIL / EVIDENCE_UNAVAILABLE 处理；暂时缺证据不能直接当作业务失败。 |
| D7 | Broker | Broker acceptance 返回值只有 PASS/FAIL；connection_unavailable、IO 错误和凭据读取异常进入 failed_checks。引擎最多尝试三次后回滚。 | 将真实业务反例与暂时不可取证区分；保留有限新版补验，但按组件及慢速环境确定次数/间隔。 |
| D8 | Manager / Broker | 签名发布实现明确是 HA-only；Manager/Broker target JSON 主要校验 artifact id/digest 和 compatibility 字段，没有统一的签名索引/签名清单验签入口。 | V1.4.1 的可信发布合同需要覆盖三个组件。复用现有 HA 信任根/签名原语，形成组件无关的签名发布准入；保留各组件专用执行器。 |
| D9 | 用户入口 | `t1_ota_manager.py` 和 `t1_ota_ipc.py` 只处理 Home Assistant 更新意图与状态；Manager/Broker 仍主要通过宿主 CLI 路径操作。 | 尚未实现 V1.4.1 的一个系统更新入口、组件选择、统一状态和只读展示。复用现有 Manager/host IPC，不新增第二套特权执行器。 |
| D10 | Manager | 当前目标清单为 IMAGE_ONLY，声明 database_migration_required=false、config_migration_required=false；Generic V2 的 A1 检查要求数据库 schema/version 不漂移，没有 Manager 数据备份/恢复路径。 | 当前只适合无持久数据迁移的 Manager 镜像更新。凡目标需要数据库/配置迁移，必须先实现并验证受保护数据恢复；否则发布准入拒绝。 |

### P1 — 时间与慢速环境

当前源码仍有多处固定硬超时，例如 Docker image load 1800 秒、systemd services stop/start 180 秒、默认服务就绪 120 秒、HA 服务就绪 600 秒、Broker stop/start 120 秒、HA recovery retry service 45 分钟。HA 新版验收为最多 3 次、间隔 20 秒；恢复定时器每 30 秒触发。

V1.4.1 已要求按 T1 性能、网络、USB 吞吐、数据量和实际进展确定宽裕的阶段时限。下一轮应区分：
- **操作超时：** 命令或单次观察的合理上限；
- **无进展判定：** 文件大小、已处理字节、阶段状态或其他可信进度长期不变；
- **整笔事务耗时：** 不承诺固定总时长；只要有效进展持续，不因总耗时较长直接失败。

优先复核 image load、USB 导入/导出、备份/恢复、数据库检查和服务启动。不能简单删除所有超时；需要保留真正卡死时的安全退出与自动恢复。增加代表性慢速网络、慢 USB、大数据量和低资源启动测试。

### P2 — 后续独立维护

V1.4.1 将 Updater/checker 自更新定义为独立维护事务并纳入全局互斥；当前 `infra/n3w-t1/updater-releases/README.md` 仍是归档合同，尚无正式 1.0.0 发布，也未见完整自更新执行闭环。它不应与三组件业务 OTA 混为一笔，但需在后续执行计划中保留独立工作项。

## 5. 关键代码位置

- Generic V2 组件枚举与目标：[`n3w_t1_core_updater_v2_common.py`](../../tools/n3w_t1_core_updater_v2_common.py)，`COMPONENTS` 与 `ComponentTarget.from_document`。
- Generic V2 apply/rollback：[`n3w_t1_core_updater_v2.py`](../../tools/n3w_t1_core_updater_v2.py)，apply 及 rollback；rollback 当前允许 COMMITTED。
- Legacy Manager 入口：[`n3w_t1_core_updater.py`](../../tools/n3w_t1_core_updater.py)，旧 schema plan/apply fallback；[`n3w_t1_core_updater_core.py`](../../tools/n3w_t1_core_updater_core.py) 与 [`n3w_t1_core_updater_state.py`](../../tools/n3w_t1_core_updater_state.py)。
- HA 互斥/恢复验收：[`n3w_t1_core_updater_ha_usb.py`](../../tools/n3w_t1_core_updater_ha_usb.py)、[`n3w_t1_core_updater_ha_usb_state.py`](../../tools/n3w_t1_core_updater_ha_usb_state.py)、[`n3w_t1_core_updater_ha_recovery_startup.py`](../../tools/n3w_t1_core_updater_ha_recovery_startup.py)。
- Broker token/验收/恢复：[`n3w_t1_core_updater_broker.py`](../../tools/n3w_t1_core_updater_broker.py)、[`n3w_t1_core_updater_broker_acceptance.py`](../../tools/n3w_t1_core_updater_broker_acceptance.py)、[`n3w_t1_core_updater_broker_state.py`](../../tools/n3w_t1_core_updater_broker_state.py)。
- HA-only 签名发布：[`n3w_t1_core_updater_signed_release.py`](../../tools/n3w_t1_core_updater_signed_release.py) 与 [Updater release archive contract](../../infra/n3w-t1/updater-releases/README.md)。
- Manager HA-only UI/IPC：[`t1_ota_manager.py`](../../host/greenhouse-manager/src/greenhouse_manager/runtime/t1_ota_manager.py)、[`t1_ota_ipc.py`](../../host/greenhouse-manager/src/greenhouse_manager/runtime/t1_ota_ipc.py)。

## 6. 文档与源坐标问题

V1.4.1 附录当前的 `SOURCE_BASELINE=f553c174...` 指向历史 MOTA 文档提交，不是产品源码提交。该提交相对 Broker archive 只有四份 MOTA 设计/计划文档差异，非文档源码差异为零。建议在 S1-01 重新绑定时将其改为 `UNBOUND` 或明确列出 Manager、HA、Broker、整合候选各自的精确源码坐标，不能把 MOTA 文档提交当成产品源码基线。

PR #10 的 S1 Master Plan 仍以 V1.4（`338acf7c`）为架构权威，Current State/Index 也只在未合并分支中对齐 V1.4。main 当前仍指向 V1.2 且任务 UNBOUND。开始产品代码改造前，必须先将 S1 Master Plan、Current State、State Index、handoff 和候选源码绑定更新到 V1.4.1。

## 7. 推荐执行顺序

1. **S1-01：** 归档 V1.4.1 权威，修正 source baseline 字段，重新绑定 main、PR #8/#10/#12/#13、HA R8、Broker BOTA-09.2、Manager 目标和 MOTA 历史。
2. **S1-02：** 收敛旧 legacy 写入口及 Generic V2 的 HA/Broker 旁路；将签名发布准入扩展到三个组件。
3. **S1-03：** 完成双向全局互斥、COMMITTED 终态保护、Broker 活进程启动许可。
4. **S1-04：** 补齐 Manager 自动恢复、前代健康验收及数据保护边界。
5. **S1-05：** Broker 三值验收、HA/Broker/Manager 时间与慢速环境定向补缺；保留已有 HA/Broker 已通过证据的适用范围。
6. **S1-06：** 统一更新入口和只读状态。
7. **S1-07/S1-08：** 绑定精确候选，执行受影响回归、代表性慢速环境、断电/中断/回滚验收并归档。

## 8. 本次边界

```text
AUDIT=READ_ONLY_COMPLETE
ARCHITECTURE=V1.4.1
PRODUCT_SOURCE_MUTATION=false
TEST_EXECUTION=false
CI_POLLING=false
T1_ACCESS=false
BOARD_USB_ACCESS=false
CREDENTIAL_ACCESS=false
DEPLOYMENT=false
MERGE=false
RELEASE=false
TEST_EVIDENCE_IDS=NONE_REQUIRED(read-only source/metadata audit; no test or live execution)
```

**总判断：** 单组件目标模型、共享锁、HA/Broker 专用恢复链已有可复用基础；当前主要缺口集中在旧入口旁路、Manager 自动恢复、已提交事务保护、Broker 活进程许可、三值验收、通用签名准入和统一入口。先修这些边界，再做大规模回归，不需要重写三套 OTA。
