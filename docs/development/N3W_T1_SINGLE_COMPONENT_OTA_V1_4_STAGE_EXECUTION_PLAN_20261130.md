# N3-W T1 Core Stack OTA V1.4 — S1 单组件 OTA 收敛阶段执行计划

STAGE_EXECUTION_PLAN_TEMPLATE_VERSION=1.0

日期：2026-11-30
状态：ACTIVE（GitHub review branch；尚未合并 main）
定位：本文件是 S1 唯一 master task-chain authority。产品技术合同只由固定 V1.4 架构定义；本计划只定义任务顺序、范围和完成条件。

## 1. 计划身份与固定权威

PLAN_ID=N3W_T1_CORE_STACK_OTA_V1_4_S1_SINGLE_COMPONENT_CONVERGENCE
PLAN_VERSION=1.0
PLAN_STATUS=ACTIVE
LONG_TERM_GOAL=N3W_T1_OTA_PRODUCTIZATION
STAGE_GOAL=V1_4_SINGLE_COMPONENT_OTA_CONVERGENCE
TASK_CHAIN_MUTATION_ALLOWED=false

ARCHITECTURE_VERSION=V1.4
ARCHITECTURE_COMMIT=338acf7c2b935a5643696363011c4b09585acc4b
ARCHITECTURE_BLOB=ce0612ae183bb4ac315b528d90f1bdb9d7ea8c8e
ARCHITECTURE_PR=8
ARCHITECTURE_PR_STATUS=OPEN_DRAFT_UNMERGED

MAIN_AT_REBIND=36f9f344e7b2783cd65bad3add4b08abcd7dff78
BROKER_ARCHIVE_HEAD=bf98149da1c4d7cf997c87525fb76e7859825b15
BROKER_PRODUCT_SOURCE_HEAD=dc64425087557fa3d6c3d9e099aa6ba9b8fa980b
HA_R8_ARCHIVE_HEAD=676985216d6b653ff790d9f1109d0bc48ef15bf2
HA_R8_PRODUCT_SOURCE_HEAD=8bf8a94c071a0db2f6f9f2c12d2f5100b3dadd85
HA_PRE_R9_DOCUMENT_REF=bf98149da1c4d7cf997c87525fb76e7859825b15
HA_PRE_R9_DOCUMENT_BLOB=e613afe5c13d13fcc9f752211a3d1de4f4c83637
HISTORICAL_MOTA_HEAD=f553c174a43f032bed00396e113a0598dc572cc8
ACTIVE_EXECUTION_SOURCE_HEAD=UNBOUND

REMOTE_GITHUB_IS_DURABLE_SOURCE_OF_TRUTH=true
LOCAL_MAC_WORKTREE_IS_SOURCE_AUTHORITY=false
LOCAL_WORKTREE_RECLONE_REQUIRED=false
LOCAL_WORKTREE_MUTATION=false
LOCAL_WORKTREE_STATUS=NOT_REBOUND_NOT_REQUIRED_FOR_REMOTE_DOCS_ONLY_WORK
PRODUCT_SOURCE_MUTATION=false
T1_ACCESS=false
T1_MUTATION=false
MERGE=false
RELEASE=false

固定来源：
- V1.4 架构原文：https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/338acf7c2b935a5643696363011c4b09585acc4b/docs/development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.4_20261130.md
- 阶段执行计划标准：docs/development/STAGE_EXECUTION_PLAN_STANDARD.md；模板：docs/development/templates/STAGE_EXECUTION_PLAN_TEMPLATE.md
- main Current State / Index：固定于 36f9f344e7b2783cd65bad3add4b08abcd7dff78
- Broker Current State / Index / KNOWN_FAILURES：固定于 bf98149da1c4d7cf997c87525fb76e7859825b15
- HA R8 A2 与 pre-R9 加固：docs/development/N3W_T1_OTA_V1_3_R8_BASELINE_67698521_A2_VERIFICATION_AND_PRE_R9_HARDENING_20261128.md
- Broker BOTA-09.2：docs/development/N3W_T1_BOTA092_S6_ATTEMPT02_AND_S7_FINAL_CLOSURE_20261129.md (blob bc426371b4df42273a7d6588662c7838913f440f)

