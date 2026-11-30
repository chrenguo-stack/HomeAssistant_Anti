# N3-W T1 Core Stack OTA V1.4 — S1 单组件 OTA 收敛阶段执行计划

`STAGE_EXECUTION_PLAN_TEMPLATE_VERSION=1.0`

日期：2026-11-30

## 1. 计划身份与权威

```text
PLAN_ID=N3W_T1_CORE_STACK_OTA_V1_4_S1_SINGLE_COMPONENT_CONVERGENCE
PLAN_VERSION=1.0
PLAN_STATUS=ACTIVE
LONG_TERM_GOAL=N3W_T1_OTA_PRODUCTIZATION
STAGE_GOAL=V1_4_SINGLE_COMPONENT_OTA_CONVERGENCE
TASK_CHAIN_MUTATION_ALLOWED=false
ARCHITECTURE_HEAD=338acf7c2b935a5643696363011c4b09585acc4b
ARCHITECTURE_BLOB=ce0612ae183bb4ac315b528d90f1bdb9d7ea8c8e
MAIN_AT_REBIND=36f9f344e7b2783cd65bad3add4b08abcd7dff78
BROKER_ARCHIVE_HEAD=bf98149da1c4d7cf997c87525fb76e7859825b15
BROKER_PRODUCT_SOURCE_HEAD=dc64425087557fa3d6c3d9e099aa6ba9b8fa980b
HA_R8_ARCHIVE_HEAD=676985216d6b653ff790d9f1109d0bc48ef15bf2
HA_R8_PRODUCT_SOURCE_HEAD=8bf8a94c071a0db2f6f9f2c12d2f5100b3dadd85
HISTORICAL_MOTA_HEAD=f553c174a43f032bed00396e113a0598dc572cc8
ACTIVE_EXECUTION_SOURCE_HEAD=UNBOUND
CURRENT_TASK_ID=S1-01
NEXT_TASK_ID=S1-01
TASK_ALIGNMENT=PASS
```

产品技术权威仅为 [T1 Core Stack OTA V1.4](N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.4_20261130.md)，固定架构提交 `338acf7c2b935a5643696363011c4b09585acc4b`。本计划只定义阶段任务链，不改变产品架构、历史验收结论或授权边界。

治理依据：[阶段计划标准](STAGE_EXECUTION_PLAN_STANDARD.md)、[阶段计划模板](templates/STAGE_EXECUTION_PLAN_TEMPLATE.md)、[仓库规则](../../AGENTS.md)、[Current State](N3W_CURRENT_STATE.md)、[State Index](N3W_CURRENT_STATE_INDEX.md)、[KNOWN_FAILURES](KNOWN_FAILURES_AND_REGRESSION_GUARDS.md)。

固定历史证据：
- HA R8 / A2 冻结归档：`676985216d6b653ff790d9f1109d0bc48ef15bf2`；产品源码头：`8bf8a94c071a0db2f6f9f2c12d2f5100b3dadd85`。
- Broker BOTA-09.2 归档：`bf98149da1c4d7cf997c87525fb76e7859825b15`；产品源码头：`dc64425087557fa3d6c3d9e099aa6ba9b8fa980b`。
- 历史 MOTA：`f553c174a43f032bed00396e113a0598dc572cc8`，停止执行，仅保留历史设计、提交与证据。
- V1.4 文档 PR #8：OPEN / DRAFT / MERGEABLE / NOT MERGED；该 PR 的 11 个工作流 SUCCESS 只证明文档提交适用检查，不证明产品 OTA 测试通过。S1 分支包含固定 V1.4 文档副本；PR #8 独立保留，合并仍是单独决策。

## 2. 执行与协作方式

GitHub 是持久工程工作区。源码、测试、阶段计划、状态、失败护栏和关键交接均以 GitHub 精确提交为准；Mac 本地工作区不是开发、审计或 CI 的前置条件。仅当任务明确依赖本地环境、未归档文件或真实设备时才要求本地操作。不得因为未提供本地 `git status` 而阻断纯远端只读审计或 GitHub CI 工作。

