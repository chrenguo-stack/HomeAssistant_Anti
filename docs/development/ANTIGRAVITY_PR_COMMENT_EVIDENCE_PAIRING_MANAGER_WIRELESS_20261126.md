# Antigravity PR 评论证据：Pairing、Manager、E03 与 Direct/Relay

ARCHIVE_DATE=2026-11-26
SOURCE_REPOSITORY=chrenguo-stack/HomeAssistant
EVIDENCE_KIND=PR_CONVERSATION_SUPPLEMENT
SOURCE_REPOSITORY_MUTATION=false
T1_ACCESS=false
BOARD_ACCESS=false
MERGE=false

## 1. Manager Discovery publish retry regression — PR #777

原始线程：[PR #777](https://github.com/chrenguo-stack/HomeAssistant/pull/777)

本次读取时 CLOSED / MERGED，merge commit=62e498e2eefb9b5eedb70529b07e7354bd2921dc。该 PR 的价值在于留下了清晰的 RED -> repair -> CI -> merge 证据链。

### 1.1 RED regression

原始进展：[issuecomment-6628065994](https://github.com/chrenguo-stack/HomeAssistant/pull/777#issuecomment-6628065994)

- B0/B1 source identity checks PASS。
- B2_SOURCE_SEMANTIC_RED_PROOF=PASS。
- 第一次 discovery publish set=2。
- immediate publish failure 后，第二次相同 telemetry retry 的 publish count=0。
- expected retry publish count=2。
- 相邻的成功去重行为仍 PASS。
- 该结果证明失败后 cache 仍然抑制了应有的 retry。

预期 RED CI：[issuecomment-6628760325](https://github.com/chrenguo-stack/HomeAssistant/pull/777#issuecomment-6628760325)

- Ruff PASS。
- pytest：1 failed、1489 passed、1 skipped。
- 唯一失败为 test_discovery_publish_failure_retries_unchanged_telemetry。
- observed publish call count=2，expected=4。
- 无其他无关测试失败，非 harness failure。
- 该预期失败构成 regression proof，而不是产品修复后的 CI 失败。

### 1.2 最小产品修复

原始修复：[issuecomment-6629766900](https://github.com/chrenguo-stack/HomeAssistant/pull/777#issuecomment-6629766900)

- 修复范围只涉及 ManagerMqttService._publish_discovery()。
- immediate discovery publish failure 不再记录 false success。
- 任一 immediate publish failure 会在 batch 后清除该 node 的 discovery cache，使相同 telemetry 能再次触发 discovery publish。
- 成功 retry 后恢复正常去重。
- 未增加 PUBACK wait。
- Finding 2 / Finding 3 未修改。
- 临时 strict xfail 被移除，RED test 转为永久正常回归测试。
- 新增 false-success logging 和 post-retry de-duplication 检查。

### 1.3 Merge closure

原始 merge-readiness：[issuecomment-6645585887](https://github.com/chrenguo-stack/HomeAssistant/pull/777#issuecomment-6645585887)

- exact repaired updater source、Manager A-to-B CI、U1 V2 live executor CI、fast source/exact closure 和 public repository safety 均记录为 SUCCESS。
- real repaired A-to-B live reapply：CLOSED_PASS。
- Manager B：TARGET_BOUND_RUNNING / HEALTHY。
- updater transaction：COMMITTED / recovery_required=false。

原始 merge 记录：[issuecomment-6645625855](https://github.com/chrenguo-stack/HomeAssistant/pull/777#issuecomment-6645625855)

- PR #777 merged=true。
- merge commit=62e498e2eefb9b5eedb70529b07e7354bd2921dc。

使用规则：这组评论是典型的永久回归测试设计范例：先证明缺陷可复现，再修复生产逻辑，最后保留普通 regression test。不得把最初的 expected RED 当成最终失败状态。

## 2. R8 simulated first-registration E2E safety gate — PR #705

原始线程：[PR #705](https://github.com/chrenguo-stack/HomeAssistant/pull/705)

本次读取时 CLOSED / MERGED。该 PR 标题明确为 R8 simulated first-registration E2E safety gate。

Exact-head CI closure：[issuecomment-6572249110](https://github.com/chrenguo-stack/HomeAssistant/pull/705#issuecomment-6572249110)

- 该 exact head workflow total=43。
- workflow success=43、failed=0、pending=0。
- F2 read-only preflight revalidation、greenhouse-manager CI、public repository safety、clean-reference runtime payload、R3 observer、fresh install exact ARM64 CI 均 SUCCESS。
- exact ARM64 run=41409298801。
- artifact ID=13124977192。
- artifact digest=sha256:f01dfc79fe2e2f1b20127f718487afe32f939b0ec09b47ad628fc88e6ff79b77。

后续 convergence preflight：[issuecomment-6575948391](https://github.com/chrenguo-stack/HomeAssistant/pull/705#issuecomment-6575948391)

- later latest-head workflow total=49。
- failed=0。
- final poll 时仍有 4 pending。
- 因此该条评论不能写成 49/49 completed success。
- 后续 PR metadata 显示 PR #705 已 merged。

已有正式状态索引也记录 R4 的 R8 simulated first-registration E2E slice 为 8 tests passed。该数字来自已归档的当前状态索引；本文件保留 PR 评论中的 exact CI/artifact 证据。

使用规则：模拟 E2E 通过不等于真实首次配对、凭据导入或现场板卡验收通过。

## 3. R10 pairing UI/LCD integration — PR #725

原始线程：[PR #725](https://github.com/chrenguo-stack/HomeAssistant/pull/725)

本次读取时 CLOSED / MERGED，合并目标是父测试分支 test/n3w-r8-full-simulated-e2e-safety-20261028，而不是直接合并到 main。

Integrated CI：[issuecomment-6497581121](https://github.com/chrenguo-stack/HomeAssistant/pull/725#issuecomment-6497581121)

- 26 SUCCESS。
- 2 conditionally SKIPPED。
- 0 FAIL。
- 0 pending。
- greenhouse-manager、public repository safety、Manager secret ownership、C-07 node retirement 和 node-auth board-lab/native/isolated 均 SUCCESS。
- exact ARM64 build path 与 artifact binding 完成 source/CI preflight。
- 不包含 live authorization ID。

合并记录：[issuecomment-6539183703](https://github.com/chrenguo-stack/HomeAssistant/pull/725#issuecomment-6539183703)

- PR725 merged=true。
- merge commit=02a6357f0b573a9353f400be3de3920446a95353。
- target branch 是 R8 simulated E2E safety parent branch。
- PRODUCT_SUCCESSOR_CUTOVER=false。
- T1 mutation=false、Board access=false。

## 4. E03 successor recovery — PR #740 / #741

PR #740：[portable image identity and E03 successor recovery P0](https://github.com/chrenguo-stack/HomeAssistant/pull/740)

本次读取时 CLOSED / MERGED 到其 R10 parent branch，不是直接 main merge。

Source repair review：[issuecomment-6518171834](https://github.com/chrenguo-stack/HomeAssistant/pull/740#issuecomment-6518171834)

- E03 preauthorization 绑定 current F4 transaction generation 和 committed R10 successor authority。
- current-runtime authenticated snapshot 不再复用历史 reboot runtime_snapshot。
- authenticated MQTT/socket/systemd/HA HTTP evidence 仍通过 reviewed probes 强制检查。
- current F4 authority 在 runtime rebind、acceptance 和 rollback boundary 重新核对。

PR #740 closure：[issuecomment-6538362402](https://github.com/chrenguo-stack/HomeAssistant/pull/740#issuecomment-6538362402)

- required CI all SUCCESS。
- ARM64 ready-triggered CI run 41163306962：SUCCESS。
- PR #740 merged to parent branch。
- merge commit=17dd9e3fcc0bc9c8bdcac05a6748d7b57e5e0be5。

PR #741：[pending maintenance operation recovery](https://github.com/chrenguo-stack/HomeAssistant/pull/741)

本次读取时 CLOSED / MERGED 到 PR #740 的 parent branch。

CI 与测试：[issuecomment-6538161954](https://github.com/chrenguo-stack/HomeAssistant/pull/741#issuecomment-6538161954)

- E03 live source CI run 41162134947：SUCCESS。
- focused source tests：311 passed。
- E03 preflight run 41162134908：SUCCESS。
- exact source/live gate binding 被核对。
- 该证据证明指定 source/CI 阶段通过，不自动证明后续产品级现场运行已全部完成。

## 5. First-pair onboarding activation — PR #664

原始线程：[PR #664](https://github.com/chrenguo-stack/HomeAssistant/pull/664)

本次读取时 CLOSED / MERGED 到 main，merge commit=b31d86a66d7c4fc10370606b610aab3203a91d94。

### 5.1 Watchdog recovery parser blocker

原始评论：[issuecomment-6382092838](https://github.com/chrenguo-stack/HomeAssistant/pull/664#issuecomment-6382092838)

真实 first-pair live activation 已 claim/consume authorization，但 pairing execution 未完成，随后 transaction 进入 OPEN_RESTORE_PENDING，watchdog recovery required=true。

watchdog 反复出现 onboarding_transaction_status_invalid 并进入 auto-restart loop。

源码原因：
- expire_window() 接受 OPEN_RESTORE_PENDING 和 TIMEOUT_RESTORE_PENDING。
- _transaction() authority whitelist 却不接受这两个状态。
- watchdog 因而无法反序列化它本应恢复的状态。

修复加入两个 recovery-pending state 的 whitelist，并增加直接 regression coverage。

### 5.2 F5 V2 production acceptance failure

原始评论：[issuecomment-6384862616](https://github.com/chrenguo-stack/HomeAssistant/pull/664#issuecomment-6384862616)

真实生产运行在前序多个阶段通过后，最终 POST_REBOOT_ACCEPTANCE 失败：
- error_class=POST_REBOOT_ACCEPTANCE_FAIL_REFLASH_REQUIRED。
- error_code=homeassistant_mqtt_socket_missing。
- device_acceptance=FAIL。
- reflash_required=true。
- evidence_complete=true。

该记录必须保留为生产验收失败，不能因 PR 已合并或前面阶段 PASS 而改写为生产成功。

## 6. Board D physical identity fixture false-PASS — PR #676

原始线程：[PR #676](https://github.com/chrenguo-stack/HomeAssistant/pull/676)

本次读取时 OPEN / DRAFT / UNMERGED。

原始源审查：[issuecomment-6408021864](https://github.com/chrenguo-stack/HomeAssistant/pull/676#issuecomment-6408021864)

关键测试教训：
- 旧测试 fixture 只模拟六字节 MAC 输出。
- 真实 ESP32-C6 esptool 输出会同时出现 8-byte EUI-64 的 MAC 和独立 BASE MAC。
- 旧 parser 可能把 EUI-64 前六个字节误当作真实 Base MAC。
- 因此旧测试 false-PASS，没有覆盖真实 esptool 输出形态。
- 该问题影响机器可读 physical identity attestation；不证明此前真实写入一定写错板，也不允许重放已消费的物理操作。
- source repair 和 repair 后 physical revalidation 被分别要求。

使用规则：这是测试 fixture 必须贴近真实工具输出的典型案例。不能仅凭 mocked parser tests PASS 就认定物理身份验证通过。

## 7. Direct/Relay same-boot physical validation — PR #437

原始线程：[PR #437](https://github.com/chrenguo-stack/HomeAssistant/pull/437)

本次读取时 CLOSED / MERGED 到 main，exact source head=4270f24a92a87dd5239d781ebba624c2f34b7fc2。

Exact artifact build：[issuecomment-5750348875](https://github.com/chrenguo-stack/HomeAssistant/pull/437#issuecomment-5750348875)

- exact artifact workflow run 35515601957：SUCCESS。
- checkout exact source、bind exact source/target、compile physical harness、verify ESP-IDF toolchain 和 upload exact source artifacts 均 PASS。

最终物理闭环：[issuecomment-5757167834](https://github.com/chrenguo-stack/HomeAssistant/pull/437#issuecomment-5757167834)

- current-head CI：11/11 PASS。
- two-run physical revalidation：PASS。
- Direct-to-Relay functional switch：repeatable PASS。
- Relay continuity 600s：repeatable PASS。
- Relay-to-Direct failback：repeatable PASS。
- same-boot full round trip：repeatable PASS。
- DIRECT_TO_RELAY_ZERO_LOSS=NOT_GUARANTEED。
- DIRECT_TO_RELAY_BOUNDARY_LOSS=REPEATABLE。

解释边界：切换功能与恢复行为重复通过，不代表边界期间零数据丢失。测试报告明确承认 boundary loss 可重复发生。

## 8. Auto-safe-fallback runtime recovery — PR #516

原始线程：[PR #516](https://github.com/chrenguo-stack/HomeAssistant/pull/516)

本次读取时 OPEN / DRAFT / UNMERGED。

Gate A V2 physical runtime sequence：[issuecomment-5953735458](https://github.com/chrenguo-stack/HomeAssistant/pull/516#issuecomment-5953735458)

- live alias reconnect：15,704 ms。
- blackhole active-connect recovery：8,711 ms。
- blackhole reconnect-wait recovery：12,960 ms。
- 两种 blackhole recovery 均低于 25,000 ms Gate A budget。
- Board flash=false，T1 mutation=false。

Passive evidence parser caveat：[issuecomment-5955420573](https://github.com/chrenguo-stack/HomeAssistant/pull/516#issuecomment-5955420573)

- 60 秒 T1 raw-socket observation 未执行 Board/T1 persistent mutation。
- discovery request parser 搜索的 key 与 firmware 实际 topic 不一致；不能把该 parser count 当成 discovery failure。
- hello nonce parser 搜索的 JSON key 与 firmware 实际字段不一致；HELLO_DISTINCT_NONCE_COUNT=0 不能作为 nonce freshness failure。
- 应区分产品缺陷和观察器自身的 parser/label defect。

## 9. Clean-product P4 convergence — PR #522

原始线程：[PR #522](https://github.com/chrenguo-stack/HomeAssistant/pull/522)

本次读取时 OPEN / DRAFT / UNMERGED。

Integrated CI-only test PR #527 证据：[issuecomment-6071917378](https://github.com/chrenguo-stack/HomeAssistant/pull/522#issuecomment-6071917378)

- integrated CI=26/26 SUCCESS。
- H3 D2/D3/D4 real ESP32 compile=6/6 PASS。
- M2 auth minimal/full RC2 compile PASS。
- RC2 firmware PASS。
- N3W production PASS。
- P4 binder R3 只有 source-only synthetic PASS。
- P4 first normal boot NOT_STARTED。
- credential import NOT_STARTED。
- field orchestrator readiness NOT_PROVEN。
- T1_ACCESS=false、BOARD_ACCESS=false、FLASH_WRITE=false、STOP=true。

解释边界：该记录证明集成编译和 CI，不证明首次正常启动、真实凭据导入或现场配对成功。

## 10. Superseded P4 Manager rollback route — PR #539 / #540

PR #539：[P4 exact Manager image read-only deployment preexecution](https://github.com/chrenguo-stack/HomeAssistant/pull/539)

本次读取时 OPEN / DRAFT / UNMERGED。它记录了用户选择 clean Manager state 的历史部署方向，但并不等于批准停止或替换 live Manager。

PR #540：[P4 Manager controlled cold snapshot and isolated rollback rehearsal](https://github.com/chrenguo-stack/HomeAssistant/pull/540)

本次读取时 CLOSED / UNMERGED。评论明确记录用户于 2026-10-10 改变方向，放弃 replace-in-place + preserve old Manager + rollback 这条架构。

原始废弃说明：[issuecomment-6091219337](https://github.com/chrenguo-stack/HomeAssistant/pull/540#issuecomment-6091219337)

使用规则：PR #540 的历史 synthetic/CI 证据只可用于解释被放弃的路线，不得恢复为当前产品实现或部署方案。