## 2. 当前基线事实与证据边界

1. V1.4 是唯一现行 OTA 上位架构。PR #8 仍为 OPEN / DRAFT / MERGEABLE / NOT MERGED；文档提交的适用工作流已成功，但这不代表产品 OTA 源码、Docker 集成或实机验收通过。
2. Broker 归档头为 bf98149...，精确产品源码头为 dc644250...。BOTA-09.2 结论为 CLOSED_PASS_SCOPED_LAB；记录 471 pytest passed、2 skipped、1 deselected、9 unittest passed。远端 CI 为 DEFERRED_NOT_PASS，生产发布验收未建立。
3. HA R8 固定归档为 67698521...，产品源码为 8bf8a94...；A2 证据是 408 HA updater pytest passed / 1 skipped、35 Manager OTA tests passed、9 安全单测通过及精确 PYZ 绑定。pre-R9 两项 false-failure 修复有本地等效验证，但物理跟进未闭合。
4. 历史 MOTA 远端分支只比 Broker 归档增加四份 MOTA 文档；未发现远端已提交的多组件规划器实现。MOTA-02～09 停止执行，历史分支、提交和证据保留，不恢复旧授权。
5. main 与 Broker 分支从共同祖先比较：main 变更 23 路径，Broker 变更 252 路径；main 独有 19、Broker 独有 248、重叠且内容不同 4，重叠产品源码为零。四个冲突文档为 Current State、State Index、Project Working Context、Stage Execution Plan Template。Broker 相对共同祖先无文件删除。此为文件树级证据，不等于集成、构建或运行验证。
6. HA R8 产品源码 8bf8a94... 至 Broker 产品源码 dc644250... 的精确递归文件树差异为 63 个路径，其中 37 个非文档路径：14 个 HA / Updater / shared-core 路径，23 个 Broker 专属 engine / config / systemd / test / historical executor 路径。旧草案中的 35 项估计已纠正。HA 源码是 Broker 产品源码的祖先，Broker 产品源码继承 HA R8 后增加了 Broker 能力和 HA pre-R9 两项 false-failure 修复；仍须逐项复核，不将两侧历史 PASS 自动合并成当前候选 PASS。
6. HA R8 与 Broker 产品源码之间有 37 个非文档差异，经精确文件树复核，差异共 63 个路径，其中 37 个非文档路径：14 个 HA/Updater/shared-core 路径，23 个 Broker engine/config/systemd/test/historical executor 路径。必须按实际模块、包、测试及接口影响审查；不能将两个历史 PASS 自动合并成当前候选 PASS。
7. 操作员提供的 Mac 工作区 HEAD b6f506f... 是 Broker 最新归档的祖先，落后 52 commits；另两个本地分支 de7748da...、b42fd471... 也均为 Broker 归档祖先。未取得完整本地 status / ignored / untracked 输出，因此不声称本地工作区干净。旧工作区不被修改、删除或重置，也不作为远端 S1 源码权威。


### S1-01 integration candidate — recommended disposition (read-only; not executed)

- 建议以本 S1 review branch 为候选第一父提交，使用 Broker 归档 bf98149... 作为第二父提交，建立独立 source-successor/integration branch；不直接合并 PR #7，也不直接改 main。
- 该集成属于重要分支合并，尚未执行；必须取得用户明确授权后才能创建两父 merge commit。当前仅完成只读文件树与源码谱系审查。
- 产品源码处理：保留 Broker 归档内的 37 个非文档差异（14 个 HA/Updater/shared-core、23 个 Broker engine/config/systemd/tests/historical executors），与 HA R8 源码祖先关系一致；对实际入口、PYZ、systemd、manifest、测试和包可达性做后续 exact review。
- Current State / Index：不把 Broker 分支的大型历史快照直接覆盖到 main 的精简状态文件；将 Broker Current State / Index 完整快照作为只读历史归档，现行 Current State / Index 只绑定 V1.4 和 S1 当前坐标，并引用 BOTA-09.2 精确 closure。
- Project Working Context：以 main 最新治理版本为基础，更新 V1.4 当前架构指针；只选择性吸收 V1.4 仍保留的稳定容量/恢复约束，不回退 main 的 handoff V1.5、Stage Plan 与本地开发治理规则。
- Stage Execution Plan Template：保留 main 的空白通用模板；将 Broker 模板中已关闭的 R8 活动计划实例独立归档为历史计划文件，保留原始提交/blob 引用，不把已关闭实例继续放在通用模板内。
- KNOWN_FAILURES：该文件不是四个内容冲突文件；本 review branch 已直接继承 Broker 精确文件 blob a9b20fc51714c20968cd013306ebf6e21d2f90db（固定来源 bf98149...）。相对 main 为 +73/-1，增加 BOTA-09.2 两项 scoped findings、Colima/Docker Hub 与 native Linux 环境记录、KF-143 至 KF-159，并修订 KF-078。两项 BOTA finding 仍保持未分配 KF 编号，不擅自编号。
- 其余 Broker-only 文档、BOTA 证据、HA pre-R9 closure、测试与执行包均保留原始历史路径；执行包不因此获得重新执行授权。


