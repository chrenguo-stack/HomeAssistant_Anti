# T1_Core_Stack OTA V1.3 多组件整套提交详细设计文档

版本：V1.1（2026-11-30，用户已批准）。本稿在 11 月 28 日仓库设计原稿基础上修订，原稿保留。批准仅覆盖本设计及阶段执行计划、目标开发分支非破坏性基线整合与按计划推进；不构成实机、正式仓库合并或发布授权。以下是拟实施合同；不能把设计推导表述为现有产品能力。

## 1. 基线与证据边界

| 权威 | 固定提交 |
|---|---|
| Broker 分支归档 HEAD（最新读取） | `bf98149da1c4d7cf997c87525fb76e7859825b15` |
| BOTA-09.2 收敛产品源码 | `dc64425087557fa3d6c3d9e099aa6ba9b8fa980b` |
| HA pre-R9 加固（已为上述分支祖先） | `fe7b56dacf696e060b533654203147e06a8a7322` |
| 原 MOTA 设计稿 HEAD | `21ab7b7017a39d52c97ca7bf53c3b92b6d4742f2` |
| 分支共同祖先 | `973c7de1af59975264016d74f8ee555756c1f4e5` |

原 MOTA 分支仅新增两份文档，落后 Broker 分支 49 提交；后者相对 `dc644250` 的 13 个提交仅修改文档。新基线必须继承最新 Broker 源码与归档；不以旧 `626f6c80` 或旧 PYZ 为执行权威。不得强推。按用户批准的修订方案，在目标开发分支以双父提交非破坏性整合最新 Broker 归档基线，保留原设计提交；目标树相对最新 Broker 只允许设计文档差异。

固定链接：
- [上位 V1.3 架构](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/bf98149da1c4d7cf997c87525fb76e7859825b15/docs/development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.3_20261123.md)
- [Post-Broker 交接](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/bf98149da1c4d7cf997c87525fb76e7859825b15/docs/development/N3W_T1_CORE_STACK_OTA_V1_3_POST_BROKER_ROADMAP_AND_NEW_CHAT_HANDOFF_20261128.md)
- [最新状态](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/bf98149da1c4d7cf997c87525fb76e7859825b15/docs/development/N3W_CURRENT_STATE.md)
- [BOTA-09.2 限定范围最终验收](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/bf98149da1c4d7cf997c87525fb76e7859825b15/docs/development/N3W_T1_BOTA092_S6_ATTEMPT02_AND_S7_FINAL_CLOSURE_20261129.md)
- [原详细设计](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/21ab7b7017a39d52c97ca7bf53c3b92b6d4742f2/docs/development/N3W_T1_MULTI_COMPONENT_OTA_V1_3_ARCHITECTURE_AND_DESIGN_20261128.md)

BOTA-09.2 的实机结论为 CLOSED_PASS_SCOPED_LAB（Broker-only B7 中断、真实重启、startup 直接回滚并验证业务栈）。归档记录：471 pytest passed、2 skipped、1 deselected、9 unittest passed，远端 CI deferred not pass。候选 PYZ SHA256 `b314e96c91742e3524ed5fe322722bab0014ef0fdbbc691fb1287c81ecd42733`（631412 B）。这是上次报告的备用 T1 状态，不是本轮实时测量。HA pre-R9 物理复验、跨谱系打包、Docker 实际镜像删除集成、冻结 HA 归档、历史 U1 exact-package、远端 CI 与 Draft PR #7 仍有未闭环事项。不能继承为整套发布 PASS。

MOTA-01 审阅阶段通过 GitHub 固定 ref 读取文档和关键源码段，未执行产品代码、测试或实机操作；原审阅环境未取得完整工作树。归档执行必须在独立完整工作树进行全仓安全扫描及差异验证后才推送；具体结果以归档提交和操作者输出为准。独立全树审计及测试留待适当环境补齐。

## 2. 只读审计结论

以下路径及行号均绑定最新 Broker HEAD；旧稿行号不能替代。