常规顺序：fresh rebind → 小范围源码/文档检查 → 有界提交 → 重新读取提交与 diff → GitHub Actions CI → focused review → 归档。每个精确 CI head 最多主动检查三次；仍 pending 时停止轮询并提供链接。CI 绿灯不替代源码审查。重要合并、main 写入、T1/实机、凭据、部署和发布仍遵守各自授权边界。不得提交秘密、私人运行地址、原始凭据或私有设备身份材料。

## 3. 范围

### IN_SCOPE
- V1.4 唯一 OTA 架构权威与 S1 master plan / Current State 绑定。
- 建立非破坏性、可追溯的 S1 源码集成候选；复核 main、HA R8、Broker BOTA-09.2 的差异、包入口、测试和证据边界。
- 单组件签名准入、旧写入口治理、共享互斥、独立终态、自动恢复、Manager 单组件恢复、HA/Broker 定向补缺。
- 统一产品更新入口与只读状态；适用的安全检查、定向回归、构建与实验室验证。
- 保留已通过且未受改动影响的 HA/Broker 证据，不无条件重跑全部历史测试。

### OUT_OF_SCOPE
- 恢复 MOTA 多组件协调器、联合回滚、跨组件延迟提交、自动批量安装、固定升级顺序或第五个总账本。
- S2 Updater 自更新实现；S3 R9 产品验收；S4 R10 main 合并与发布准备。
- 板端固件修改、生产 T1、真实 USB 格式化、生产凭据操作、生产部署及无关重构。
- 不把 SIGKILL/systemctl reboot 证据描述为真实断电证明。

## 4. 固定谱系核查结论与待绑定项

共同祖先 `4fde1b7c5cc0aa224fa3574b8b4cc638edd93647` 的文件树比较：main 有 23 个变更路径，Broker 归档有 252 个；main 独有 19 项、Broker 独有 248 项、重叠且最终内容不同 4 项，重叠产品源码路径为零。四份冲突均为开发文档：`N3W_CURRENT_STATE.md`、`N3W_CURRENT_STATE_INDEX.md`、`N3W_PROJECT_WORKING_CONTEXT.md`、`templates/STAGE_EXECUTION_PLAN_TEMPLATE.md`。Broker 归档至历史 MOTA 头的差异为四份 MOTA 设计/计划文档；未发现远端 MOTA 规划器实现。

上述文件树级结论不是集成验证。S1-01 必须继续逐项复核 main 独有 CI、安全、证据工具及 Broker/HA 35 个非 docs 源码差异，确定候选树和测试覆盖。不得直接整体合并 Broker PR #7（其分支与 main 分叉），不得删除/改写历史分支或冻结证据。当前执行源码头保持 UNBOUND，直到候选树、构建入口和适用测试被精确绑定。

## 5. 完整任务链

```text
TASK_CHAIN=
S1-01 归档与源谱系绑定
→ S1-02 单组件签名准入和旧写入口收敛
→ S1-03 全局互斥、独立终态与启动保护
→ S1-04 Manager 单组件恢复补缺
→ S1-05 HA/Broker 定向契约补缺
→ S1-06 统一产品入口与只读状态
→ S1-07 精确候选与实验室回归
→ S1-08 阶段验收与证据归档
INITIAL_TASK=S1-01
```

### S1-01 — 归档与源谱系绑定

```text
TASK_ID=S1-01
GOAL=建立 V1.4 唯一权威、活动 master plan 与可执行精确源码基线
PRECONDITIONS=V1.4 固定文档和历史 HA/Broker 证据已重新绑定
ACTIONS=归档本计划并同步 Current State/Index；核对 main/Broker/HA/MOTA 文件树与冲突文档；保留 main 治理、安全扫描、证据索引和有效测试；分类 HA/Broker 非 docs 差异；核对打包、运行入口、历史账本兼容及受影响测试；建立独立 clean successor 候选并绑定 tree/commit；补齐全仓入口审计
EXIT_CRITERIA=唯一活动计划及当前坐标一致；V1.4 文档在候选中可读；候选来源和每个差异有分类；无未分类源码漂移；适用安全检查通过；执行源码头和归档头精确绑定；MOTA 明确停止
EVIDENCE=固定 refs、Git tree/blob 比较、PR/CI 链接、候选 commit/tree、差异清单、审计记录
NEXT_TASK=S1-02
STOP_BOUNDARY=不合并 main/PR #7/#8；不访问 T1/板卡；谱系、打包或安全边界不明时不做产品源码写入
```