### S1-01 source audit — refined exact findings (static review, not runtime reproduction)

| ID | 精确源码证据 | 结论 | S1 disposition |
|---|---|---|---|
| F01 | CLI legacy apply、Generic V2 apply、Broker prepare 接受本地 raw target JSON；ComponentTarget / legacy Target 本身不验证发布签名；signed_release.py 当前只验证 HA-only 发布 | CONFIRMED_SOURCE_GAP：三组件存在绕过统一签名准入的直接入口 | S1-02 将签名发布准入置于所有写入口之前；旧入口 fail-closed 或只保留内部受限调用 |
| F02 | legacy StateStore.prepare_new 只检查 manager-upgrade.json；V2、HA、Broker store 已相互检查 V2/legacy/HA/Broker 账本 | CONFIRMED_SOURCE_GAP：旧 Manager 入口可忽略另一组件已准备但未终结的事务 | S1-03 只补 legacy Manager 跨账本检查；不重写已有 V2/HA/Broker 检查 |
| F03 | CoreUpdater._rollback_locked 与 MultiComponentCoreUpdater.rollback 均接受 COMMITTED | CONFIRMED_SOURCE_GAP：已提交业务事务仍可被显式 rollback | S1-03 禁止回滚 COMMITTED；历史恢复只允许非终态/恢复责任场景 |
| F04 | Broker _controlled_broker_start_window 只写 transaction_id；check_broker_start 只比较 token 内容；SIGKILL 不执行 finally，/run token 会留在同一 boot | CONFIRMED_SOURCE_GAP：同 boot 进程死亡后可能保留启动许可 | S1-03 复用现有全局锁/活执行者证据；增加 same-boot SIGKILL + stale-token 回归 |
| F05 | Broker _install_locked 在消费授权前核对 Broker predecessor / image ID，但未将当前 Manager/HA peer runtime 与 prepare 时的 pre_peer_runtime 比较 | CONFIRMED_SOURCE_GAP：准备后 peer 漂移可能在安装前未被拒绝 | S1-05 在 claim/stop 前重核完整 peer runtime、binding mode 与相关合同 |
| F06 | ha-recovery startup dispatcher 只恢复 HA USB 与 Broker；services-activation 的启动条件只检查 HA/Broker；没有 Manager V2/legacy startup recovery dispatch | CONFIRMED_SOURCE_GAP：Manager 中断/重启事务没有与 HA/Broker 等价的自动接管 | S1-04 在 Manager/HA 服务启动前恢复或阻止 Manager；不可先启动未核验目标 |
| F07 | production compose 将 /var/lib/greenhouse-manager/manager 与 /var/lib/greenhouse-manager/n3w bind-mount；运行时 wiring 会创建 CredentialLifecycleStore，其初始化可把旧 credential_lifecycle 表复制到 credential_assignments 后 DROP 旧表；ReplayRegistry 对 schema_version 严格拒绝不匹配；Generic V2 ComponentAdapter 只有 quiesce/activate/peer verify，没有 data backup/restore。HistoryStore 另有 v2 rename/copy/drop migration，但当前已审查的生产 wiring 尚未找到其实例化路径，不能把它误记为已确认运行路径 | CONFIRMED_CONDITIONAL_DATA_RECOVERY_GAP：若客户机存在旧 credential_lifecycle 表，Manager 启动会迁移并删除旧表；Generic V2 / legacy rollback 只恢复镜像，不恢复 DB | S1-04 绑定实际目标 schema/migration；对任何非向后兼容迁移，在首次停服前备份真实受影响 DB/目录并验证可恢复；仅当候选证明不迁移或向后兼容时才免备份，不新建通用备份引擎 |
| F08 | Broker _evaluate_target_acceptance 将 observation/credential load error 转成 FAIL；evaluate_broker_acceptance 只有 PASS/FAIL，所有 failed_checks 进入有限重试后 rollback | CONFIRMED_SOURCE_GAP：观察不可用与业务明确失败被混为一类 | S1-05 使用 PASS / PROVEN_FAIL / EVIDENCE_UNAVAILABLE；保留有限补验，不把观察器异常误判为业务失败 |
| F09 | Manager t1_ota_manager.py / t1_ota_ipc.py 的 manifest、intent、runtime snapshot 均以 homeassistant 为对象 | CONFIRMED_SCOPE_GAP：现有控制面不是三组件统一入口 | S1-06 扩展现有受限 IPC 与投影；不新增第二个特权控制器 |
| F10 | stack_release.build_upgrade_plan 可表达多项 UPGRADE；当前 signed_release.py 的唯一已核验调用随后强制 manager KEEP / HA UPGRADE / broker KEEP；未发现多组件执行器 | ARCHITECTURAL_RESIDUE：规划 helper 比 V1.4 宽，但未发现当前多组件执行路径 | S1-02 收敛发布合同/规划输出为恰一项业务组件变更；不实现多组件协调器 |
| F11 | legacy StateStore、V2StateStore、BrokerStateStore 均对同一 state-root 目录 flock；HaUsbStateStore.lock 委托 V2StateStore.lock；V2/HA/Broker prepare_new 已跨账本检查 | EXISTING_CONTRACT_REUSE：全局互斥原语与大部分交叉账本检查已存在 | S1-03 保留并验证现有目录锁；只补 legacy Manager 检查，不新增平行锁或第五本账 |

