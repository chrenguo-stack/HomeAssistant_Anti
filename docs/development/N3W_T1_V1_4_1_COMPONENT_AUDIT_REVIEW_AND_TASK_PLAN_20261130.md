# T1 OTA V1.4.1 三组件审计复核与后续任务计划
2026-11-30 · 独立源码复核 · 供 S1 主计划修订使用

**复核结论**　原审计 D1–D10 的主要方向成立。可接受为改造依据。进入产品代码调整前，需要把下面的补项写入现有 S1 工作包，绑定可执行候选。当前没有三个组件符合 V1.4.1 的验收结论。

## 依据与边界

| 用途 | 固定依据 |
|---|---|
| 受审报告 | [审计 dacd9ada](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/dacd9adad33a1f150b0caa2816af1e07a204d509/docs/development/N3W_T1_V1_4_1_COMPONENT_IMPLEMENTATION_GAP_AUDIT_20261130.md)，分支头与来件一致 |
| 产品合同 | [V1.4.1 efd9865e](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/efd9865e34d16a748b079d99735e72054912a9e0/docs/development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.4.1_20261130.md)，重点为 §§2.2–2.5、3.1、4–6、8、9.2–9.3 |
| 源码及测试样本 | [PR #12 候选 a93987d2](https://github.com/chrenguo-stack/HomeAssistant_Anti/tree/a93987d29254470770949f13c435382611190f48) |
| 任务编号 | [现有 S1 主计划](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a93987d29254470770949f13c435382611190f48/docs/development/N3W_T1_SINGLE_COMPONENT_OTA_V1_4_S1_STAGE_EXECUTION_PLAN_20261130.md)；其 V1.4 绑定待更新 |
| 历史证据 | [HA R8/A2 与 pre-R9](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a93987d29254470770949f13c435382611190f48/docs/development/N3W_T1_OTA_V1_3_R8_BASELINE_67698521_A2_VERIFICATION_AND_PRE_R9_HARDENING_20261128.md)；[Broker BOTA-09.2 S7](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a93987d29254470770949f13c435382611190f48/docs/development/N3W_T1_BOTA092_S6_ATTEMPT02_AND_S7_FINAL_CLOSURE_20261129.md) |

main 为 `36f9f344`，Current State/Index 仍未绑定 S1。PR #8/#10/#12/#13 为 draft/open，头与原审计一致。PR #13 所记 23 success、4 pending、4 skipped 是历史观察；本轮没有另查同一轮 CI。HA 的 408 passed/1 skipped 和 Manager 侧 35 passed 对应历史 A2；后者主要覆盖 HA 更新控制面，不能证明 Manager 自身 OTA。Broker 备用 T1 已有指定场景通过，远端 CI 记录为 deferred。历史 MOTA 相对 Broker 归档只多四份设计/计划文件。跨谱系比较应直接比对两端产品目录的 tree/blob、构建输入及打包清单，不能只看分叉分支的三点比较。

## 逐项处理

| 原项 | 复核意见与改动边界 | 定位 |
|---|---|---|
| D1/D2 | 关闭 legacy 发起新业务写入及通用引擎对 HA/Broker 的产品写入。保留只读历史解析、确有恢复责任的旧活动记录和三组件身份模型。把限制放到宿主写入口，检查 CLI、IPC、部署包和直接调用。 | [CLI](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a93987d29254470770949f13c435382611190f48/tools/n3w_t1_core_updater.py#L95-L175)；[目标解析](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a93987d29254470770949f13c435382611190f48/tools/n3w_t1_core_updater_v2_common.py#L160-L250) |
| D3/D6 | Generic V2 的同步异常回滚已有实现；进程消失时该路径不会运行。补 Manager 开机/定时接管、服务启动保护、持久三值判断及前代补验。恢复须读取当前绑定、镜像、服务和已完成的数据步骤。 | [V2 切换与异常处理](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a93987d29254470770949f13c435382611190f48/tools/n3w_t1_core_updater_v2.py#L455-L547)；[开机分派](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a93987d29254470770949f13c435382611190f48/tools/n3w_t1_core_updater_ha_recovery_startup.py#L1534-L1602) |
| D4 | legacy 与 V2 显式 rollback 都接受 COMMITTED。关闭这两条路径，并测试持久提交后执行器退出、结果展示或收尾出错不会重放回滚。 | [V2](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a93987d29254470770949f13c435382611190f48/tools/n3w_t1_core_updater_v2.py#L705-L719)；[legacy](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a93987d29254470770949f13c435382611190f48/tools/n3w_t1_core_updater_core.py#L396-L415)；[旧测试](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a93987d29254470770949f13c435382611190f48/tests/tools/test_n3w_t1_core_updater_a2.py#L747) |
| D5 | Broker 受保护阶段的 ExecCondition 依赖匹配事务号的普通文件。将许可绑定到当前活执行者和事务；覆盖同 boot 进程被杀、残留文件、错误事务以及合法恢复启动。 | [Broker 启动许可](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a93987d29254470770949f13c435382611190f48/tools/n3w_t1_core_updater_broker.py#L119-L155) |
| D7 | Broker 当前只返回 PASS/FAIL，正常 install 路径可以在同一循环连续耗尽预算。新版明确业务反例即恢复，暂缺证据才按冻结预算补验；前代另走持续分轮补验，详见下表。 | [引擎](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a93987d29254470770949f13c435382611190f48/tools/n3w_t1_core_updater_broker.py#L428-L498)；[判据](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a93987d29254470770949f13c435382611190f48/tools/n3w_t1_core_updater_broker_acceptance.py#L336-L527) |
| D8 | 复用签名原语。现有签名索引绑定单个 release，签名清单含 HA 专属字段和动作约束。按产品入口支持多候选展示、每次一个精确迁移；所有产品路径都要独立校验 PREPARE 和 INSTALL。 | [签名合同](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a93987d29254470770949f13c435382611190f48/tools/n3w_t1_core_updater_signed_release.py#L164-L231)；[签名测试](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a93987d29254470770949f13c435382611190f48/tests/tools/test_n3w_t1_core_updater_signed_release.py) |
| D9 | Manager 和宿主现有 IPC 是 HA 路径。产品状态先识别真实活动事务，再投影正确组件、进度、恢复及终态。兼容旧 HA 客户端、未知结果只查询；宿主在页面或 Manager 离线时继续。 | [宿主 IPC](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a93987d29254470770949f13c435382611190f48/tools/n3w_t1_core_updater_ha_ipc.py#L376-L404)；[Manager 控制面](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a93987d29254470770949f13c435382611190f48/host/greenhouse-manager/src/greenhouse_manager/runtime/t1_ota_manager.py) |
| D10 | 当前 Manager 目标明确声明 IMAGE_ONLY、无数据库或配置迁移。按此限定拟开放范围，核实新版试运行及共同服务实际可写的数据。存在影响时必须证明可还原；无法证明的目标在停服前拒绝。 | [兼容性材料](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a93987d29254470770949f13c435382611190f48/infra/n3w-t1/upgrades/manager-1cae18039eee-kf144-compatibility.json)；[解析合同](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a93987d29254470770949f13c435382611190f48/tools/n3w_t1_core_updater_v2_common.py#L228-L250) |

## 原清单需要补足的退出条件

| 优先项 | 源码观察及影响 | 应取得的证据 |
|---|---|---|
| Broker 准备拒绝 | 准备时空间不足走 B10B/ROLLED_BACK。现有测试同时断言回滚和零次停服。已接受安装后才出现的问题又有不同的恢复责任。 | 准备空间不足仅显示准备拒绝、旧服务健康。首次停服后空间不足，自动恢复并实证前代健康后才结束。[引擎](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a93987d29254470770949f13c435382611190f48/tools/n3w_t1_core_updater_broker.py#L240-L286)；[两种场景的原测试](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a93987d29254470770949f13c435382611190f48/tests/tools/test_n3w_t1_core_updater_broker_engine.py#L354-L390) |
| Broker 前代健康与重复停服 | 回滚尾部核对镜像/合同及 peer 后写 B10B；B9 重入又从停服开始。已有恢复记录可避免部分数据重复发布，但缺少独立的“前代已运行，仅待业务证据”续办。 | 将此列为假终态阻断。正式收数或受影响数据证据长期缺失时，保留服务及必要写保护，跨定时轮次和进程重启补验，不再停服、交换目录或重放授权。取得证据后只写一次终态。[回滚尾部](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a93987d29254470770949f13c435382611190f48/tools/n3w_t1_core_updater_broker.py#L606-L633)；[B9 重入](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a93987d29254470770949f13c435382611190f48/tools/n3w_t1_core_updater_broker.py#L711-L715)；[HA 可复用行为](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a93987d29254470770949f13c435382611190f48/tools/n3w_t1_core_updater_ha_recovery_startup.py#L1245-L1285) |
| 客户现场业务证据 | Broker 探针会读取配置中的 Manager/HA client_id，并用于主动 CONNECT；与在线生产客户端同名时有挤掉原连接的风险。CONNECT 及 HA HTTP 正常也不能单独证明一条正式消息已被接收。 | 按影响冻结最小检查；优先自然消息，必要时走预验的等效自检，证明实际链路且不抢占连接、不污染历史。匿名、错密码、错 SNI 等全量策略负样本在实验室保留。实质安全故障仍须拦截。[身份来源](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a93987d29254470770949f13c435382611190f48/tools/n3w_t1_core_updater_broker_acceptance.py#L239-L288)；[探针](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a93987d29254470770949f13c435382611190f48/tools/n3w_t1_core_updater_broker_acceptance.py#L367-L415) |
| HA 离线重核、三组件前代漂移 | HA 本地 pin 解析器接受带或不带 signed_index 的格式；这证明有兼容读取分支，端到端生产可达性须追踪。Broker INSTALL 停服前显式核对自身绑定及新旧镜像 ID。 | 缓存完整可信材料且有效时，断网可安装；旧格式无充分可信材料、签名/期限/授权不符、PREPARE 后任一 peer 漂移时拒绝。三入口均验证零差异、仅合同变化、多项变化、同名不同内容及已批准不可变引用。[HA 本地解析](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a93987d29254470770949f13c435382611190f48/tools/n3w_t1_core_updater_ha_ipc.py#L223-L260)；[Broker INSTALL](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a93987d29254470770949f13c435382611190f48/tools/n3w_t1_core_updater_broker.py#L319-L340) |
| 旧账本与跨事务数据 | 目录锁与跨账本检查已有基础。V2 跨账本读取校验 schema 后，准入主要按 status 判断终态；仅文件可解析不足以证明业务终态、介质收尾及实际组合一致。 | 未知、损坏、状态与阶段矛盾、多个活动账本、FAILED_EMERGENCY、仍有必要介质收尾时拒绝新写；保留 HA 合法容量特例。A 已提交→产生合法新数据→B 失败，B 回到含新版 A 的前代并保留该数据。[读取与准入](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a93987d29254470770949f13c435382611190f48/tools/n3w_t1_core_updater_v2_state.py#L80-L165) |
| 慢操作及成品可达性 | Docker、USB、数据库与启动的等待边界需逐阶段验证。宿主恢复 PYZ 使用显式模块列表。 | 用慢且有进展、真实无进展两类样本校准命令时限、无进展窗口、定时器与 systemd 外层时限。记录数据量、耗时和有效进展；不固定整笔时长。用最终 PYZ、systemd 单元、控制面镜像验证每个入口可达且权限正确。[恢复包清单](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a93987d29254470770949f13c435382611190f48/tools/n3w_t1_core_updater_ha_recovery_deploy.py#L88-L115) |

## 建议纳入现有 S1–S4 的任务

| 顺序 | 工作及完成条件 |
|---|---|
| S1-01 基线 | 在工作分支修订唯一活动计划、Current State/Index 和交接指针。分开记录架构 SHA、历史归档、执行候选 commit/tree、构建入口及适用 CI 状态，修正附录 SOURCE_BASELINE 的用途。逐项记录旧证据复用、重做或待验证；相关 CI 未决保留。 |
| S1-02 准入 | 完成 D1/D2/D8 和离线重核。使用共同准入规则分派 Manager Generic V2、HA USB、Broker 专用引擎；建立三条批准迁移正例及停服前拒绝反例。恢复旧事务与发起新安装分别测试。 |
| S1-03 事务 | 完成 D4/D5、所有账本锁内认领、终态与接管、历史兼容和安全收尾。并发、重复意图、提交前后中断、活进程许可和 A 成功/B 失败均须有正反样本。 |
| S1-04 Manager | 完成 D3/D6/D10。以本机恢复的 IMAGE_ONLY 目标为首个范围，按实际数据影响建立恢复点；验证正常提交、受控失败、首次停服/绑定切换/启动/提交边界中断、前代延迟取证。 |
| S1-05 HA 和 Broker | 分别出具组件报告。HA 复用 U0–U13B，定向验证绑定原盘、既有文件、大包、释放旧镜像后实测空间、缺盘续办、前代取证及 pre-R9 自然证据/无 sidecar 修补。Broker 修复准备语义、业务证据、B9 续办和 DynSec 数据保护。三组件按实际操作补慢速样本。 |
| S1-06 入口 | 接受一个被选组件和批准发布身份，检查/准备/安装及状态查询经过受限 IPC。测试重复点击、旧协议、页面断线重连、旧 HA 终态与活动 Broker/Manager 并存、查询无副作用。 |
| S1-07 实验室 | 固定候选 tree、归档实际 PYZ、目标镜像、签名清单和摘要；运行受影响单测、隔离 Docker、全仓安全扫描和适用 CI。对每条拟开放迁移分别证明成功、真实失败恢复、关键中断、其余两组件身份和受影响数据。连续独立事务使用代表性 A/B 即可。 |
| S1-08 归档 | 按组件和迁移记录源码、测试、精确工件、CI 和实机状态，列出仍阻止发布的路径。必要的备用 T1 实测按授权执行；待实机项不能计为通过。保留 R8/A2 和 BOTA-09.2 原证据范围。 |
| S2 / S3 / S4 | S2 单独验证 Updater/checker 签名自更新、互斥与自恢复。S3/R9 从普通用户入口在授权备用 T1 验证拟开放迁移和代表性断电/回滚，核对真实数据、服务与介质。S4/R10 按确认的支持矩阵整理合并与发布输入，分别履行合并、部署及发布授权。 |

本表为审阅建议；正式活动计划由 S1-01 统一更新。工程实施顺序不设定客户安装组件的先后顺序。本轮只进行了源码、测试文本及归档复核；未运行测试、轮询候选 CI、访问 T1 或执行部署。TEST_EVIDENCE_IDS=NONE_REQUIRED(只读审阅；无新测试或实机执行)。
