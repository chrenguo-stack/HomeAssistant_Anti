# Antigravity PR 评论证据：F4/F5、早期 M0/M1 与历史记录

ARCHIVE_DATE=2026-11-26
SOURCE_REPOSITORY=chrenguo-stack/HomeAssistant
EVIDENCE_KIND=PR_CONVERSATION_SUPPLEMENT
SOURCE_REPOSITORY_MUTATION=false
T1_ACCESS=false
BOARD_ACCESS=false
MERGE=false

## 1. F4 durable reboot acceptance — PR #605

原始线程：[PR #605](https://github.com/chrenguo-stack/HomeAssistant/pull/605)

本次读取时 CLOSED / UNMERGED。不要将 closed 状态误读为 merged。

### 1.1 真实 reboot acceptance 通过

原始评论：[issuecomment-6217112236](https://github.com/chrenguo-stack/HomeAssistant/pull/605#issuecomment-6217112236)

- LIVE_GATE result=CLOSED_PASS_POSTREBOOT_ACCEPTED。
- reboot authorization consumed、no replay。
- boot ID changed=true。
- post-reboot acceptance=REBOOT_ACCEPTED。
- F4 transaction unchanged=true。
- provision resume、Broker services persistence、certificate timer runtime、Manager runtime stability 和 Home Assistant MQTT integration not duplicated 均记录为 verified。

### 1.2 durable ledger closure 仍有 blocker

原始评论：[issuecomment-6217303926](https://github.com/chrenguo-stack/HomeAssistant/pull/605#issuecomment-6217303926)

- real-T1 reboot acceptance 本身仍为 PASS。
- 但 durable reboot transaction claim stage 仍为 REBOOT_PENDING。
- reboot_acceptance_passed=false。
- read-only verifier 只返回 REBOOT_ACCEPTED，不执行 durable write。
- 没有 repository-owned finalization command。
- 因此 PR605 merge readiness=false，必须先修复 durable closure。

后续 source review：[issuecomment-6218015963](https://github.com/chrenguo-stack/HomeAssistant/pull/605#issuecomment-6218015963)

- post-reboot precondition reuse 被识别为 blocker。
- 预重启 helper 期望 certificate timer inactive，但 post-reboot acceptance 需要 active。
- 现有 finalizer test mock 了 installed control，未覆盖真实 post-reboot precondition conflict。

使用规则：真实 reboot acceptance PASS 和 durable transaction finalization PASS 是两个不同门。前者不能掩盖后者失败。

## 2. F5 V2 release integrity — PR #632

原始线程：[PR #632](https://github.com/chrenguo-stack/HomeAssistant/pull/632)

本次读取时 CLOSED / MERGED to main，merge commit=750f8b524a988de8d08704d9a000f2300c105727。

Release integrity repair：[issuecomment-6305651510](https://github.com/chrenguo-stack/HomeAssistant/pull/632#issuecomment-6305651510)

- B1 release-input component binding repaired。
- B2 release_id and exact artifact set repaired。
- B3 F4 reboot inner package validation repaired。
- E local validation contract repaired。
- CI total=12、success=12、failure=0、pending=0。
- F5 R3 tests=150 PASS。
- repair scope=9 files，3 source files + 6 test files。
- release-input verification 要求 exact path、size、SHA256 和 exact artifact set。
- final release builder 在 copy 前后拒绝 component drift。

Exact-main F3/F4 rebuild：[issuecomment-6305993081](https://github.com/chrenguo-stack/HomeAssistant/pull/632#issuecomment-6305993081)

- F3 run 39528283919：PASS，post-upload binding PASS。
- F4 run 39528289602：PASS。
- 对应 artifact IDs 和 digests 在原始评论中保留。
- 该评论的 F3/F4 artifact rebuild 不是实际 T1 production install。

## 3. F5 V2 SSH ControlPath repair — PR #633

原始线程：[PR #633](https://github.com/chrenguo-stack/HomeAssistant/pull/633)

本次读取时 CLOSED / MERGED to main，merge commit=4292481f07b6ed89fe3d275be9fa4a51d7b26e6a。

原始评论：[issuecomment-6306991353](https://github.com/chrenguo-stack/HomeAssistant/pull/632#issuecomment-6306991353)

- follow-up source repair 移除 executor 对 SSHTransport 的 unintended long-path override。
- R2 focused tests=101 PASS。
- R3 focused tests=151 PASS。
- PR workflows=12/12 PASS。
- production retry=false、reflash=false、T1 access=false。
- 之前失败的 production run 保持 terminal，不得重放。

## 4. Board D post-merge CI closure — PR #656

原始线程：[PR #656](https://github.com/chrenguo-stack/HomeAssistant/pull/656)

本次读取时 CLOSED / MERGED to main，merge commit=e24b5af4a271867c613dd52012bc83a6d40b06a5。

原始评论：[issuecomment-6358782006](https://github.com/chrenguo-stack/HomeAssistant/pull/656#issuecomment-6358782006)

- post-merge push workflow total=16。
- success=14。
- known failure=2。
- unfinished=0。
- new valid post-merge failure count=0。
- Stage2D3 和 Stage2D4 boundary false-fail 被识别为 known false-fail。
- post-merge CI closure=CLOSED_PASS。

解释边界：14 success + 2 known false-fail 不应简化为 16/16 success；应保留 known-failure classification 和 new-valid-failure count。

## 5. Early M0 vertical slice — PR #4

原始线程：[PR #4](https://github.com/chrenguo-stack/HomeAssistant/pull/4)

原始评论：[issuecomment-4932368604](https://github.com/chrenguo-stack/HomeAssistant/pull/4#issuecomment-4932368604)

- PR #9 通过 Ruff、Pytest 和 GitHub Actions 后合并，建立 greenhouse-manager M0 telemetry ingress。
- PR #10 通过 simulator unit tests 和真实 Docker Compose integration tests 后合并。
- 验证链路：simulated node -> Mosquitto -> Manager -> retained canonical state。
- 验证 availability 与 invalid telemetry diagnostic。
- 后续进入 N1 ESP32-C6 实板 telemetry 发布与 Broker/Manager 垂直链路。

该记录是早期 host-side simulation 和 Docker Compose integration 的基线证据。

## 6. N0.3 physical sensor acceptance — PR #14

原始线程：[PR #14](https://github.com/chrenguo-stack/HomeAssistant/pull/14)

原始正式验收：[issuecomment-4942096061](https://github.com/chrenguo-stack/HomeAssistant/pull/14#issuecomment-4942096061)

- Soil Query Success Rate=100%。
- 连续手动读取 5 次成功。
- RS485 土壤温度、含水率和电导率持续正常更新。
- GPIO15 关闭后传感器 VCC 实测 0 V，phantom power 已消除。
- GPIO6 状态灯符合设计。
- LCD、SCD30、SHT30、BH1750 和 RS485 土壤传感器整体运行正常。
- 未报告卡死、异常重启或长周期读取失败。

短周期与后续实板记录：[issuecomment-4934144337](https://github.com/chrenguo-stack/HomeAssistant/pull/14#issuecomment-4934144337)

使用规则：该证据只证明当时的 N0.3 实板和传感器验收范围，不可直接推导为后续 PCB、固件或电源版本都已通过。

## 7. N1 Manager lifecycle — PR #15

原始线程：[PR #15](https://github.com/chrenguo-stack/HomeAssistant/pull/15)

N1 lifecycle real-T1 validation：[issuecomment-4937055035](https://github.com/chrenguo-stack/HomeAssistant/pull/15#issuecomment-4937055035)

- Manager 正常运行并订阅 MQTT ingress。
- canonical retained telemetry 与 availability topic 正常发布。
- 180 秒 stale transition 到 unavailable。
- node power restoration 后 availability 自动回到 online。
- 测试期间 soil sensor 被物理移除，明确不作为故障。

Offline restart recovery tests：[issuecomment-4937210675](https://github.com/chrenguo-stack/HomeAssistant/pull/15#issuecomment-4937210675)

- retained canonical telemetry 恢复。
- 从 canonical received_at 恢复 last_seen。
- 恢复 node_id + boot_id + seq 去重键。
- 防止旧 retained message 覆盖 Manager 内存中的更新状态。
- 增加 stale recovery、restart deduplication 和 time rollback protection tests。
- greenhouse-manager CI 对 recovery tests 通过。

## 8. M1 Home Assistant Discovery acceptance — PR #16

原始线程：[PR #16](https://github.com/chrenguo-stack/HomeAssistant/pull/16)

正式验收记录：[issuecomment-4943514714](https://github.com/chrenguo-stack/HomeAssistant/pull/16#issuecomment-4943514714)

- greenhouse-manager CI 和 M0 vertical slice CI 通过。
- 真实节点 1 台设备、20 个实体。
- 5 个未接土壤/电池实体未知符合预期，其余 15 个正常。
- node offline/recovery、Manager restart、Home Assistant restart 通过。
- 多节点隔离与模拟节点 retained cleanup 通过。
- Broker 修复后约 16.4 秒恢复完整链路。
- N1 -> N0.3 -> N1.0.1 OTA 往返通过。
- 无重复设备、重复实体或 retained 模拟节点残留。

早期部署观察：[issuecomment-4941016177](https://github.com/chrenguo-stack/HomeAssistant/pull/16#issuecomment-4941016177)

- Home Assistant 自动发现温室监测节点。
- 当时实际显示 7 个实体，与当时的设计一致。
- 后续正式验收把实体清单扩展并核对为 20 个实体；应保留时间和版本差异，不能把两次观察混为同一个快照。

## 9. M2 identity/security migration — PR #17

原始线程：[PR #17](https://github.com/chrenguo-stack/HomeAssistant/pull/17)

M2.4g live-runtime / execution preparation：[issuecomment-4954800676](https://github.com/chrenguo-stack/HomeAssistant/pull/17#issuecomment-4954800676)

- real T1 6h live-runtime gate passed。
- current Manager runtime、Compose、security 和 credential-target bindings unchanged。
- migration execution preparation 完成 fresh manager-only rollback archive capture/verify。
- authorization、execution、apply、manager migration、node credentials 和 anonymous closure 均保持 disabled。
- final PR CI 中 greenhouse-manager、M0 vertical slice 和 M2 Dynamic Security 均通过。
- 下一步仅为 fresh package + read-only request；创建 authorization 仍需要独立确认。

M2.4a offline authenticated migration package：[issuecomment-4949715473](https://github.com/chrenguo-stack/HomeAssistant/pull/17#issuecomment-4949715473)

- migration archive generator 绑定 verified rollback archive。
- secret-free manifest 记录 path、mode、size 和 SHA-256 inventory。
- apply plan disabled，rollback metadata 保留。
- generator 不调用 Docker 或连接 MQTT。
- no apply executor exists。
- no live Broker、Manager、Home Assistant、node、configuration、volume 或 credential changed。

Verifier regression：[issuecomment-4950745043](https://github.com/chrenguo-stack/HomeAssistant/pull/17#issuecomment-4950745043)

- 真实 T1 validation 在 live mutation 之前发现 verifier bug。
- 根因是 JSON parse 后对非 boolean contract value 使用 Python object identity，而不是 value equality。
- PR #65 修复并增加 build -> JSON serialize -> parse -> verify regression test。
- 修复后 greenhouse-manager、M0 vertical slice 和 M2 Dynamic Security CI 均成功。

使用规则：早期 M2 记录证明了 package generation、read-only verification 和部分 T1 validation；不代表 migration apply、credential rotation 或 anonymous access closure 已执行。

## 10. 其他历史评论线程

以下线程保留早期 H3N2、恢复与工程归档背景。完整测试细节应回到原始 PR 和对应历史设计/交接文档：

- [PR #180](https://github.com/chrenguo-stack/HomeAssistant/pull/180)
- [PR #184](https://github.com/chrenguo-stack/HomeAssistant/pull/184)
- [PR #188](https://github.com/chrenguo-stack/HomeAssistant/pull/188)
- [PR #189](https://github.com/chrenguo-stack/HomeAssistant/pull/189)
- [PR #260](https://github.com/chrenguo-stack/HomeAssistant/pull/260)
- [PR #277](https://github.com/chrenguo-stack/HomeAssistant/pull/277)
- [PR #285](https://github.com/chrenguo-stack/HomeAssistant/pull/285)
- [PR #299](https://github.com/chrenguo-stack/HomeAssistant/pull/299)
- [PR #346](https://github.com/chrenguo-stack/HomeAssistant/pull/346)
- [PR #395](https://github.com/chrenguo-stack/HomeAssistant/pull/395)
- [PR #398](https://github.com/chrenguo-stack/HomeAssistant/pull/398)

这些记录中可能包含已消费授权、历史 Board 状态和已 supersede 的执行包。只允许用于历史追溯，不得作为当前实机操作指令。

## 11. 归档结论

- 早期 N0.3/N1/M1 的实板、Manager 生命周期和 Home Assistant Discovery 验收，构成项目早期产品基线。
- F4/F5 记录展示了 CI、真实 reboot、durable ledger、release artifact integrity 和 production acceptance 必须分别判断。
- 测试 fixture 与真实工具输出不一致时，可能造成 false-PASS；PR #676 是必须保留的反例。
- 所有历史测试结果必须保留其 exact head、测试对象和授权边界，不能只保留最终 PASS 标签。