| 核查 | 源码证据 | 结论及后续范围 |
|---|---|---|
| 发布规划 | `tools/n3w_t1_core_stack_release.py:65-150,161-197` | 现有 exact keys、canonical release_id、组件差分及版本递增可复用；runtime_contract_action 可能单独 UPDATE，必须定义准入边界；未提供事务协调、执行序列、材料清单 |
| Generic V2 | `tools/n3w_t1_core_updater_v2.py:457-555,595-718` | 单次同步 apply 自行 COMMITTED；回滚失败可写 FAILED_EMERGENCY；不可串联为整套提交 |
| Broker | `tools/n3w_t1_core_updater_broker.py:118-156,428-499,635+` | B8 PASS 后自行 B10A；验收假定 peer runtime；启动许可仅 /run 文件内容与 tx 匹配，SIGKILL 后可能残留；Stack 需独立活锁许可，不能宣称旧路径已修复 |
| HA | `tools/n3w_t1_core_updater_ha_usb.py:72-178,702-980,1362+`；`ha_recovery_startup.py` | U0–U13 的 USB、首次停服、镜像释放及发布恢复原语保留；其完整单组件运行合同不能直接用于已切换 Broker/Manager 的组合 |
| 四文件互斥 | `tools/n3w_t1_core_updater_v2_state.py:135-162`；`ha_usb_state.py:1040-1080`；`broker_state.py:379-400`；`ha_recovery_deploy.py:581+` | 原稿所谓 HA 与部署漏检 Broker 已修复；在现有目录锁和各自终态语义上扩展第 5 文件，保留 HA 容量阻塞替换行为 |
| 开机恢复 | `tools/n3w_t1_core_updater_ha_recovery_startup.py:1534-1630`；`host.py:92-95,328-340` | BOTA-09.2 修复默认启动 HA no-work 状态下的 Broker 分派；恢复特定路径允许 systemd starting，组件检查仍必须；正常 admission 不得放宽 |
| systemd 与打包 | `infra/n3w-t1/systemd/n3w-t1-ha-recovery-{startup,retry}.service`；`tools/n3w_t1_core_updater_ha_recovery_deploy.py:74-89` | 两条 ConditionPathExists=| 和 13 payload（含两 Broker drop-in）已经存在；仅增加 Stack 条件、入口、必要模块 |
| 数据恢复 | `tools/n3w_t1_core_updater_broker_backup.py:462-550` | STAGING 且 live inode 等于记录的 staged inode 时识别交换已经完成；PUBLISHED/CLEANED 不再覆盖。Manager 恢复必须继承这种断点语义而非只复制三状态标签 |
| IPC | `tools/n3w_t1_core_updater_ha_ipc.py:290-358,453+`；`host/greenhouse-manager/src/greenhouse_manager/runtime/t1_ota_ipc.py:135-185` | 现为 HA-only，旧 response/1、/2 严格精确键校验；FAILED_EMERGENCY 映射 ERROR。扩展需隔离核心与附加观察，保留旧接口语义 |

以上为关键源码路径定向审计，不宣称全调用图或全部测试已独立验证。设计中其余路径/模块名称以原稿为索引，实施前须在完整工作树确认可复用接口和受保护目录、写入口的实际覆盖。

## 3. 产品合同与最小架构

沿用上位 V1.3 四阶段。仅在实验室验证后的批准组合上执行。一个宿主特权执行器、一个整套事务事实源、一个持久终态；不引入并行编排服务、不重写三套单组件引擎。升级成功是整套目标组合健康并持久提交；失败是完整前代组合健康并持久回滚。恢复中和等待原盘都非终态。HA、Manager、Broker 单组件路径继续保留，Updater 自更新属于 S2，产品 UI 验收属于 S3，正式发布属于 S4。

`StackOtaEngine` / `StackStateStore` 为拟议名字，复用 `LocalHost`、HA 介质/镜像/备份、Broker 备份和验收、HA 数据与收数证据、A1 策略。不得调用单组件完整 apply/install 后再尝试撤销已提交事务。新模块仅有明确职责且必须接入生产 CLI、宿主恢复和打包入口；不为每个组件复制一套现有状态机。

### 3.1 发布与准入

保留既有 `validate_release()`、`build_upgrade_plan()` 合同，扩展经宿主批准的 bundle：绑定前代/目标 release_id、3 组件精确身份、变更组件 archive digest/size/portable identity、兼容性证据、回滚可读性、最低 updater 版本、预计 runtime 合同、确定的媒体策略。请求仅为 PREPARE/INSTALL 与批准发布标识；不能透传命令、路径、设备或 URL。实际运行与批准前代不符、材料不可证、重复授权或不支持的运行合同变更一律停服前拒绝。

