# Antigravity 首次阅读顺序与只读理解验收

ARCHIVE_DATE=2026-11-26
TARGET_REPOSITORY=chrenguo-stack/HomeAssistant_Anti
SOURCE_REPOSITORY=chrenguo-stack/HomeAssistant
SOURCE_MAIN_AT_REVIEW=bf78ed80ac9586c702c045d953205c1a7082f627
TARGET_MAIN_AT_REVIEW=bf78ed80ac9586c702c045d953205c1a7082f627
EVIDENCE_ARCHIVE_BRANCH=docs/antigravity-pr-comment-evidence-20261126
EVIDENCE_ARCHIVE_HEAD=f821d1e5990fbcf026c841f3033ccc3e49956f19
EVIDENCE_ARCHIVE_PR=1
EVIDENCE_ARCHIVE_PR_STATE=OPEN_DRAFT_UNMERGED
REVIEW_MODE=READ_ONLY
SOURCE_REPOSITORY_MUTATION=false
TARGET_PRODUCT_SOURCE_MUTATION=false
TEST_EXECUTION=false
WORKFLOW_DISPATCH=false
T1_ACCESS=false
T1_MUTATION=false
USB_ACCESS=false
DOCKER_MUTATION=false
SERVICE_RESTART=false
BOARD_ACCESS=false
MERGE=false
RELEASE=false

## 1. 用途与当前读取位置

本文是 Antigravity 接手 HomeAssistant_Anti 时的首次阅读与理解验收说明，不是产品架构文件、开发任务授权或新的阶段计划。

本次核对时，原始仓库与目标仓库的 main 均指向：

`bf78ed80ac9586c702c045d953205c1a7082f627`

证据归档位于目标仓库分支 `docs/antigravity-pr-comment-evidence-20261126`，对应 Draft PR #1，尚未合并。因此：
- 阅读本次归档时，应明确检出或直接浏览该证据分支/PR head。
- 目标仓库 main 当前尚不包含这批归档文件。
- 不得把 PR head 当成 main，也不得因为 PR 可合并就自行合并。
- 原始仓库只作为历史 PR 评论和来源证据的只读参照；后续目标开发仓库是 HomeAssistant_Anti。

## 2. 必须遵循的权威阅读顺序

先读当前权威，再读历史材料。不要先从旧 PR、旧交接或搜索结果推断当前设计。

1. `docs/development/N3W_PROJECT_WORKING_CONTEXT.md`
   - 获取长期产品边界、稳定工程规则和当前 OTA 架构入口。
2. `docs/development/N3W_CURRENT_STATE.md`
   - 获取当前状态、当前架构权威、实现对齐情况和唯一下一门。
3. `docs/development/N3W_CURRENT_STATE_INDEX.md`
   - 先读最顶部的最新权威索引，再按需要进入历史快照；旧日期内容不能覆盖顶部新状态。
4. `docs/development/KNOWN_FAILURES_AND_REGRESSION_GUARDS.md`
   - 核对已知故障、根因、修复状态和必须保留的回归防护。
5. `docs/development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.2_20261119.md`
   - 当前 T1 Core Stack OTA 产品架构与验收权威。重点阅读第 1、3、5、6、9、10、11 节及附录 A。
6. `docs/development/STAGE_EXECUTION_PLAN_STANDARD.md` 与 `docs/development/templates/STAGE_EXECUTION_PLAN_TEMPLATE.md`
   - 理解长期计划、当前状态和交接的权威关系。
7. `docs/development/ANTIGRAVITY_PR_COMMENT_EVIDENCE_INDEX_20261126.md`
   - 再读其链接的 OTA/Broker、Pairing/Manager/Wireless、F4/F5/Legacy 三份专题证据。
8. 仅在某条证据影响当前判断时，沿专题文档中的精确链接返回原始 HomeAssistant PR 评论，并重新核对该 PR、source head、评论时间及适用范围。

若上述文件相互矛盾，先报告冲突，不要自行挑选方便的结论。产品行为以当前适用的架构/ADR 为准；当前坐标以 N3W_CURRENT_STATE.md 和最新权威索引为准；历史评论只能证明其时间点的事实。

## 3. 当前 OTA 权威快照

以下是本次仓库读取确认的当前状态，不代表已完成实现：

```text
OTA_ARCHITECTURE=V1.2
ARCHITECTURE_STATUS=PRODUCT_ARCHITECTURE_AUTHORITY
IMPLEMENTATION_STATUS=NOT_YET_ALIGNED
LIVE_RUNTIME_ALIGNED_TO_V1_2=false
NEXT_ONE_GATE=N3W_T1_OTA_V1_2_PRE_ALIGNMENT_REPOSITORY_CONVERGENCE
AUTO_EXECUTE_NEXT_GATE=false

ACTIVE_STAGE_EXECUTION_PLAN=UNBOUND
TASK_CHAIN_STATUS=FRAMEWORK_READY_TASKS_PENDING
```

V1.2 的产品终态只有：
- `SUCCESS`：新版通过健康验收并完成持久提交；
- `FAILURE`：本次升级未满足提交条件，且系统已自动恢复到升级前健康版本。

`RECOVERING`、`WAITING_FOR_MEDIA` 等是过程状态，不是第三种最终结果。恢复责任属于主机；状态接口、checker、Manager、HA 页面或 UI 不得阻断已成立的安全恢复责任。

PR #807、#809、#810、#811 在当前状态文件中被列为待后续分类的旧 OTA Draft。旧 PR 的实现、实机记录和历史授权不自动成为 V1.2 的当前实现或授权。

## 4. 历史证据归档的正确解释

