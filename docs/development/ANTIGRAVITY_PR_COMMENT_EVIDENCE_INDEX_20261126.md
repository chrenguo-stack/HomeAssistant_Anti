# Antigravity PR 评论测试证据迁移索引

ARCHIVE_DATE=2026-11-26
SOURCE_REPOSITORY=chrenguo-stack/HomeAssistant
TARGET_REPOSITORY=chrenguo-stack/HomeAssistant_Anti
SOURCE_MAIN_AT_CAPTURE=bf78ed80ac9586c702c045d953205c1a7082f627
TARGET_MAIN_BEFORE_ARCHIVE=bf78ed80ac9586c702c045d953205c1a7082f627
MAIN_ALIGNMENT_BEFORE_ARCHIVE=EXACT_COMMIT_MATCH
ARCHIVE_TYPE=DOCS_ONLY_SUPPLEMENTAL_EVIDENCE
SOURCE_REPOSITORY_MUTATION=false
TARGET_PRODUCT_SOURCE_MUTATION=false
T1_ACCESS=false
BOARD_ACCESS=false
MERGE=false

## 1. 目的

Git 克隆会复制 Git 对象、提交、分支和文件，但不会复制 GitHub PR Conversation、Review、Actions 运行历史或 Actions 构建产物。

本归档补充原始仓库 PR 评论中记录、但没有充分进入目标仓库正式文档的测试证据。它不复制全部评论原文，而是提炼测试结果、失败原因、修复方式和验收边界，并保留原始 PR/评论锚点。

## 2. 原始仓库盘点

| 项目 | 数量 |
|---|---:|
| 原始仓库 PR 总数 | 795 |
| 至少有 1 条普通 PR Conversation 评论的 PR | 330 |
| PR Conversation 普通评论总数 | 2,742 |
| 至少有 5 条普通评论的 PR | 76 |
| 至少有 20 条普通评论的 PR | 19 |

统计只覆盖 PR issue-conversation comments，不等同于 inline review comments。关键词盘点覆盖测试、pytest、CI、workflow、simulation、E2E、physical acceptance、regression、artifact、SHA256、PASS、FAIL、STOP 和 preflight。关键词筛选是工程证据索引，不宣称对所有评论逐条完成了人工语义审阅。

## 3. 专题档案与首次阅读指南

- [Antigravity 首次阅读顺序与只读理解验收](ANTIGRAVITY_FIRST_READ_AND_READONLY_ACCEPTANCE_20261126.md)
- [Home Assistant OTA、KF-147 与 Broker OTA](ANTIGRAVITY_PR_COMMENT_EVIDENCE_OTA_AND_BROKER_20261126.md)
- [Pairing、Manager、E03 与 Direct/Relay](ANTIGRAVITY_PR_COMMENT_EVIDENCE_PAIRING_MANAGER_WIRELESS_20261126.md)
- [F4/F5、早期 M0/M1 与历史证据](ANTIGRAVITY_PR_COMMENT_EVIDENCE_F4_F5_AND_LEGACY_20261126.md)

## 4. 重要原始线程

