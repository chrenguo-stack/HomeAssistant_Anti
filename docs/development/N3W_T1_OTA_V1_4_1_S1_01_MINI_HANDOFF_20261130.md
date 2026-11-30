# N3-W T1 Core Stack OTA V1.4.1 — S1-01 mini handoff

MINI_HANDOFF_TEMPLATE_VERSION=1.2

日期：2026-11-30
仓库：chrenguo-stack/HomeAssistant_Anti
当前状态：S1-01 文档与源码基线已归档，等待本次新提交的 fast CI 终态；本 handoff 不把旧 PR #12 pending CI 当作通过。

## 1. 当前任务与停点

~~~text
HANDOFF_ID=N3W_T1_OTA_V1_4_1_S1_01_HANDOFF_20261130
HANDOFF_STATUS=READY_FOR_FINAL_FAST_CI
CURRENT_TASK=S1-01
NEXT_TASK=S1-01
S1_01_STATUS=IN_PROGRESS_DOCUMENTS_ARCHIVED_AWAITING_FAST_CI
S1_02_STATUS=NOT_STARTED
TASK_CHAIN_MUTATION_ALLOWED=false
TEAM_SHARED_WORKSPACE=GITHUB
PRODUCT_SOURCE_MUTATION_THIS_TURN=false
T1_ACCESS=false
T1_MUTATION=false
BOARD_ACCESS=false
MERGE=false
RELEASE=false
TEST_EVIDENCE_IDS=EV-20261130-001,EV-20261130-002
NEW_TEST_EVIDENCE_IDS=NONE_REQUIRED(document-only baseline convergence; no product tests or live execution)
~~~

本轮只完成 GitHub 远端只读复核和候选分支文档归档；没有修改产品源码、产品测试或 CI workflow，没有访问 T1、板卡、USB、Docker 运行环境或生产服务。

## 2. GitHub 续接入口与精确绑定