首版建议仅接受镜像变更及已有原语支持的动态绑定变化；若 `runtime_contract_action=UPDATE` 包含任意 compose 路径、服务 owner 等拓扑变化，或只有合同变化无组件镜像变更，明确拒绝，不默默 KEEP 也不扩大范围。通过明确的字段级 allowlist 区分支持的 binding mode 变化与未知拓扑变化。版本/同标签但不同内容必须以 digest 与实际身份判断。整套发布成功后持久记录 accepted release_id、精确组件身份、合同及事务结果于同一个原子权威记录；若需要其他文件，均为幂等可重建投影，不产生第二提交事实源。

### 3.2 介质与容量

| 变更集合 | 介质 | 执行 |
|---|---|---|
| Broker + Manager | LOCAL_ONLY | 本机逐动作动态测量；保留前代镜像与受影响数据恢复点 |
| Broker + HA | USB_REQUIRED | 绑定符合 16GB/14GiB 规格的原盘；HA 目标/前代归档与静止备份验证 |
| Manager + HA | USB_REQUIRED | 同上 |
| Broker + Manager + HA | USB_REQUIRED | 同上 |

不变组件允许因共同 owner 和依赖停启，但不替换镜像。HA 不能要求内盘同时容纳两版；前代归档、静止备份及可验证恢复点先完成，记录释放意图，核对实际删除，再测可用字节，才导入目标。Broker/Manager 可保留前代镜像，空间不足必须在安全停点停止或自动恢复，不能依赖固定 T1 余量。每动作测量目标文件系统的实际可用容量，按真实归档、导入解包、静止备份、恢复 staging 和必要保留量分别计算；禁止以单一 `2 * bytes + 64MiB` 公式作为全程证明。不得删除 U 盘用户数据，不强制格式化合格 U 盘。

### 3.3 唯一持久事务与启动保护

`stack-upgrade.json` 记录 schema、tx/release_id、前代/目标完整组合、媒体标识、阶段、操作意图与已观察事实、已动集合、各目录独立恢复日志、冻结必检项、重试预算、终态及独立收尾状态。不落盘凭据、密钥原文；备份为 root 保护的数据材料，不对外公开。每次落盘使用临时文件、fsync、rename、目录 fsync，按事务与阶段验证转移，失败后不能用旧日志覆盖新数据。锁使用现有宿主 state-root 目录 flock，四个旧账本加 Stack 共五文件。读取损坏账本、未知状态、多活动事务一律禁止新事务并保留恢复责任；状态检查与认领须在同一锁窗口，避免递归获取同一非重入锁。旧 HA 容量不足可替换仅限自己且未产生恢复责任时；Generic FAILED_EMERGENCY 不能被视作可开新事务的健康终态。

三项 ExecCondition 统一感知 Stack 与现有单组件：Broker 启动、Services 启动、Broker 证书生命周期。启动许可绑定 tx、动作、期望镜像合同，采用 root 私有稳定 inode、flock 活锁与 /run 生命周期；不能仅凭残留文件或 tx 字符串放行。校验 PID 死亡、同 boot SIGKILL、重启、错误 tx、错误阶段和过期许可。不得重复创建/持有目录锁导致 ExecCondition 自锁。Stack 活跃时由 Stack 独占恢复；非活跃时保留 BOTA-09.2 的 HA/Broker 分派语义，正常 admission 仍严格。Stack 开机恢复仅在经过特定恢复入口、精确事务和组件健康核验时允许全局 systemd starting，不绕过业务验收；startup/retry 重叠使用同一互斥，busy 只为暂时无工作。

### 3.4 阶段与中断恢复