以上是 exact source review 的静态结论；尚未在本轮运行新测试或复现同 boot SIGKILL、跨账本竞争、数据迁移及三值验收。未为静态差距擅自分配新的 KF 编号。

完整路径清单及冲突处置见 [S1 Source Lineage Audit](N3W_T1_OTA_V1_4_S1_SOURCE_LINEAGE_AUDIT_20261130.md)，audit blob 8c510790dab6ca7b9a3c609eb59b715b8250dd16。

## 3. 目标与范围

### IN_SCOPE
- 建立 V1.4 唯一 OTA 权威与 S1 master plan / Current State / Index 绑定。
- 精确复核 main、Broker、HA R8/pre-R9、MOTA 历史谱系，建立独立、可审查的 S1 源码候选。
- 强制所有产品写入口遵守一次只变更一个业务组件的签名准入及批准组合合同。
- 复用既有 Manager Generic V2、Broker OTA、HA USB OTA、共享 state-root 锁、账本和恢复引擎，按已确认差距最小修复。
- 修复旧入口旁路、跨账本活动事务判定、已提交事务回滚旁路、Broker 活执行者许可及 Manager 恢复缺口。
- 提供受限统一检查 / 准备 / 安装 / 只读状态接口。
- 运行受影响的本地 fast、GitHub fast/full、隔离 Linux/Docker 实验室测试；记录未执行和环境限制。

### OUT_OF_SCOPE
- 多组件 Stack 协调器、联合回滚、跨事务延迟提交、自动批量/连续安装、固定组件升级顺序、第五个多组件账本。
- S2 Updater 自更新实现；S3 R9 产品级实机验收；S4 R10 main 合并与发布。
- 板端固件、生产 T1、真实 USB 格式化、生产凭据、无关重构及未经授权的服务变更。

## 4. 完整任务链

S1-01 归档与源码谱系绑定
→ S1-02 单组件签名准入和旧写入口收敛
→ S1-03 全局互斥、独立终态与启动保护
→ S1-04 Manager 单组件恢复补缺
→ S1-05 HA / Broker 定向契约补缺
→ S1-06 统一产品入口与只读状态
→ S1-07 精确候选构建与实验室回归
→ S1-08 阶段验收与证据归档