- 唯一实施分支：[PR #12](https://github.com/chrenguo-stack/HomeAssistant_Anti/pull/12)，branch integrate/n3w-t1-ota-v1-4-s1-clean-successor-20261130。保留历史分支名，不另建平行实施分支；PR 保持 Draft / Open。
- 本轮文档提交前候选 head：a93987d29254470770949f13c435382611190f48。
- S1 执行源码 commit/tree：a93987d29254470770949f13c435382611190f48 / 7eafb4196b783b1aed9aae6db2707230f00e4560。
- 中间候选：f4c8baa21a1432b7bd964ed320240edf6e55596a / tree abc6848e38c34901ebd4339e4d2c7d1514b4df91；不是活动实施分支。
- V1.4.1 架构：commit efd9865e34d16a748b079d99735e72054912a9e0，blob 88d1443ca95384d5277a8491c5c7d81af6e94e34；branch docs/n3w-t1-ota-v1-4-1-20261130。
- 三组件审计：commit dacd9adad33a1f150b0caa2816af1e07a204d509，blob 8ec8e2b427ac4f4f34fd5429e22e2969d2af0fe5。
- 独立复核：commit 1c872e0794f7af65420d79477da090c7af61271c，blob a534983613641f393f2d1d312fa07ff7ff2fc574。
- S1 主计划：docs/development/N3W_T1_SINGLE_COMPONENT_OTA_V1_4_S1_STAGE_EXECUTION_PLAN_20261130.md，正文版本 1.1，blob 57fa89386488b9661b3274986499640c4019f513。
- 新 handoff：docs/development/N3W_T1_OTA_V1_4_1_S1_01_MINI_HANDOFF_20261130.md。

## 3. 源码树与证据范围

### HA R8
- 归档 commit 676985216d6b653ff790d9f1109d0bc48ef15bf2 / tree 7be2298d67b0c273ad035789fb8b2a1cd0f99814。
- 产品源码 commit 8bf8a94c071a0db2f6f9f2c12d2f5100b3dadd85 / tree a931dac178c89bab11d5aed12b53035d2e0dba4e。
- 两棵树差异 8 个 blob 路径，其中 2 个非 docs：R8V13-13 executor 测试和 KF159 PYZ 执行包。归档不是产品源码 head。
- R8/A2 历史证据：HA updater 408 passed、1 skipped；Manager/HA 控制面 35 passed；recovery PYZ SHA256 a9339b217b72d537d5895cc90c06fe0a8fe6f40476abf790ae5e174cbe1c8e15。35 项是 host Manager/IPC 测试，不是 Generic V2 Manager 自身升级闭环。

### Broker BOTA-09.2
- 归档 commit bf98149da1c4d7cf997c87525fb76e7859825b15 / tree 135cc7536c8703c07e7bd23275550f863019d93f。
- 产品源码 commit dc64425087557fa3d6c3d9e099aa6ba9b8fa980b / tree d0edfce345776dcf28a5a15645790fd9ee5b30d7。
- 两棵树差异 6 个 docs blob，产品源码一致。
- 固定回归：471 passed、2 skipped、1 deselected，9 unittest passed；PYZ SHA256 b314e96c91742e3524ed5fe322722bab0014ef0fdbbc691fb1287c81ecd42733；manifest SHA256 5617fdc1cf4a9ee7d14968b07a82a0a86da8dce686e16398e2120407d5d99801。
- 证据仅为备用 T1 scoped lab acceptance CLOSED_PASS_SCOPED_LAB；远端 Broker workflow 仍 DEFERRED_NOT_PASS。

### Manager Generic V2 / build binding
- 产品入口包含 tools/n3w_t1_core_updater.py、v2.py、v2_common.py、v2_state.py、host.py 及 Broker engine/acceptance/backup/state。
- KF-144 manifest manager-1cae18039eee-kf144.json：IMAGE_ONLY_V1；target image local/greenhouse-manager:fresh-1cae18039eee；predecessor local/greenhouse-manager:fresh-44e7d7472714；target tar SHA256 bbce0ee5c399b2fbc315dcf34affb6391f54864144faba4f9efb983b160c8734。
- 精确上游工件：HomeAssistant run 45173188918、artifact 14818431290、digest 06baebb16e78f2d919e87cf4fd8bfadae43a59b78970151262fc4ef2d6edc4d4；只读确认存在且未过期。
- compatibility review canonical SHA256 5046d2e180db6a0c620cfc91a58577d80a9fac2199b7155ff20015ca61caae03；声明无数据库/配置迁移、peer/persistent schema compatible、rollback compatible。
- KF-144 package job 生成 Manager-only package 和 t1-core-updater.pyz；模块闭包包含四个 Broker 模块。另一个旧 exact-manager-slice job 使用 manager-5b32、run 41826182757、artifact 13319777217，不可与 KF-144 混淆。
- source job 运行 py_compile、legacy/A2、HA USB R1/R2、动态容量、current authority、fresh bootstrap 测试；pre-U1 V2 simulation 另运行 test_n3w_t1_core_updater_u1_pre_u1_simulation.py。历史 35 passed 不证明 Generic V2 完整升级闭环。

### HA target binding
- manifest 绑定 image local/n3w-homeassistant:2026.10.4-5881590f、archive SHA256 eba1da958fc9c759c30d1cb34445c364e895bcd8d5e6c0d8392ab6849ece9973。
- 上游 run 41976542377、artifact 13391983948、digest df95749cec1e48796d2cf3241d19739601fe7be78c48638284d10eec786e4fd2；只读确认存在且未过期。
- target-binding workflow 验证 artifact identity、target/compatibility/portable identity、Docker image-ID release semantics，构建 ha-recovery.pyz 并归档 manifest；受影响测试含 HA target-binding 和 CI contract tests。

### PR #12 tree comparison
- HA source → Broker source：63 个 blob 差异，37 个非 docs，包含 Broker 新增实现、systemd/manifest/测试/执行包，以及共享 updater、HA recovery、monitoring/data evidence 和 host 整合。
- Broker source → PR #12 candidate：31 个 blob 差异，10 个非 docs，全部为治理、安全、证据工具及 CI workflow；未发现未分类产品 updater/runtime drift。
- 中间候选 → PR #12 candidate：只有 Manager A-to-B 与 HA target-binding 两个 workflow blob 变化，产品源码未变化。

## 4. CI 与证据债务

PR #13 handoff 记录 PR #12 exact old head a93987d 的最后观察为 23 success、4 pending、4 skipped、0 failure，时间 2026-11-30T09:01:27Z。该 SHA 已达到三次主动检查上限，本轮没有再次轮询。

S1 相关 pending：
- Manager A-to-B package workflow：run 46380756644
- HA 2026.10.4 target-binding workflow：run 46380757135

其他 pending：C-07 node retirement、M2 node-auth board lab，不属于 S1 OTA 产品验证。

根因记录：
- EV-20261130-001：Manager/HA workflow 上游 artifact API 曾查询错误仓库。
- EV-20261130-002：Manager PYZ 初始漏打包四个 Broker 模块。
- 失败包 artifact 15358087395 / SHA256 bff699642d09961f5c756857dae8659df1cd82a00eadb949c82a0b2b9c9e805a，以及 15358137661 / SHA256 0bb8dbf0277702bddf448beb711709cdbc93d46cd8fc385c6f95270ea90f38b5，禁止复用。
- 后续 workflow 已修正上游仓库和模块闭包；但旧 head 两个产品 workflow 仍 pending。S1-02 首个相关源码提交必须在新 head 重新触发并取得终态 PASS。文档 CI 不替代产品 package CI。

## 5. V1.4.1 后续验收条件

- Broker PREPARE_REJECTED 与 accepted INSTALL failure 分离；准备拒绝不创建已接受安装事务、不停服务、不消费 INSTALL 授权。
- 旧版恢复后的健康补验跨进程重启持续；无累计总次数和固定时限；等待时不重复停服、恢复、目录切换或重放授权。
- 健康探针优先使用自然正式消息；必要探针必须隔离身份/通道，不驱逐正式 MQTT client、不写 retained、不污染 HA Recorder/历史曲线。
- INSTALL 离线重核本地签名材料、组件/组合身份、前代/peer、兼容性、执行器、授权、恢复点和容量；材料齐全且通过时允许离线安装，不通过时停服前拒绝。
- COMMITTED 事务不可回滚；进程退出、状态查询失败或 UI 断连不能降级为可回滚。
- A 成功后 B 失败，只回滚 B；保留 A 已提交版本和 A 成功后产生的新数据。

## 6. MOTA 与授权边界

MOTA 保持 STOPPED_HISTORICAL_ONLY。f553c174a43f032bed00396e113a0598dc572cc8 相对 Broker archive 仅有四份 MOTA 设计/计划文档差异，无可执行协调器；保留历史，不恢复实现。

本轮没有产品源码、测试或 workflow 修改，没有 main 合并、T1/板卡/USB/Docker 访问、生产服务变更、部署或发布。S1-02 仍未开始；本 handoff 仅恢复 GitHub 文档归档和 CI 检查，不授予其他权限。

## 7. S1-02 准确启动条件

1. 先读取本 handoff、Current State、State Index 和 S1 主计划。
2. 重新读取 PR #12 当前 head；确认仍是唯一实施分支且无未审阅的新提交。
3. 从 PR #12 最新 head 开始 S1-02；产品源码初始谱系精确为 a93987d / 7eafb419。
4. 首个涉及 updater/target/package 的源码提交必须触发 Manager A-to-B 与 HA target-binding 两个 workflow；旧 head pending 不可当作 PASS，失败 package artifact 不可复用。
5. 按 S1-02 实施单组件签名准入、PREPARE/INSTALL 本地双重重核和旧写入口收敛。INSTALL 所需可信材料全部本地存在且重核通过时允许离线开始；缺失或不匹配时停服前拒绝。
6. 不执行 S1-03 及后续任务，除非后续授权明确扩展。

~~~text
FRESH_REBIND_REQUIRED=true
MASTER_TASK_DOCUMENT=docs/development/N3W_T1_SINGLE_COMPONENT_OTA_V1_4_S1_STAGE_EXECUTION_PLAN_20261130.md
MASTER_TASK_DOCUMENT_SHA=57fa89386488b9661b3274986499640c4019f513
ARCHITECTURE_HEAD=efd9865e34d16a748b079d99735e72054912a9e0
IMPLEMENTATION_BRANCH=integrate/n3w-t1-ota-v1-4-s1-clean-successor-20261130
EXECUTION_SOURCE_COMMIT=a93987d29254470770949f13c435382611190f48
EXECUTION_SOURCE_TREE=7eafb4196b783b1aed9aae6db2707230f00e4560
CURRENT_TASK=S1-01
NEXT_TASK=S1-01
S1_01_STATUS=IN_PROGRESS_DOCUMENTS_ARCHIVED_AWAITING_FAST_CI
S1_02_STATUS=NOT_STARTED
MOTA_EXECUTION=STOPPED_HISTORICAL_ONLY
T1_ACCESS=false
T1_MUTATION=false
BOARD_ACCESS=false
MERGE=false
RELEASE=false
~~~