| 阶段 | 持久事实、动作及失败处理 |
|---|---|
| S0 DISCOVERED | 校验发布、前代、兼容性和介质；在线无副作用 |
| S1 PREPARE_REQUESTED | 锁内跨账本准入、绑定目标与前代、记录实际运行基线 |
| S2 STAGING_MATERIALS | 动态测容、准备非 HA 目标镜像与 HA 原盘两归档；未完成可重试或安全撤销，旧栈仍在线 |
| S3 READY_TO_INSTALL | 材料与用户提示就绪；等待单次安装意图；重复点击不得产生新事务 |
| S4 INSTALL_REVALIDATING | 重核运行、介质、授权、证书空闲、配对窗口、数据/收数证据；禁止受影响用户写入口，无法保证则不得停服 |
| S5 QUIESCED_RECOVERY_POINT | **第一次停服前** fsync 恢复责任与前代启动合同；静止所有必要写入方、备份实际受影响目录并验证；任何备份失败自动启前代并验健，不留停机 |
| S6 CUTOVER_EXECUTING | 按 Broker→Manager→HA 的组件变更合同推进；先记意图后做动作再核对事实。若为避免内盘不足需在 Manager 绑定前准备 HA 镜像，必须明示该准备动作的恢复责任和实际依赖顺序，不能与固定安装顺序冲突。共同 Services owner 允许一次启动；Broker 独立门仅验证当时可观测的本地/安全事实，不要求已停 Manager/HA 运行。不产生组件提交终态 |
| S7 STACK_ACCEPTANCE | 按冻结 Q1–Q3 裁决；PROVEN_FAIL 自动回滚，EVIDENCE_UNAVAILABLE 有界补验；先持久计数再执行探针。重启时不能复用旧容器/旧 boot 收数证据冒充新运行事实 |
| S8 ROLLING_BACK | 先停所有相关写入方；按已动集合 HA→Manager→Broker 恢复镜像绑定和受影响数据；目录交换需辨认动作已发生。若原盘缺失且前代 HA 镜像/数据必须从原盘恢复，保持 RECOVERING/RECOVERY_MEDIA_REQUIRED；保留备份并提供明确插回原盘提示。能安全恢复的独立服务按依赖恢复，不把部分恢复报告为终态 |
| S9A COMMITTED | 仅整套适用项通过后原子写入 accepted release 和终态，重启后只做收尾，不再自动回滚或覆盖新写入 |
| S9B ROLLED_BACK | 仅完整前代组合与必要业务、数据验健后原子持久化，才报告 FAILURE；收尾不重放恢复 |

S5→S6、旧 HA 镜像实际删除、整套持久提交分别为三关键时刻。区分“意图已记录”与“动作已发生”，不能仅以 phase/authorization consumed 推断。重新启动任何曾停服务都可能写数据，即使镜像未变；依据影响与写入事实选择备份和恢复，不能只按镜像变更集合回滚。如果保留组件在试运行中可能产生不兼容持久修改，必须纳入恢复点或先禁止相关操作。S4 至终态前涉及用户配置、配对、凭据的入口必须实证受约束，已确认修改不可因回滚消失。遥测按维护窗口和既有补传策略处理，不许诺无条件零丢失。

### 3.5 Manager 数据快照和恢复

原稿拟纳入 `/var/lib/greenhouse-manager/manager` 与 `/var/lib/greenhouse-manager/n3w`。实施前按实际 compose、所有写入方与 SQLite WAL/SHM 合同核对，不依据路径名字臆断完整覆盖。静止后校验目录权限、文件类型、数据库及清单；同文件系统 staging，fsync 后验证；以 `renameat2(RENAME_EXCHANGE)` 发布每个目录并记录 inode/device。两个目录不是天然一个原子交换，必须保持所有写入方停止直至二者全部 PUBLISHED 且验证通过，按每个目录持久进度续办。崩溃发生在交换与日志之间，识别 live inode 已为 staged inode，不再次交换；一旦恢复发布后绝不二次覆盖后续合法写入。明确失败清理只限事务拥有的 staging；保留备份依既定策略。复用最新 Broker 备份防护及 HA 发布原语，必要时抽取小型共享帮助函数；不要为了统一而全面重构。

## 4. 按实际影响验收（V1.3 §6）

| 问题 | 核心证据 | 裁决 |
|---|---|---|
| Q1 装对了吗 | 三组件目标/保留身份、运行合同、单实例、预期挂载和 volume 集合；保留组件不得被意外替换 | 必检 |
| Q2 功能恢复了吗 | 受影响路径的 Manager→Broker→HA 新运行实例收数；正常静默使用安装前已确认的等效自检；被重启应用的可用性；Broker 变更时安全认证与监听合同 | 按影响启用；有效证据不重复探测 |
| Q3 数据还在吗 | 受影响目录/挂载与静止前冻结的历史、配对与 DynSec 语义；无历史的合法基线不构成失败 | 按影响启用；运行时证据不以停服期文件 hash 等同判断 |
| 观察与辅助诊断 | 日志、显示、详细进度、附加查询 | 非核心，失败仅降级 |