INITIAL_TASK=S1-01
CURRENT_TASK_ID=S1-01
NEXT_TASK_ID=S1-02
TASK_CHAIN_STATUS=ALIGNED

## 5. 任务节点

### S1-01 — 归档与源码谱系绑定

GOAL：V1.4、master plan、Current State、State Index 与 S1 源码候选有唯一、精确、可追溯的绑定。

PRECONDITIONS：V1.4 已批准；固定文档和分支已 fresh rebind；MOTA 已停止；不访问 T1。

ACTIONS：
- 将本计划和状态坐标归档在 GitHub review branch / PR；PR #8 保持独立，不擅自合并。
- 复核 main、Broker、HA R8/pre-R9、BOTA-09.2、MOTA 的精确 commit、blob、路径、测试与历史证据。
- 分类 4 个重叠文档；保留 main 的证据账本、安全扫描、CI 和治理规则；保留 Broker/HA 的历史验收事实；不覆盖或删除历史记录。
- 审查 HA R8 到 Broker 的 37 个非文档差异及 Broker 归档的打包/测试/入口可达性。
- 选择非破坏性的 S1 successor/integration candidate；记录父提交、精确产品源码头、冲突解决、保留文件及不纳入项。
- 完成完整源码入口、打包、调用链及测试债务清单；同步 Current State / Index。
- 本地 Mac 工作区不是远端只读 rebind、文档提交或 GitHub CI 的前置条件；不执行旧工作区 reset、删除、reclone 或 fast-forward。若后续使用本地开发/测试环境，遵循仓库 local-ai-task-splitting-rules；若要清理或关闭包含本地成果的边界，按 artifact archive rules 完成相应本地/私有工件审计。

EXIT_CRITERIA：
- master plan blob 与 Current State / Index 完全绑定，Task ID 对齐。
- V1.4 归档/PR 状态如实记录；PR #8 未合并不伪装成 main 已切换。
- S1 候选源头、父提交和产品源码头均精确绑定；四个文档差异有明确处理。
- HA/Broker/MOTA 历史证据范围、CI deferred、物理未验收和发布债务明确。
- 无未分类源漂移；S1-02 具备可执行的唯一候选基线。

EVIDENCE：Git commit/tree/blob、PR/CI、源差异清单、完整入口审计、状态与索引绑定。
NEXT_TASK=S1-02
STOP_BOUNDARY：任何 main 或重要分支合并、T1/USB/服务写入、部署及发布都需对应授权；候选集成无法证明安全时停止，不扩大范围。

### S1-02 — 单组件签名准入和旧写入口收敛

GOAL：合法签名也不能绕过一次单组件及批准组合合同。

PRECONDITIONS：S1-01 精确执行候选已绑定。

ACTIONS：
- 复用 stack release、signed release、portable identity、ComponentTarget 和现有适配器。
- 所有产品准入与 PREPARE / INSTALL 二次核对，绑定唯一目标组件、实际前代组合、批准目标、工件摘要/大小/平台、兼容性证据及最低 Updater 版本。
- 仅允许恰一项业务组件身份变化；零差异、两项/三项差异、合同单独变化、错前代、错包、同名不同摘要、撤回/不可信签名及规则版本不足均 fail-closed。
- 检查 CLI、Generic V2、legacy Manager、HA、Broker、IPC、systemd、恢复分派及打包入口；所有 raw target 入口必须先通过签名准入，执行器边界拒绝旁路，不只隐藏 UI。
- 不新增多组件 planner 或 Stack 事务账本。

EXIT_CRITERIA：三个单组件正例成立；所有非法组合在停服和危险写入前拒绝；不存在旧产品写入口旁路；精确调用链和包内入口有测试。
NEXT_TASK=S1-03
STOP_BOUNDARY：若需要放宽 V1.4 或接受多组件变更，停止并重新走架构决策。

### S1-03 — 全局互斥、独立终态与启动保护

GOAL：复用现有锁与独立账本，避免事务互踩、旧终态覆盖及错误启动许可。

