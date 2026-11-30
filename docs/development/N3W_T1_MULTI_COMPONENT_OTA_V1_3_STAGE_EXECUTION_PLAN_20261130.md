# Stage S1 阶段执行计划（MOTA-01~MOTA-09）

PLAN_VERSION=1.1
PLAN_STATUS=APPROVED_PENDING_ARCHIVE_CLOSURE
TARGET_REPOSITORY=chrenguo-stack/HomeAssistant_Anti
BASE_BRANCH=feat/t1-broker-ota-v1-3-20261127
BASE_ARCHIVE_HEAD=bf98149da1c4d7cf997c87525fb76e7859825b15
BASE_PRODUCT_SOURCE_HEAD=dc64425087557fa3d6c3d9e099aa6ba9b8fa980b
TARGET_BRANCH=feat/t1-multi-component-ota-v1-3-20261128
TARGET_OBSERVED_HEAD=21ab7b7017a39d52c97ca7bf53c3b92b6d4742f2
TASK_CHAIN_MUTATION_ALLOWED=false
CURRENT_TASK=MOTA-01
NEXT_TASK=MOTA-02_AFTER_MOTA01_ARCHIVE_PASS

本计划修订 2026-11-28 的已归档原计划，保持九任务顺序及授权边界。详细设计权威为本次配套已批准 V1.1 修订稿 `N3W_T1_MULTI_COMPONENT_OTA_V1_3_ARCHITECTURE_AND_DESIGN_20261130.md`。[原计划固定链接](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/21ab7b7017a39d52c97ca7bf53c3b92b6d4742f2/docs/development/N3W_T1_MULTI_COMPONENT_OTA_V1_3_STAGE_EXECUTION_PLAN_20261128.md)。

## 1. 阶段范围与基线

目标：复用 Manager Generic V2、HA V1.3 与 Broker V1.3 原语，建立一个宿主整套事务；支持 Broker+Manager 本机介质路径和包含 HA 的绑定 U 盘路径，按实际影响验收、逆序恢复与统一 IPC。保留本机离线工作及单组件回归。不实施 S2 updater 自更新、S3 R9 产品 UI 验收、S4 正式发布。

最新 BOTA-09.2 仅为 scoped lab closure，471 pytest passed、2 skipped、1 deselected、9 unittest passed，remote CI deferred not pass；不得降格使用旧 425+/432+ 数字作为全量通过证据。HA pre-R9 源码已位于最新基线，但其物理跟进及跨谱系整合验证未闭环。继承已修复 HA/Broker 互斥、13 payload 打包、HA/Broker 两 OR 恢复触发与 startup 直接恢复/boot-starting 限定放行。范围与证据需分别冻结。

现目标分支与最新 Broker 分支分叉，落后 49 个提交，独有一个 docs-only 提交。按已批准方式保留两个历史，在目标开发分支进行非破坏性基线整合；不得直接强推或把旧源码用于开发。整合后必须核对最新 Broker HEAD 到候选设计树的差异仅为批准文档。若当前环境不能获取完整工作树或运行 `python3 tools/check_public_repository_safety.py`，不得宣称归档通过或跳过检查。此为 MOTA-01 尚未完成事项。

## 2. 完整任务链

MOTA-01 只读审计与设计 → MOTA-02 状态/互斥/容量与备份 → MOTA-03 协调与恢复 → MOTA-04 按影响验收与 IPC → MOTA-05 模拟与隔离集成 → MOTA-06 独立复核/完整候选 → MOTA-07 实机只读预检 → MOTA-08 分批实机验收 → MOTA-09 阶段收敛。

## 3. 任务节点与完成条件

### MOTA-01 — 最新基线只读审计、设计与计划

- 入口：BOTA-09.2 已限定范围闭环，用户授权仅只读和设计文档。
- 动作：固定源码/文档 HEAD、比较分支、阅读关键源码、修订既有设计和计划；核对分支整合授权，完整工作树检查及全仓安全扫描后将两份文档归档至目标分支。
- 出口：最新基线与设计分支对齐，源码 diff 相对最新 Broker 为零，安全扫描 PASS、文档固定链接与 SHA 可核对；用户已明确批准设计；基线整合、全仓扫描及新文档推送核验通过后才进入 ACTIVE。
- 停机：若归档未通过，禁止启动 MOTA-02；归档通过后按已批准计划进入 MOTA-02。