停服前冻结适用项、观察方法与允许等效方法。Broker 阶段门与最终整套门不同：前者只能证明当时可验证的镜像、监听、安全或静止数据事实；不可调用要求 Manager/HA 同时在线的完整单组件验收。最终先自然收数/隔离自检再必要主动 MQTT 探针，避免同 client_id CONNECT 踢掉真实连接；探针后若需要检查服务恢复，应使用既有有界会话恢复方式。沿用 HA pre-R9 证据加固；不能把所有探针异常视为 PROVEN_FAIL，也不能把附加观察正常视为业务 PASS。仅核心失败或核心证据补验耗尽才触发回滚。重试次数是设计参数（建议沿用原稿 3 次上限并验证按项/按事务定义），跨重启不重置。禁止对正常用户反复逐节点、逐诊断设重复否决门。

## 5. IPC、用户状态与收尾

保留现有 HA `status`/`status_with_version` response/1、/2 精确键和既有 HA 安装动作语义，不把 Stack 版本塞进 HA installed_version，也不让旧 HA 页面将 Broker/Stack 结果误显示为 HA 升级成功。新 `stack_status` response/3 为整套产品投影：active_scope（建议覆盖 NONE、MANAGER、HA_USB、BROKER、STACK）、事务标识与 release_id 的安全投影、phase/status、components_progress、terminal_outcome、recovery_required、脱敏 error_code。旧 Manager 仅在新操作明确不支持时回退，绝不能把 socket 超时或坏响应当作旧协议正常，绝不能在未知结果时重新提交 INSTALL。`submit_stack` 只接受批准 release_id 与 PREPARE/INSTALL；宿主独立查批准材料。

核心事务状态从单一权威记录读取，附加 installed_versions、介质/容量、百分比、诊断等逐项隔离异常，`status_detail_degraded=true` 不覆盖核心。旧账本终态与新活动账本共存，不能让陈旧 HA 终态覆盖 Broker/Stack；无活动时按明确持久序列/发布权威选择最新事务，禁止按文件存在优先级猜测。`FAILED_EMERGENCY` 不是产品 FAILURE，显示 RECOVERING 或诊断待恢复；如缺乏可读核心事实，显示状态暂不可用，不虚构终态。旧 response 的既有语义变更须配兼容测试和 UI 投影验证，不能只保持字段形状。

USB 业务终态与拔盘状态严格分离。LOCAL_ONLY 的 usb_eject_safe=null；USB_REQUIRED 在终态之后成功卸载并核对介质才为 true；卸载/诊断失败不触发业务回滚，自动收尾只重试未完成动作。旧稿 S9 直接置 true 与 IPC 章节冲突，必须纠正。停机前提示不要拔盘，过程展示真实阶段，不承诺固定时长。

## 6. 代码变更建议（尚未实施）

扩展 `n3w_t1_core_stack_release.py`、`n3w_t1_core_updater_v2_state.py`、`ha_usb_state`、`broker_state`、`ha_recovery_deploy`、`ha_recovery_startup`、`ha_ipc`、Manager `runtime/t1_ota_ipc.py` 及 CLI；systemd 两单元追加第三 OR 条件，保留已有两个 Broker drop-in。拟建 Stack 状态、协调、验收及 Manager 快照模块，按实际复用程度决定是否合并小模块；禁止孤立文件。实现应以最新原语接口和测试为依据，不将本设计的候选函数名当成已存在 API。

## 7. 发布范围与已批准的设计决策

1. 采用独立 Stack 协调、复用原语、整套唯一终态；仅支持明确镜像/绑定变更，不做任意运行拓扑更新。
2. 同意按真实数据影响确定快照范围，Manager 双目录恢复日志与用户写保护，不为所有未受影响组件强制复制数据。
3. 同意 Broker 阶段门缩至当时可观测事实，最终一次整套验收；共享 Services 的停启不得破坏已修复开机恢复语义。
4. 同意分组合实机验收与发布范围绑定：默认 Broker+Manager 限定范围，含 HA 的路径若拟对用户开放必须获得相应物理证据，不能以可选批次未执行却宣布全组合 CLOSED_PASS。
5. 同意非破坏性基线整合方式，并在真正可用工作树通过全仓安全扫描后归档两份审阅稿。旧文档不得覆盖最新 Broker 历史。

用户已批准 V1.1 设计和计划，MOTA-02 在 MOTA-01 基线整合、安全扫描、归档验证均通过后按计划启动。不访问备用 T1，MOTA-07/08 另行授权；不合并正式仓库、不发布。