### S1-02 — 单组件签名准入和旧写入口收敛

```text
TASK_ID=S1-02
GOAL=所有产品写入口都只能执行一个经签名及批准组合验证的组件目标
PRECONDITIONS=S1-01 执行源码候选固定
ACTIONS=复用现有签名发布、组合身份、ComponentTarget 与 HA 专用限制；PREPARE/INSTALL 双重重核；约束旧 Generic V2/legacy 直接 apply 旁路；核验包和部署入口可达性
EXIT_CRITERIA=三种单组件正例通过；零差异、合同单独变化、多组件变化、错组合/错工件/不可信签名/同名冲突均在停服前拒绝；无旧产品写入口旁路
EVIDENCE=签名、组合身份、入口可达性和正反样本测试
NEXT_TASK=S1-03
STOP_BOUNDARY=不得放宽 V1.4 兼容策略或允许多组件
```

### S1-03 — 全局互斥、独立终态与启动保护

```text
TASK_ID=S1-03
GOAL=复用各组件账本与共享锁，保证事务互斥、独立提交和恢复
PRECONDITIONS=S1-02 入口合同成立
ACTIONS=统一活动事务判定和锁内认领；修复 legacy prepare_new 检查；保护已提交终态；禁止常规已提交事务回滚；复用 HA 活进程许可思想补 Broker 启动许可；保留 U3 容量特例及 BOTA-09.2 启动路径
EXIT_CRITERIA=并发/重复请求仅一笔活动；损坏未知记录 fail-closed；A 成功后 B 失败不撤销 A；SIGKILL 残留许可不能启动错误身份；不新增第五账本
EVIDENCE=锁/账本/并发/进程许可/旧记录兼容定向测试
NEXT_TASK=S1-04
STOP_BOUNDARY=不清除未知账本或重置生产状态
```

### S1-04 — Manager 单组件恢复补缺

```text
TASK_ID=S1-04
GOAL=Manager 本机更新失败后可自动恢复到本笔前健康状态
PRECONDITIONS=S1-03 共享事务合同稳定
ACTIONS=复用 Generic V2 与 A1/adapter；核实真实数据写入者、挂载、数据库伴随文件和容量；建立最小静止备份/恢复点及持久恢复责任；复用幂等启动恢复分派
EXIT_CRITERIA=正常更新、目标失败、数据变更回滚、容量不足及关键中断恢复均有确定性实验室证据；不恢复未更新组件身份；未恢复不报告最终 FAILURE
EVIDENCE=Manager/Generic V2、数据静止与伴随文件、隔离 Linux/Docker 测试
NEXT_TASK=S1-05
STOP_BOUNDARY=不得引入强制 USB 或平行恢复平台
```

### S1-05 — HA/Broker 定向契约补缺

```text
TASK_ID=S1-05
GOAL=保留独立引擎，只修复 V1.4 下的真实差距
PRECONDITIONS=S1-03/04 稳定
ACTIONS=保留 HA USB、签名、恢复、pre-R9 自然证据和无 sidecar 修复；修复 Broker 准备拒绝与安装失败语义、持久三值验收、完整组合重核、启动许可及用户数据保护；按实际影响补回归
EXIT_CRITERIA=单组件更新/回滚符合 V1.4；合法静默不误判失败；真实故障可证明；不撤销此前已提交事务；历史 BOTA-09.2/HA R8 证据仅按其范围继承
EVIDENCE=受影响 HA/Broker 测试、精确包绑定和历史回归
NEXT_TASK=S1-06
STOP_BOUNDARY=真实 USB、重启、断电、部署需要单独授权
```

### S1-06 — 统一产品入口与只读状态

```text
TASK_ID=S1-06
GOAL=一个用户入口选择单组件，显示准确状态，宿主恢复独立运行
PRECONDITIONS=S1-02～05 执行器稳定
ACTIONS=复用现有 Manager/host IPC/HA update；增加组件选择、检查、准备、安装、只读状态；保持权限边界和旧 HA schema；重复请求不重复安装；前端失联不影响恢复
EXIT_CRITERIA=一次只选一项；只读状态无副作用；不同组件终态不混淆；USB/维护停机/恢复状态准确显示
EVIDENCE=IPC、Manager、前端和宿主隔离测试
NEXT_TASK=S1-07
STOP_BOUNDARY=不新增第二套 OTA 平台或特权控制器
```