### MOTA-02 — 持久状态、互斥、容量与 Manager 恢复点

- 入口：MOTA-01 归档及方案批准；冻结执行基线。
- 动作：先 RED 后 GREEN；发布材料校验、运行合同变更 allowlist、五账本共享锁（保留 HA 可替换准备态）、Stack 唯一 accepted release/终态权威、每动作实际容量、Manager 双目录恢复日志；仅增加 systemd 第三个 OR 条件并配套入口变更规划，避免发布不可达单元。
- 出口：状态机非法转移、重复意图、坏账本、五文件互斥、锁竞态、同文件系统交换前后中断、容量不足、旧账本替换与既有回归通过。无 T1。

### MOTA-03 — 多组件协调器与恢复入口

- 入口：MOTA-02 PASS。
- 动作：按已批准组件组合执行 LOCAL_ONLY / USB_REQUIRED；第一次停服前恢复责任；按实际影响冻结恢复点及用户写入口；Broker 局部验收、共同 Services owner 启停、HA 前代释放前证据及实际删除核对、严格逆序恢复。三项启动守卫绑定活锁；保留 BOTA-09.2 startup/retry 分派及仅恢复入口 boot-starting 容许；完整 CLI/PYZ/打包可达性。未变化组件不换镜像。
- 出口：四种多组件组合的代表性成功/回滚、原盘暂缺恢复、任一组件已动后中断；无单组件提前 COMMITTED；完整前代验健才终态。无 T1。

### MOTA-04 — 按影响验收与 IPC

- 入口：MOTA-03 PASS。
- 动作：Q1/Q2/Q3 三值裁决，停服前冻结适用项与取证方法；自然收数优先，主动探针不误踢真实会话；沿用最新 HA/Broker 证据防护。新增 stack_status / submit_stack 受限协议；旧 HA response/1/2 字段、版本和安装语义兼容；附加观察失败不覆写核心；持久终态与拔盘状态独立。
- 出口：业务故障 vs 观察故障成对测试、合法静默/无历史、收数新鲜度、重启重试预算、版本回退协议、重复提交、拒绝任意路径设备/URL 等测试通过。无 T1。

### MOTA-05 — 中断模拟与 Docker 隔离集成

- 入口：MOTA-04 PASS。
- 动作：在首次停服前后、写入前后、HA 镜像删除前后、各目录交换与日志间、组件间、终态 fsync 前后注入失败；验证同 boot SIGKILL、模拟重启、缺盘与恢复、观察链路故障与业务故障、证书/配对/配置并发。测试前代恢复镜像、真实数据目录、真实 Docker 镜像删除、四种组合的按影响矩阵。保留 Broker-only startup 专项回归（无需 HA 账本、HA 终态共存及 systemd starting 限定）。
- 出口：适用模拟全部通过；真实 Docker 集成有环境证据；不能把 mock 或 skip 当作 Docker PASS。无 T1。

### MOTA-06 — 本地完整等价 CI、复核与确定性候选

- 入口：MOTA-05 PASS，未归档重要结果为零。
- 动作：全量适用 tools/Manager 测试、完整安全扫描、systemd-analyze verify、真实 Docker 集成；独立审查提交事实源、数据恢复、互斥与特权入口、模块可达性；两次确定性打包及 manifest 核对，绑定 exact source SHA 与候选。当前本地 Mac/Colima 环境以最新证据为准，不复用过时 macOS 12/无 Docker 假设；远端 CI 与未执行外部测试列为未验证债务，按明确授权限定范围处理，不能自行降门槛。
- 出口：已批准范围的完整证据闭合，所有失败明确关闭、未通过项不伪装成 PASS；候选精确绑定，归档完成。若存在阻断相关发布路径的欠缺则停机，不进入实机。
- 硬停止：MOTA-07 必须另获只读访问授权。