### Home Assistant OTA 与恢复
- [PR #824 — R8 predecessor preparation](https://github.com/chrenguo-stack/HomeAssistant/pull/824)
- [PR #807 — KF-147 U3/U4 recovery](https://github.com/chrenguo-stack/HomeAssistant/pull/807)
- [PR #800 — mandatory-USB R7A prepare](https://github.com/chrenguo-stack/HomeAssistant/pull/800)
- [PR #804 — KF-147 read-only baseline binding](https://github.com/chrenguo-stack/HomeAssistant/pull/804)
- [PR #805 — KF-147 U1-to-U4 execution](https://github.com/chrenguo-stack/HomeAssistant/pull/805)
- [PR #806 — KF-147 post-STOP forensic](https://github.com/chrenguo-stack/HomeAssistant/pull/806)
- [PR #811 — KF-168 IPC migration readiness](https://github.com/chrenguo-stack/HomeAssistant/pull/811)

### Broker OTA
- [PR #816 — Broker OTA B1/B2](https://github.com/chrenguo-stack/HomeAssistant/pull/816)
- [PR #817 — Broker OTA B3 recovery point](https://github.com/chrenguo-stack/HomeAssistant/pull/817)
- [PR #818 — Broker OTA B4 host recovery](https://github.com/chrenguo-stack/HomeAssistant/pull/818)
- [PR #819 — Broker OTA B5 support package](https://github.com/chrenguo-stack/HomeAssistant/pull/819)
- [PR #820 — Broker OTA B6/B7 exact target and simulation](https://github.com/chrenguo-stack/HomeAssistant/pull/820)

### Pairing、Manager 与无线通信
- [PR #777 — Manager Discovery retry regression](https://github.com/chrenguo-stack/HomeAssistant/pull/777)
- [PR #705 — R8 simulated first-registration E2E](https://github.com/chrenguo-stack/HomeAssistant/pull/705)
- [PR #725 — R10 pairing UI/LCD](https://github.com/chrenguo-stack/HomeAssistant/pull/725)
- [PR #740 — E03 successor recovery](https://github.com/chrenguo-stack/HomeAssistant/pull/740)
- [PR #741 — E03 pending operation recovery](https://github.com/chrenguo-stack/HomeAssistant/pull/741)
- [PR #664 — first-pair onboarding](https://github.com/chrenguo-stack/HomeAssistant/pull/664)
- [PR #676 — Board D identity evidence](https://github.com/chrenguo-stack/HomeAssistant/pull/676)
- [PR #437 — Direct/Relay recovery](https://github.com/chrenguo-stack/HomeAssistant/pull/437)
- [PR #516 — auto-safe-fallback runtime recovery](https://github.com/chrenguo-stack/HomeAssistant/pull/516)
- [PR #522 — clean-product P4](https://github.com/chrenguo-stack/HomeAssistant/pull/522)

### F4/F5 与早期产品验收
- [PR #605 — F4 reboot successor](https://github.com/chrenguo-stack/HomeAssistant/pull/605)
- [PR #632 — F5 V2 release integrity](https://github.com/chrenguo-stack/HomeAssistant/pull/632)
- [PR #633 — F5 V2 SSH ControlPath](https://github.com/chrenguo-stack/HomeAssistant/pull/633)
- [PR #656 — Board D post-merge CI](https://github.com/chrenguo-stack/HomeAssistant/pull/656)
- [PR #4 — M0 vertical slice](https://github.com/chrenguo-stack/HomeAssistant/pull/4)
- [PR #14 — N0.3 physical sensor acceptance](https://github.com/chrenguo-stack/HomeAssistant/pull/14)
- [PR #15 — N1 Manager lifecycle](https://github.com/chrenguo-stack/HomeAssistant/pull/15)
- [PR #16 — M1 Home Assistant Discovery](https://github.com/chrenguo-stack/HomeAssistant/pull/16)
- [PR #17 — M2 identity/security migration](https://github.com/chrenguo-stack/HomeAssistant/pull/17)

## 5. Antigravity 使用规则

1. 先读取 N3W_CURRENT_STATE.md、N3W_CURRENT_STATE_INDEX.md、KNOWN_FAILURES_AND_REGRESSION_GUARDS.md 和 T1 Core Stack OTA V1.2 架构。
2. 本归档只补充历史测试证据；当前状态仍以正式状态文档、当前 main 和明确交接为准。
3. 使用测试证据前，重新核对原始 PR 当前状态、source head、main ancestry 和对应 workflow。
4. 评论中的历史 PASS 不是当前 PASS；CI PASS 不等于模拟、T1 实机或实板验收 PASS。
5. STOP/FAIL、授权 claim/consume/replay 状态必须保留；不得重放一次性授权。
6. 不复制凭据、密码、token、私钥、原始 QR 或原始硬件身份标识。
7. 原始仓库保持只读；本次迁移只增加目标仓库文档。

## 6. 关键误判防护

- PR #824 source CI PASS 不覆盖其真实执行 Attempt 01 在 import 阶段 STOP。
- PR #807 的 22/22 CI SUCCESS 不代表 Phase A live revalidation 已完成；整体状态当时为 NOT_YET_PASS。
- PR #805 exact-head CI PASS 不代表 U1-to-U4 实机执行成功；实际执行 STOP 且授权已消费。
- PR #806 read-only forensic PASS 只证明 U3 durable state，不证明 target artifact 已验证。
- PR #817 最终 CI PASS 必须同时保留初始依赖边界回归及 lazy-load 修复。
- PR #820 B6/B7 closure 不代表真实 T1 Broker OTA 已执行。
- PR #705 的 49-workflow snapshot 当时仍有 4 pending，不得写成 49/49 completed success。
- PR #664 source merge 不覆盖真实 watchdog STOP 和 F5 post-reboot acceptance FAIL。
- PR #676 旧测试 fixture 未模拟真实 ESP32-C6 esptool 输出，存在 false-PASS 缺口。
- PR #605 reboot acceptance PASS 不代表 durable reboot ledger 已完成终态提交。
- PR #540 的旧回滚路线已被放弃，不得恢复为当前方案。

原始 PR Conversation 不修改、不删除。完整上下文应通过专题档案中的 comment anchors 返回原始线程。历史结果不能授予任何当前源码、T1、USB、Board、生产运行、合并或发布权限。