ACTIONS：
- 保留现有 state-root 目录 flock 与 V2/HA/Broker 跨账本活动检查；只补 legacy Manager StateStore.prepare_new 对 Generic V2、HA USB、Broker 活动账本的检查，所有读取/认领保持同一锁内。
- 损坏、未知、权限异常、相互冲突及 FAILED_EMERGENCY 记录 fail-closed；合法历史记录向后兼容。
- 同时封闭 legacy CoreUpdater 与 Generic V2 对 COMMITTED 的显式 rollback 入口；已提交事务只能通过新的批准单组件迁移改变，旧事务不能覆盖新事务及其后的合法数据。
- 明确本笔终态与接受组合的唯一持久权威；组合视图仅为可验证重建投影。
- 复用已有 state-root flock 作为活执行者证据，修复 Broker 同 boot SIGKILL 后只凭残留 transaction-ID token 仍可能启动的风险；增加同 boot SIGKILL 回归，不能新增平行 owner 状态机。
- 保留 HA U3 容量替换特例和 BOTA-09.2 Broker-only startup / boot-starting 约束。

EXIT_CRITERIA：跨组件并发只有一个活动事务；重复请求幂等；A 成功后 B 失败不撤销 A；旧终态不覆盖活动；SIGKILL 残留许可不能错误启动；无第五个账本。
NEXT_TASK=S1-04
STOP_BOUNDARY：无法安全识别活动恢复责任时禁止新写入，不手工清账本。

### S1-04 — Manager 单组件恢复补缺

GOAL：保留 Generic V2 原语，补齐 Manager 本机备份、切换、恢复与启动接管差距。

ACTIONS：核实真实写入者/owner/挂载/DB WAL-SHM 与 Manager schema/migration；Generic V2 当前没有 Manager data backup/restore。现有 Manager 运行时包含真实 SQLite schema migration（包括旧表 rename/copy/drop）和严格 schema-version gate；对任何非向后兼容迁移，必须在首次停服前备份实际受影响数据库并验证恢复。只有候选证明不迁移或迁移严格向后兼容时才免备份；不为未受影响目录复制数据，也不新建通用备份引擎。补齐 legacy/V2 Manager 的开机恢复接管，并在 Manager/HA 服务启动前执行或阻断，复用现有恢复原语；恢复失败保持阻断，不先启动未核验目标。

EXIT_CRITERIA：正常更新、目标失败、持久数据兼容性/必要保护、停服前后容量不足及 Manager legacy/V2 中断重启恢复均有隔离环境证据；另两组件身份不变；未恢复不报告最终 FAILURE。
NEXT_TASK=S1-05
STOP_BOUNDARY：不能约束实际数据写入或不能安全恢复时拒绝候选；不临时强制使用 USB。

### S1-05 — HA / Broker 定向契约补缺

GOAL：保留已验收独立引擎，只修 V1.4 真实差距。

ACTIONS：
- HA：保留签名、USB UUID/工件绑定、U0-U13、动态容量、先释放旧镜像再测量、数据保护、恢复及 pre-R9 两项 false-failure 修复；只补受影响差距。
- Broker：保留 BOTA-09.2 本机备份、持久恢复责任、启动分派与 boot-starting 修复；在 INSTALL claim/stop 前重核完整 peer runtime；启动许可需证明 updater 仍存活；验收区分 PROVEN_FAIL 与 EVIDENCE_UNAVAILABLE；保持三值裁决和受保护数据边界。
- 两者都验证旧终态与活动事务共存、恢复与 UI/status 解耦、独立提交和下一笔回滚不撤销上一笔成功。

EXIT_CRITERIA：受影响定向回归通过；合法静默/观察器异常不误报失败，真实业务故障能拦截；HA 介质和动态容量条件正确；Broker 恢复闭环保持；不把历史候选 PASS 推广到新候选。
NEXT_TASK=S1-06
STOP_BOUNDARY：真实 USB、重启、断电、T1 部署需单独授权；未获授权明确标记发布阻断。

### S1-06 — 统一产品入口与只读状态

GOAL：一个系统更新入口选择一个组件，宿主独立执行和恢复。