### MOTA-07 — 备用 T1 只读预检

- 入口：MOTA-06 对应范围 PASS，独立只读授权。
- 动作：只读重新采样上次 BOTA-09.2 实机基线、三组件镜像和合同、账本终态、13 payload 及候选新增项、运行服务、原盘与本机实际容量、备份所需空间；冻结组合及安装、回滚材料。不能使用会导致 MQTT 踢线等副作用的探针冒充只读。
- 出口：真实基线匹配、候选与介质准入成立，归档 exact 证据。
- 硬停止：只读 PASS 不构成写入、故障注入或重启授权。

### MOTA-08 — 分批实机验收

- 入口：MOTA-07 PASS，用户按批明确授权；每批重要证据归档后才能推进。
- Batch 1：Broker+Manager 本机路径，正常整套提交、端到端业务与数据、无 U 盘依赖。
- Batch 2：前项切换、末项故障、逆序回滚、数据金丝雀消除、容量不足前后安全恢复。
- Batch 3：首次停服/组件边界/恢复发布等代表性 SIGKILL 与真实 reboot；startup 直接恢复和既有 retry 保护，终态重启不重放。
- Batch 4：经独立授权的 HA 组合，绑定 USB、实际释放旧镜像再测容、缺原盘提示与原盘恢复、前两项已动后的 HA 失败全回滚、代表性正常整套提交。若准备向用户开放其他 HA 组合，需以真实依赖与数据差异确定代表性覆盖及额外组合验收。
- 出口：每个已验收组合明确证据范围，完整栈回到健康状态，终态与收尾核对。未执行 Batch 4 时仅可申报 Broker+Manager scoped lab closure，不得声称全部组合产品可用。主 T1 与生产不在范围。

### MOTA-09 — 独立追溯审计和阶段关闭

- 入口：MOTA-08 已授权范围 PASS，重要结果全部归档。
- 动作：核对源码、候选、实机事务、回归保护及历史 BOTA/HA 证据；更新当前分支 N3W_CURRENT_STATE 和计划，写明组合级范围、剩余债务及 S2 交接。
- 出口：与实际证据相符的 CLOSED_PASS 或 CLOSED_PASS_SCOPED_LAB；未验收组合不得发布，S2/S3/S4 不自动启动。禁止用局部通过掩盖缺少的全链验收。

## 4. 阶段统一完成条件

一笔事务仅一个提交权威；失败必须先恢复完整前代健康；真实容量、数据恢复、用户修改保护与 USB 独立收尾成立；单组件回归零新增失败；恢复观察解耦、启动保护、终态不可重放；每一组合有对应证据或明确限制；实际测试、候选 SHA、实机及归档完全绑定。全量产品发布尚需 S2/S3/S4 与相应独立授权。

## 5. 变更记录及当前状态

| 版本 | 变更 | 状态 |
|---|---|---|
| 1.0 / 2026-11-28 | 初稿两文件已提交目标分支 | 历史草案，未包含最新修复 |
| 1.1 / 2026-11-30 | 更新 BOTA-09.2 与 HA pre-R9 基线；删除已修复缺口，补充恢复、写入保护、提交权威、协议及验收范围约束 | 用户已批准；归档执行结果以固定提交和安全扫描证据为准 |

CURRENT_TASK=MOTA-01_ARCHIVE_CLOSURE
BASE_REBIND=VERIFY_MERGE_TREE_AND_PARENTS
PUBLIC_REPOSITORY_SAFETY=REQUIRED_BEFORE_PUSH
DOCS_PUSH=VERIFY_EXACT_REMOTE_HEAD
PRODUCT_SOURCE_MUTATION=false
T1_ACCESS=false
T1_MUTATION=false
WORKFLOW_DISPATCH=false
MERGE=false
MOTA02_AUTHORIZED=AFTER_MOTA01_ARCHIVE_PASS

V1.1 已获用户批准。以归档提交父链、相对最新 Broker 的仅文档差异、全仓安全扫描和远端 HEAD 核对作为 MOTA-01 完成证据，全部满足后进入 MOTA-02。
