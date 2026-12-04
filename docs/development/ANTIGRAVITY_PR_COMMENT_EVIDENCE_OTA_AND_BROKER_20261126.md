# Antigravity PR 评论证据：Home Assistant OTA、KF-147 与 Broker OTA

ARCHIVE_DATE=2026-11-26
SOURCE_REPOSITORY=chrenguo-stack/HomeAssistant
EVIDENCE_KIND=PR_CONVERSATION_SUPPLEMENT
SOURCE_REPOSITORY_MUTATION=false
T1_ACCESS=false
T1_MUTATION=false
USB_MUTATION=false
DOCKER_MUTATION=false
SERVICE_MUTATION=false
BOARD_ACCESS=false
MERGE=false

本文件整理 Home Assistant OTA 和 Broker OTA 相关 PR 评论中的关键测试、CI、实机 STOP、故障修复和构建产物证据。每个状态仅绑定其评论时间和对应 source head。

## 1. Home Assistant R8 predecessor preparation — PR #824

原始线程：[PR #824](https://github.com/chrenguo-stack/HomeAssistant/pull/824)

本次读取时：
- OPEN / DRAFT / UNMERGED
- head branch：review/t1-ota-r8-existing-tx-predecessor-prep-20261123
- API 返回 head：939b06f8b8e6779b0d4b6369a47c09a153990b2e
- base branch：review/t1-ota-r8-spare-preflight-20261122
- 普通 Conversation comments：207

### 1.1 2026-11-26 U4 Pin Refresh import repair

原始评论：[issuecomment-7181487669](https://github.com/chrenguo-stack/HomeAssistant/pull/824#issuecomment-7181487669)

评论记录：
- T1 R8 spare preflight CI run 45740740218：SUCCESS。
- focused tests：199 passed。
- product recovery execution paths：25 passed，74 deselected。
- Public repository safety CI run 45740740228：SUCCESS。
- 评论称 latest source head 上所有 applicable workflows 均已完成 SUCCESS。
- Physical Attempt 01 在导入 n3w_t1_core_updater_ha_ipc 时触发 ModuleNotFoundError。
- STOP 发生在 Release Pin atomic write 之前，也在 INSTALL intent submission 之前。
- 因此该次尝试没有刷新 Release Pin，没有提交 INSTALL intent，也没有签发 install authority。

独立故障记录：[issuecomment-7179984530](https://github.com/chrenguo-stack/HomeAssistant/pull/824#issuecomment-7179984530)

解释边界：
- source CI 通过与真实执行器入口失败可以同时成立。
- 本次 STOP 证明执行入口导入依赖仍有问题，不代表 T1 或 USB 数据已被修改。
- 不能把 199 个 focused tests 或 25 个 recovery-path tests 当成真实安装成功。

### 1.2 CI cancellation 不等于测试失败

原始评论：[issuecomment-7091407152](https://github.com/chrenguo-stack/HomeAssistant/pull/824#issuecomment-7091407152)

评论分析了两个中间 head 的 cancelled workflow，原因是 PR workflow 使用 PR-scoped concurrency 和 cancel-in-progress。后续同名 workflow 在稳定 docs head 上重新运行并 SUCCESS。

若同一 PR 新提交触发并取消旧 workflow，应区分 intentional cancellation、测试失败和业务失败；不能把取消本身计入产品回归失败。

## 2. KF-147 mandatory-USB recovery chain

### 2.1 R7A prepare source — PR #800

原始线程：[PR #800](https://github.com/chrenguo-stack/HomeAssistant/pull/800)

本次读取时：
- OPEN / DRAFT / UNMERGED
- head：4e8234670b41fc76c98846581f14534e813bbae3
- 普通 Conversation comments：246

Source/CI 证据：[issuecomment-6768572982](https://github.com/chrenguo-stack/HomeAssistant/pull/800#issuecomment-6768572982)

- exact-head HA target-binding source tests：266 passed。
- fast source/exact closure、public repository safety、Core Stack authority、Manager A-to-B 和 HA target binding 等关键 CI 均记录为 SUCCESS。
- 新只读执行器完成编译并被测试调用。

真实 T1 只读基线：[issuecomment-6769212303](https://github.com/chrenguo-stack/HomeAssistant/pull/800#issuecomment-6769212303)

- EXECUTION_RESULT=PASS。
- READ_ONLY=true。
- remote write、service restart、Docker mutation、host source mutation、USB mutation 均为 false。
- U1 transaction 仍为 ACTIVE，USB confirmation required=true，consumed=false。
- Manager、Home Assistant、Broker 均运行，restart_count=0。

解释边界：该记录是 U1 准备状态的只读实机证据，不是 USB 确认或破坏性升级已执行。

### 2.2 KF-147 fresh USB binding repair — PR #804

原始线程：[PR #804](https://github.com/chrenguo-stack/HomeAssistant/pull/804)

本次读取时 OPEN / DRAFT / UNMERGED，head 为 bae46443ef34e34cc709a1af0de3599a739e806b。

CI 证据：[issuecomment-6769499884](https://github.com/chrenguo-stack/HomeAssistant/pull/804#issuecomment-6769499884)

- target-binding CI source SUCCESS。
- exact source tests：266 passed。
- read-only binding repair CI：CLOSED_PASS。

T1 只读证据：[issuecomment-6769597936](https://github.com/chrenguo-stack/HomeAssistant/pull/804#issuecomment-6769597936)

- fresh T1 baseline：PASS。
- no remote write、service restart、Docker mutation、host source mutation 或 USB mutation。
- 不代表 destructive execution ready。

### 2.3 KF-147 U1-to-U4 destructive attempt — PR #805

原始线程：[PR #805](https://github.com/chrenguo-stack/HomeAssistant/pull/805)

本次读取时 OPEN / DRAFT / UNMERGED，head 为 ff6370c3b9e46e1ddf20409915e1b10dabb6e286。

精确 CI closure：[issuecomment-6770387149](https://github.com/chrenguo-stack/HomeAssistant/pull/805#issuecomment-6770387149)

- source CI、exact binding CI、all workflows 均 SUCCESS。
- 当时 destructive execution ready=true。
- authorization granted=true，claimed=false，consumed=false。

真实执行 STOP：[issuecomment-6770510129](https://github.com/chrenguo-stack/HomeAssistant/pull/805#issuecomment-6770510129)

- STATUS=STOP，RC=2。
- authorization claimed=true、consumed=true。
- replay permitted=false。
- USB mutation possible=true。
- U4_READY=false。
- manual recovery required=true。
- first failed operation：prepare_worker_error / ha_usb_prepare_worker_inactive。

解释边界：
- CI PASS 不代表 destructive operation 成功。
- 授权已消费，不得重放。
- 此 STOP 必须与后续只读取证一起理解，不能改写为升级 PASS。

### 2.4 KF-147 post-STOP forensic — PR #806

原始线程：[PR #806](https://github.com/chrenguo-stack/HomeAssistant/pull/806)

本次读取时 OPEN / DRAFT / UNMERGED，head 为 ab277001dc9b31dcccb4d36b1507cec5f26d5a1d。

只读取证门 CI：[issuecomment-6770664720](https://github.com/chrenguo-stack/HomeAssistant/pull/806#issuecomment-6770664720)

- source CI、exact binding CI：SUCCESS。
- source tests：283 passed。
- 只读 forensic gate：CLOSED_PASS。
- USB mutation、service restart、Docker mutation、authorization replay 均为 false。

真实 T1 forensic：[issuecomment-6770795558](https://github.com/chrenguo-stack/HomeAssistant/pull/806#issuecomment-6770795558)

- FORENSIC_STATUS=PASS。
- DURABLE_STATE=DURABLE_U3。
- transaction status=ACTIVE。
- phase=U3_TARGET_DOWNLOADING_VERIFYING。
- USB capacity verified=true。
- target artifact verified=false。
- same authorization replay permitted=false。

解释边界：只读 forensic 成功证明了 STOP 后的持久状态；不代表目标 artifact 已验证或 U4 已完成。

### 2.5 KF-147 U3/U4 recovery and later U9+ completion oracle — PR #807

原始线程：[PR #807](https://github.com/chrenguo-stack/HomeAssistant/pull/807)

本次读取时：
- OPEN / DRAFT / UNMERGED
- head：7811b6bc2fc3cdc5b1cecb45549cb81b6d80784c
- 普通 Conversation comments：548

2026-11-20 状态归档：[issuecomment-7031426560](https://github.com/chrenguo-stack/HomeAssistant/pull/807#issuecomment-7031426560)

评论记录：
- source CI：22 SUCCESS、0 FAILURE、0 PENDING。
- Phase A durable automatic rollback：PASS。
- Phase A business recovery：PASS。
- HA MQTT completion-oracle repair source CI：PASS。
- completion-oracle repair live revalidation：PENDING。
- PHASE_A_OVERALL=NOT_YET_PASS。
- 下一门为只读 live revalidation。
- live repair authorization granted=false。

解释边界：source CI 和自动回滚/业务恢复子项通过，不能覆盖 completion oracle live revalidation 尚未完成的事实。整体阶段明确不是 PASS。

## 3. KF-168 IPC migration readiness — PR #811

原始线程：[PR #811](https://github.com/chrenguo-stack/HomeAssistant/pull/811)

本次读取时 OPEN / DRAFT / UNMERGED。

原始评论：[issuecomment-7040446913](https://github.com/chrenguo-stack/HomeAssistant/pull/811#issuecomment-7040446913)

- source repair status：CLOSED_PASS。
- source CI run 44742034850：SUCCESS。
- focused committed successor tests：12 PASS。
- disposable Linux ext4 regression：PASS。
- PHASE_A_OVERALL=NOT_YET_PASS。
- LIVE_EXECUTION_AUTHORIZED=false。
- 下一门是 IPC migration executor read-only deployment preflight。

解释边界：源代码修复闭环不等于实机部署或迁移执行完成。

## 4. Broker OTA B1-B7

以下 PR 在本次读取时均为 OPEN / DRAFT / UNMERGED。它们是 stacked engineering chain，必须保留各自的 source head 和阶段边界。

### 4.1 B1/B2 dynamic image binding — PR #816

原始线程：[PR #816](https://github.com/chrenguo-stack/HomeAssistant/pull/816)

进展：[issuecomment-7063424699](https://github.com/chrenguo-stack/HomeAssistant/pull/816#issuecomment-7063424699)

- 初始 exact-head CI 发现一条旧回归断言仍要求 legacy-static Broker fail closed，与新 B2 合同冲突。
- 修复仅同步测试断言，保留真实 residue 前置条件，没有扩大产品代码范围。
- 第三次观察时 11/13 workflows SUCCESS，两个关键 workflow 仍在运行，因此当时是 CI pending。

阶段关闭：[issuecomment-7063580901](https://github.com/chrenguo-stack/HomeAssistant/pull/816#issuecomment-7063580901)

- B2_CI=13/13_SUCCESS。
- B2_STATUS=CLOSED_PASS。
- Broker legacy-static -> GH_BROKER_IMAGE convergence 与 HA compatibility regression source/CI closed。
- 明确不代表 Broker persistent-state rollback 已实现。

### 4.2 B3 transaction-bound Broker Recovery Point — PR #817

原始线程：[PR #817](https://github.com/chrenguo-stack/HomeAssistant/pull/817)

首次 source/CI 进展：[issuecomment-7063632172](https://github.com/chrenguo-stack/HomeAssistant/pull/817#issuecomment-7063632172)

- B3 增加 read-only internal capacity preflight。
- Broker writers quiescent 后读取 dynamic-security.json 与 mosquitto.db。
- 建立 private、fsynced、manifest-bound Recovery Point。
- 与 Generic V2 transaction 绑定。
- target-write-aware rollback 在 predecessor activation 前恢复数据。
- 加入 idempotent restore、snapshot tamper/symlink fail-closed 和 stale COMMITTED snapshot rejection。

真实失败及修复：[issuecomment-7063679036](https://github.com/chrenguo-stack/HomeAssistant/pull/817#issuecomment-7063679036)

- 初始 HA target-binding tests：280 passed、2 failed、1 skipped。
- 两个失败均为 ModuleNotFoundError：历史 HA self-contained bundles 不包含 Broker-only recovery module。
- 根因是 host.py 顶层导入 Broker-only module，属于依赖边界回归，不是 Recovery Point 算法失败。
- 修复为仅在 Broker recovery method 被调用时 lazy-load。
- 历史 HA/Manager bundle 和 frozen manifest 保持不变。

修复闭环：[issuecomment-7063833977](https://github.com/chrenguo-stack/HomeAssistant/pull/817#issuecomment-7063833977)

- B3_CI=13/13_SUCCESS。
- transaction-bound Recovery Point、target-write rollback restore 和 stale committed snapshot rejection 均记录为 PASS。
- 下一阶段是 host/updater restart takeover 和 recovery-point 生命周期，不是实机升级。

### 4.3 B4 host-owned restart recovery — PR #818

原始线程：[PR #818](https://github.com/chrenguo-stack/HomeAssistant/pull/818)

确定性模拟及源审查：[issuecomment-7063952782](https://github.com/chrenguo-stack/HomeAssistant/pull/818#issuecomment-7063952782)

- rollback source phase 在 ROLLING_BACK / FAILED_EMERGENCY re-entry 中保持 durable。
- Recovery Point retirement 改为 transaction-specific tombstone，先 rename、fsync，再删除。
- 中断后可从 tombstone cleanup 恢复。
- cleanup failure 与 business terminal result 分离，不能触发第二次 rollback 或 service restart。

阶段关闭：[issuecomment-7064142124](https://github.com/chrenguo-stack/HomeAssistant/pull/818#issuecomment-7064142124)

- B4_CI=14/14_SUCCESS。
- host recovery entrypoint、durable rollback source phase、certificate guard reacquire、crash-resumable retirement、next-transaction orphan guard 和 systemd recovery-unit source 均记录为 PASS。
- SYSTEMD_INSTALL=false、T1_ACCESS=false、PRODUCTION_MUTATION=false。

### 4.4 B5 exact host recovery support package — PR #819

原始线程：[PR #819](https://github.com/chrenguo-stack/HomeAssistant/pull/819)

CI governance fixture 修复：[issuecomment-7064229189](https://github.com/chrenguo-stack/HomeAssistant/pull/819#issuecomment-7064229189)

- 初始 workflow inventory 期望值 84，实际 85。
- 修复仅更新测试期望值并要求 Broker recovery support workflow 注册。
- 不改变 B5 package/install product semantics。

阶段关闭：[issuecomment-7064374673](https://github.com/chrenguo-stack/HomeAssistant/pull/819#issuecomment-7064374673)

- B5_CI=14/14_SUCCESS。
- exact source、package job、artifact recheck job 均 SUCCESS。
- artifact ID=14711625754。
- artifact digest=sha256:77f440f3da068dca61d5f12b44fb704ca29690a16be0a95322024657beadf949。
- T1_ACCESS=false、PRODUCTION_MUTATION=false、SYSTEMD_LIVE_ENABLE=false、MERGE=false。
- B1-B5 source/package foundation CLOSED_PASS；下一阶段是 Broker target image/manifest 和 isolated Mosquitto A-to-B simulation。

### 4.5 B6/B7 exact Broker 2.1.4 target and isolated A-to-B — PR #820

原始线程：[PR #820](https://github.com/chrenguo-stack/HomeAssistant/pull/820)

本次读取时 OPEN / DRAFT / UNMERGED，head branch 为 feat/t1-broker-ota-b6-target-simulation-20261121。

B7 source review：[issuecomment-7064598988](https://github.com/chrenguo-stack/HomeAssistant/pull/820#issuecomment-7064598988)

- 发现 scan-to-open metadata race：inventory 后到 open source fd 之间文件 metadata 可能变化。
- 修复要求 fd size/mode/uid/gid 在 copy 前后都与 inventory row 一致。
- Regression test 在 inventory 与 open 之间把 mosquitto.db mode 从 0600 改为 0640。
- 发现 restore 在完成文件修改后才检查 root metadata，可能在拒绝时已产生部分 mutation。
- 修复要求 restore mutation 前先验证 manifest root mode/uid/gid。

B6 Attempt 01：[issuecomment-7064677528](https://github.com/chrenguo-stack/HomeAssistant/pull/820#issuecomment-7064677528)

- isolated A-to-B failure 的根因是 CI fixture 复用了 DynSec admin 作为应用 publisher。
- admin role 有 Dynamic Security 管理权，但没有普通 application publishClientSend 权限。
- 修复为管理身份只做管理操作，另建受限 application client。
- 修复范围为 CI fixture，不扩大产品 ACL，不允许 anonymous，不改变 production Mosquitto config。

B6 Attempt 02/03：[issuecomment-7064809271](https://github.com/chrenguo-stack/HomeAssistant/pull/820#issuecomment-7064809271) 与 [issuecomment-7065060271](https://github.com/chrenguo-stack/HomeAssistant/pull/820#issuecomment-7065060271)

- Attempt 02 暴露 raw CONTROL fixture 路径和 tracked workflow 中敏感 YAML 字段问题。
- 修复采用官方 Mosquitto dynsec 命令并在运行时生成管理与应用 secret；本归档不复制 secret 值。
- Attempt 03 仍未到 target activation，继续修复 docker exec -i 下交互式密码输入。
- 这些记录属于 CI fixture/observability 问题，不能误报为 Broker 2.1.4 产品逻辑失败。

B6 Attempt 04/05/06：[issuecomment-7065183710](https://github.com/chrenguo-stack/HomeAssistant/pull/820#issuecomment-7065183710) 与 [issuecomment-7065246259](https://github.com/chrenguo-stack/HomeAssistant/pull/820#issuecomment-7065246259)

- Attempt 04 后的失败阶段缺少足够日志，新增逐阶段 observability markers。
- Attempt 05 暴露 fixture runner 权限不匹配：Broker data root 被设置为 1883:1883 / 0700，runner 用户却直接读取和 hash 状态文件。
- 修复让相关 state-file checks 和 hashes 使用受控 sudo，不放宽 Broker data mode。
- 产品源码、Broker 配置、ACL 和 Recovery Point 算法均未修改。

B6 Phase 1 成功及 exact artifact：[issuecomment-7065313052](https://github.com/chrenguo-stack/HomeAssistant/pull/820#issuecomment-7065313052)

- exact source、exact artifact 和 isolated A-to-B 均 SUCCESS。
- frozen artifact ID=14713718457。
- archive SHA256=35630ff4b3ba710d26f1b44ac022b806c3ad53c2f1a015195e48c79690d26f3e。
- archive size=13,799,035 bytes。
- frozen target image=local/n3w-mosquitto:2.1.4-5d96ab48。
- target manifest=infra/n3w-t1/upgrades/broker-2.1.4.json。
- expected predecessor=local/n3w-mosquitto:2.1.2-3184566d。

B6/B7 closure：[issuecomment-7065385247](https://github.com/chrenguo-stack/HomeAssistant/pull/820#issuecomment-7065385247)

- B6_STATUS=CLOSED_PASS。
- B7_STATUS=CLOSED_PASS。
- B7_NEW_SOURCE_BLOCKER_COUNT=0。
- B8 candidate freeze 已建立。
- B8 需要单独的 T1 read-only authorization；不等于 T1 mutation authorization。
- T1_ACCESS=false、T1_MUTATION=false、BROKER_LIVE_APPLY=false、MERGE=false、RELEASE=false。

Handoff boundary：[issuecomment-7065538657](https://github.com/chrenguo-stack/HomeAssistant/pull/820#issuecomment-7065538657)

- B8 read-only authorization 在该历史 handoff 中记录为 granted。
- 该授权只指向 B8 read-only preflight，不构成 B9 live mutation 授权。
- 后续 B9/B10/B11/B12 是计划链路，不是已完成事实，也不是自动授权。

## 5. Superseded HA OTA successor — PR #788

原始线程：[PR #788](https://github.com/chrenguo-stack/HomeAssistant/pull/788)

本次读取时 CLOSED / UNMERGED。评论明确说明其已被 PR #798 superseded/converged，原中断分支只保留为非权威 forensic evidence。

原始评论：[issuecomment-6689459365](https://github.com/chrenguo-stack/HomeAssistant/pull/788#issuecomment-6689459365)

使用规则：PR #788 的历史证据可用于理解 R4 successor 路线，但不得覆盖 main 上的后续 V1.2 架构，也不得当成当前执行候选。

## 6. 对 Antigravity 的关键判断约束

- 任何一个阶段的 CI SUCCESS 只证明该 exact head、该 workflow 和该测试范围。
- 对实机 STOP，必须保留 claim/consume/replay 状态；不得自动重试。
- T1 read-only PASS 不等于 USB 写入、Docker mutation、service restart 或 OTA install 获得授权。
- Broker B1-B7 的 source/CI closure 不等于真实 T1 Broker OTA 已执行。
- 每次新的继续工作，重新绑定 main、PR head、workflow run、artifact digest 和当前授权。