ACTIONS：复用现有 Manager OTA bridge、HA IPC、受限 Unix socket 与宿主状态投影；提供检查/准备/安装/状态；状态查询只读，不发包、不重启、不推进事务；多候选仅允许选一个；重复点击、超时和坏响应不重提；保留旧 HA IPC schema/语义，不把其他组件结果误报为 HA 安装成功；不暴露 root、Docker socket、任意命令/路径/URL。

EXIT_CRITERIA：三个组件可独立选择；真实活动事务、恢复、终态和实际运行版本显示正确；前端离线不影响宿主恢复；无自动连续安装。
NEXT_TASK=S1-07
STOP_BOUNDARY：不建立第二套 OTA 平台或自定义特权控制器。

### S1-07 — 精确候选与实验室回归

GOAL：源码、运行包、manifest、测试和支持迁移范围精确绑定。

ACTIONS：独立源码复核、公共安全扫描、包内入口可达性、recovery PYZ / Manager / HA 镜像 / systemd 精确构建；按影响运行 focused 与 full tests；隔离 Linux/Docker 测试三个组件单独成功/回滚/中断、A 成功后 B 失败、互斥、旧入口拒绝、数据保护、容量与恢复；记录本地 fast、GitHub CI、Docker 集成分别结果。

EXIT_CRITERIA：本轮适用 CI、测试、构建与证据索引真实通过；skip/deferred/无环境明确列出；未完成实机不宣称实机通过。
NEXT_TASK=S1-08
STOP_BOUNDARY：同一轮 workflow 最多主动检查 3 次；不重跑成功矩阵掩盖代码缺陷。

### S1-08 — 阶段验收与证据归档

GOAL：S1 独立闭环，为 S2 提供明确输入。

ACTIONS：复核 V1.4 适用合同、全部差距 disposition、三组件独立终态/恢复、兼容迁移、CI/实验室证据；更新 KNOWN_FAILURES、test-evidence ledger、Current State / Index；归档候选及摘要；仅定义 S2 的互斥/账本兼容输入，不实现 S2。

EXIT_CRITERIA：所有源级与实验室必要闭环完成；缺实机/环境/授权的发布债务明确阻断对应范围；无未归档关键结果；计划、状态、候选及证据 exact binding 一致。
NEXT_TASK=S2_UPDATER_SIGNED_SELF_UPDATE
STOP_BOUNDARY：不得自动进入 S2、S3/R9 或 S4/R10。

## 6. 最小回归矩阵

1. Manager、Broker、HA 各自一条批准的单组件升级：唯一目标身份变化，另两组件身份不变。
2. 零差异、两项/三项差异、合同单独变化、错前代、错摘要/工件、签名无效/撤回、最低规则不足：在停服与危险写入前拒绝。
3. 三套账本 + legacy 入口并发、重复意图、活动恢复、损坏/未知记录、历史终态与活动事务共存：只有一个活动事务，恢复责任不丢失。
4. 旧 COMMITTED 事务 rollback、陈旧快照覆盖、A 成功后 B 失败：全部拒绝或安全回到 B 的前代，A 及 A 之后合法数据保留。
5. Broker 同 boot SIGKILL 残留 token、真实启动许可、BOTA-09.2 startup dispatch；HA 活进程许可与恢复行为不退化。
6. Manager 备份一致性、WAL/SHM、真实写入者、容量不足、目标失败及启动恢复。
7. HA USB UUID/工件绑定、原盘缺失/慢盘/空间临界、旧镜像释放后测量、pre-R9 natural evidence 与 clean WAL immutable read。
8. 统一 IPC：状态只读、坏响应/超时不重提、旧 HA schema 兼容、前端离线时宿主继续恢复。
9. 实验室中连续独立事务 A 成功、B 失败；不得回退 A，不得自动启动 C。
10. 代表性 SIGKILL/模拟重启/真实重启与断电场景按授权分层；不得将 SIGKILL 或 systemctl reboot 描述为物理断电证据。

## 7. 测试与证据分层