### S1-07 — 精确候选与实验室回归

```text
TASK_ID=S1-07
GOAL=绑定源码、运行包、测试和支持迁移范围
PRECONDITIONS=S1-02～06 完成
ACTIONS=独立源码复核、安全扫描、包入口检查；精确构建 PYZ/镜像/单元；实验室覆盖三组件独立更新/回滚、中断、A 成功 B 失败、数据保护和兼容性；归档 CI 与证据
EXIT_CRITERIA=适用 CI/测试/构建真实通过；已知故障护栏无退化；未执行/跳过/待实机明确标记发布阻断
EVIDENCE=source/tree、artifact SHA、manifest、CI、测试索引
NEXT_TASK=S1-08
STOP_BOUNDARY=CI pending 最多检查三次；无实机授权不伪造物理 PASS
```

### S1-08 — 阶段验收与证据归档

```text
TASK_ID=S1-08
GOAL=S1 独立闭环并为 S2 提供精确输入
PRECONDITIONS=S1-07 候选与验证闭环
ACTIONS=复核 V1.4 合同、差距处置、三组件独立终态/恢复、迁移兼容和证据边界；更新 Current State/Index/KF/测试索引；整理 S2 接口但不实施自更新
EXIT_CRITERIA=无未解决源级阻断；未授权/缺环境的物理和发布债务显式阻断；无关键知识仅存聊天；下一阶段只指向 S2
EVIDENCE=S1 closure、精确候选、测试/构建/CI/证据索引
NEXT_TASK=S2
STOP_BOUNDARY=不提前执行 S2、S3/R9 或 S4/R10
```

## 6. 阶段退出条件

- 所有产品写入口均执行一次单组件批准迁移。
- 全局互斥覆盖现有组件账本；独立终态和自动恢复无跨事务撤销。
- Manager、Broker、HA 适用独立更新/回滚/中断和兼容回归闭合。
- 统一入口、只读状态、数据保护和 HA USB 合同符合 V1.4。
- 适用安全扫描、源码复核、实验室验证和证据归档真实完成。
- 未授权/未执行的实机和发布路径显式列为阻断，不冒充 PASS。
- 关键知识均归档；下一阶段只指向 S2。

S1 源码/实验室闭环与生产发布就绪分开。源级安全、自动恢复或必要实验室验证未闭合时，不得将 S1 标记 CLOSED。

## 7. 任务链变更记录

| Revision | Commit | Change | Reason | Current State synchronized |
|---|---|---|---|---|
| 1.0 | 本提交 | 建立正式活动任务链；取消本地仓库作为前置条件；以 GitHub 远端固定 refs 为证据 | 统一 GitHub 协作与 CI 流程，不把本地副本状态误当产品权威 | yes |

## 8. Current State / Handoff 绑定

本计划 blob SHA 将在提交后由 GitHub 返回并复核。Current State / Index 指向该固定 blob/commit。活动源码候选仍 UNBOUND，S1-01 继续负责精确集成谱系闭环。

```text
MASTER_TASK_DOCUMENT=docs/development/N3W_T1_SINGLE_COMPONENT_OTA_V1_4_S1_STAGE_EXECUTION_PLAN_20261130.md
MASTER_TASK_DOCUMENT_SHA=SEE_CURRENT_STATE_EXACT_BLOB_BINDING
ACTIVE_STAGE_ID=N3W_T1_CORE_STACK_OTA_V1_4_S1_SINGLE_COMPONENT_CONVERGENCE
CURRENT_TASK_ID=S1-01
NEXT_TASK_ID=S1-01
TASK_CHAIN_STATUS=ALIGNED
ACTIVE_EXECUTION_SOURCE_HEAD=UNBOUND
ARCHITECTURE_MERGED_TO_MAIN=false
PR8_MERGE_AUTHORIZATION=NOT_GRANTED
T1_ACCESS=false
T1_MUTATION=false
BOARD_ACCESS=false
PRODUCT_SOURCE_MUTATION=false
MERGE=false
RELEASE=false
```