证据归档是补充资料，不是 GitHub 评论数据库的完整镜像。

已记录的盘点快照：
- 原始 PR：795；
- 有普通 PR Conversation 评论的 PR：330；
- 普通 Conversation 评论：2,742；
- 归档索引声明已核验的精确评论锚点：70。

统计口径只覆盖普通 PR Conversation comments；不等同于 inline review comments、review submissions、Actions 日志或 Actions artifacts 的完整统计。70 个锚点是精选证据，不代表 2,742 条评论均已逐条人工语义审查。

使用每条证据时必须保留：
- 原始 PR 和精确评论链接；
- 评论对应的 source head/提交或可识别的时间点；
- workflow run、测试范围、测试数量及 pending/skipped/failed 分类；
- 测试类型：单元、模拟、集成、E2E、实板、T1 实机或生产验收；
- PASS、FAIL、STOP、PENDING、CLOSED 等状态的原始语义；
- 授权是否 granted、claimed、consumed，以及是否允许 replay；
- artifact ID、大小、SHA256 和其是否为真实部署工件；
- 后续是否 superseded、merged、closed-unmerged 或仍为 draft。

不能把：
- CI PASS 写成真实 T1/实板 PASS；
- 模拟 E2E PASS 写成现场验收 PASS；
- 子阶段 PASS 写成整个阶段 PASS；
- 只读预检 PASS 写成破坏性执行授权；
- PR merged 写成真实生产升级成功；
- 历史授权写成当前授权；
- cancelled、skipped 或 pending 误记为测试失败或成功。

归档中的历史状态只服务于追溯。涉及当前开发前，必须重新读取目标 main、相关 PR 当前状态和最新适用证据。

## 5. 本次只读理解任务

请只阅读、比对和形成报告，不修改仓库。

必须完成：

1. 确认仓库为 `chrenguo-stack/HomeAssistant_Anti`，记录当前检出的 branch、HEAD、main HEAD 和工作区状态。
2. 按第 2 节阅读权威文件，给出当前产品目标、当前 OTA 架构版本、实现对齐状态和唯一下一门。
3. 解释 V1.2 四阶段事务模型、恢复责任归属、唯一终态，以及现场验收与实验室发布验收的区别。
4. 对照 V1.2 附录 A，列出 R1–R10 的顺序和各阶段完成条件；不得自行增加、删除或重排任务。
5. 对 PR #807、#809、#810、#811 做只读现状核对，并按 V1.2 R1 的语义提出初步分类：`KEEP`、`ADAPT`、`ARCHIVE_ONLY` 或 `DROP`。每项必须给出源码/测试/历史证据依据；证据不足时标记 `UNRESOLVED`，不要猜测。
6. 阅读本次四份评论证据档案，概括各专题覆盖范围、最重要的失败教训和当前不可继承的历史授权/执行状态。
7. 识别证据档案尚未覆盖或仅有索引、仍需返回原始 PR 的高风险事项。不要为了追求评论数量而机械复制普通讨论。
8. 检查当前文档之间是否存在真实冲突、过期状态或无法追溯的结论；每个问题给出文件路径、章节/行范围和原始依据。

## 6. 报告格式与完成标准

报告至少包含：

```text
REPOSITORY=
CHECKED_OUT_BRANCH=
CHECKED_OUT_HEAD=
TARGET_MAIN_HEAD=
WORKTREE_STATE=

PRODUCT_GOAL=
CURRENT_OTA_ARCHITECTURE=
IMPLEMENTATION_ALIGNMENT=
CURRENT_NEXT_GATE=
ACTIVE_STAGE_EXECUTION_PLAN=

V1_2_FOUR_PHASE_MODEL=
RECOVERY_OWNER=
FINAL_OUTCOMES=
LAB_RELEASE_ACCEPTANCE_VS_CUSTOMER_DEVICE_ACCEPTANCE=

PR807_CLASSIFICATION=
PR809_CLASSIFICATION=
PR810_CLASSIFICATION=
PR811_CLASSIFICATION=

EVIDENCE_ARCHIVE_SCOPE=
HISTORICAL_FAILURE_LESSONS=
HISTORICAL_AUTHORIZATION_NOT_INHERITED=
EVIDENCE_GAPS=
DOCUMENT_CONFLICTS=
UNRESOLVED_ITEMS=

SOURCE_MUTATION=false
TEST_EXECUTION=false
WORKFLOW_DISPATCH=false
T1_ACCESS=false
BOARD_ACCESS=false
MERGE=false
RELEASE=false
```

报告必须区分已直接读取的事实、历史评论陈述、推断和未验证事项；重要判断附文件路径、提交 SHA 或原始 PR 评论链接。

完成条件：报告能够让新的工程人员准确回答“产品要实现什么、当前权威是什么、当前还没有实现什么、下一门是什么、哪些历史证据可以复用、哪些不能继承、哪些操作明确不允许”，且不需要修改任何文件。

## 7. 明确禁止事项

本只读任务不授权：
- 修改源码、测试、工作流、架构文件或运行配置；
- 创建提交、分支、PR，或修改/关闭/合并现有 PR；
- 触发、重跑或取消 GitHub Actions；
- 连接 T1、USB、Docker、服务或开发板；
- 烧录、部署、升级、回滚、重启或修改生产环境；
- 复用任何历史一次性授权；
- 将“理解报告完成”描述为 OTA 实现、CI、实机验收或迁移合并完成。

如发现需要源码修复或架构决策，列出证据和影响，停止在报告中，不擅自实施。

---

结论：先完成只读工程理解，再由项目负责人决定是否进入 V1.2 的下一门。本文本身不启动该门，也不授予任何开发、实机或合并权限。