LOCAL_FAST：适用纯 Python / Manager / Simulator / 安全扫描；按仓库 local-ai-task-splitting-rules 和当前 Mac 环境记录。
GITHUB_FAST：每次 PR 的安全、格式、静态和受影响单元/合同检查。
GITHUB_FULL：Ready for review、CI_READY 或显式 full gate 后执行受影响 Docker、Mosquitto/DynSec、Manager、HA 包和集成矩阵。
LAB_LINUX_DOCKER：真实容器/镜像/数据/恢复路径；不能由纯单元替代。
T1_LIVE：单独阶段门和明确授权；不属于 S1 普通源码提交。
BOARD：本阶段无板端改动，不适用。

所有有价值的 test/simulation/E2E/T1 结果按仓库要求写入 docs/test-evidence/index.jsonl；PR comment 不作为唯一证据。文档-only 计划提交不伪造 EV 测试记录。CI 的 PASS、SKIPPED、DEFERRED、未触发分别记录，不能混为全量通过。

## 8. 开发、归档与安全规则

- GitHub 是团队共享的持久工作区；精确 commit/blob/tree 是远端源码和证据绑定。
- 远端只读 rebind、文档审查、PR 与 GitHub CI 不要求为此重新克隆 Mac 仓库。旧工作区保留且不做 reset、清理、删除或覆盖。
- 纯文档变更不需要 Python/Docker/固件编译；依仓库安全与文档 fast gate。
- 源码变更前识别本地 fast、GitHub fast/full、Docker/Linux、实机各层；适用本地环境可用时先跑 focused / gh-local fast，再推送。Docker/required checks 以 GitHub CI 或隔离 Linux 为准，T1/Board 另行授权。
- 每个开发边界遵循 AGENTS.md、development-artifact-archive-rules.md、greenhouse-github-development-efficiency skill；有本地或私有成果时分类、绑定、归档，不把未检查的本地状态描述为 clean。
- Draft PR 只运行 fast；需要 full 时按 skill 使用 Ready for review、CI_READY 或 ci-ready 标签；不要在每个探索提交上触发重型矩阵。
- 重要分支合并、main 合并、实机、部署和发布均保持各自授权边界；本计划不授予这些权限。
- 任何修复都应是最小差距修复，不因阶段编号新建重复引擎、重复状态机或一次性脚本。

## 9. 阶段退出条件

- 所有产品写入口均强制单组件批准迁移；历史入口不能旁路。
- 全局互斥覆盖现有账本；独立终态和自动恢复不撤销此前已提交事务。
- Manager、Broker、HA 的适用更新、失败、回滚、中断和兼容性回归闭环。
- 用户统一入口、只读状态、数据保护、USB 与实际影响验收符合 V1.4。
- 必要源码、运行包、manifest、CI、实验室和证据精确绑定。
- 既有 HA R8、pre-R9、BOTA-09.2 证据按各自精确候选和场景继承，不扩大 PASS 范围。
- 未授权或未取得的实机、断电、发布证据明确标记，不伪造 PASS。
- Current State / Index 与 master plan 当前任务对齐；无未归档关键成果。

## 10. 任务链修订记录

| Revision | 状态 | 变更 |
|---|---|---|
| 1.0-draft.3 | 历史草案 | 固定 V1.4、HA R8、BOTA-09.2、main/Broker/HA/MOTA 谱系及首轮源码差距 |
| 1.0 | 本版 | 将 GitHub 明确为远端持久工作区；本地旧工作区不再作为远端文档/CI 的前置条件；保留本地测试与工件归档规则；正式绑定 S1-01 当前任务 |

## 11. Current State / Handoff 绑定

MASTER_TASK_DOCUMENT=docs/development/N3W_T1_SINGLE_COMPONENT_OTA_V1_4_STAGE_EXECUTION_PLAN_20261130.md
MASTER_TASK_DOCUMENT_SHA=BOUND_BY_CURRENT_STATE_AND_INDEX
PLAN_SELF_BLOB_SHA_NOT_EMBEDDED=TRUE（避免文档自引用；精确 blob SHA 由 Current State / Index 绑定）
ACTIVE_STAGE_ID=S1
CURRENT_TASK_ID=S1-01
NEXT_TASK_ID=S1-02
TASK_CHAIN_STATUS=ALIGNED
TASK_CHAIN_MUTATION_ALLOWED=false

当前 S1-01 尚未退出：S1 integration candidate 与完整入口/包可达性审计未完成。只有完成 S1-01 的退出条件后才能进入 S1-02。
