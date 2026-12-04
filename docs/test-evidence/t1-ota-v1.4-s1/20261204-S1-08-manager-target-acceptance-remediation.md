# S1-08 Manager 新版补验修复复核

2026-12-04（新加坡时间）。按主计划 v1.44 和 V1.4.1 §5.2 重验 S1-08 的 Manager 新版取证阻断。旧候选 `051ee767a901b52131386470ed8d5fa96a82d2f7` 上，临时读不到一个 A1 样本就回滚旧版。回归先在旧源码上证实连续补验、耗尽预算和持久记录的三项期望均未满足。 [原复现 EV-20261204-028](20261204-S1-08-stage-acceptance.md) · [V1.4.1 验收合同](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/efd9865e34d16a748b079d99735e72054912a9e0/docs/development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.4.1_20261130.md#52-验收三值裁决)

## 变更与验证范围

- PR #12 修复候选 `36e44d85cee08cc7423ca54e35cef0c05fcd1b35`，tree `65918b1f9f7a60795f07814a5fd91f1c9f1bdef7`。变更涉及四个宿主执行模块及四个回归文件。Manager、HA 与 Broker 镜像构建目录、构建工作流、部署配置、systemd 单元和各迁移清单在此差异中相同。当前包中的恢复 PYZ 需要按新源码取证。 [源差异](https://github.com/chrenguo-stack/HomeAssistant_Anti/compare/051ee767a901b52131386470ed8d5fa96a82d2f7...36e44d85cee08cc7423ca54e35cef0c05fcd1b35)
- Manager 正常启动新版后在现有账本 `VERIFYING` 阶段记录取证结果和预算。每轮取证前持久认领尝试次数。临时缺证据时保留新版、事务、同伴边界和恢复点，现有宿主定时器接续，最多 3 轮，间隔至少 30 秒。明确故障或预算耗尽后进入受控恢复，由前代独立补验继续负责证实回滚健康。提交后依照原有账本保护及签名发布投影登记事实。
- 恢复包新增只读能力入口 `MANAGER_TARGET_ACCEPTANCE_V1`，Manager 写入口在消费授权之前核对已装载的宿主保护支持补验。已有 `MANAGER_RECOVERY_GUARD_V2` 查询语义保留。旧账本缺少新版预算时继续走原有恢复路径。断电后的宿主生命周期继续受既有应用启动许可约束。
- 精确源码本地恢复包构建两次，输出逐字节相同。manifest SHA-256 `8412d3465506d92e3f3dd754f40d206dbcac606ac775348f1c719cc019b92cac`，PYZ SHA-256 `3130d35a65675e64b4d946ea11ecfc443a67425bfc96ac4ceb655906abfdb4d2`。两个包入口能力查询和五个 systemd 单元通过隔离验证，公共仓库安全扫描通过。

## 本地复核

- 最终源码以相对 `PYTHONPATH=tools` 运行 227 项定向回归通过，1 项 CI 环境专用的 Compose 用例未选择。覆盖一次缺证据后宿主定时器提交、按持久预算补验、取证过程中断、预算耗尽、证实故障、已提交保护、旧版恢复和已签名产品一键补验后写入新接受组合。历史 HA P3 模拟入口继续覆盖旧模板及回滚。
- 直接混跑源码套件时，基线和新候选均复现同样 10 项 Broker 签名验证 fixture 失败。顺序敏感的混跑结果分别为旧候选 742 PASS / 10 FAIL，首版修复候选 747 PASS / 10 FAIL，两组另有 2 项跳过、2 项未选。签名合同独立运行 97 项通过；各适用回归组及 CI 以实际结果归档。

- 首版修复 `a6a3da32` 的 HA 精确 CI 检出历史只读包加载失败，导致该轮 exact-binding 跳过。该入口使用历史自包含模块集合，Manager 数据依赖放在通用引擎的顶层导入会使历史包缺模块。用 CI 的相对 PYTHONPATH 在本地复现后，将导入下沉到 Manager 新版补验调用点。最终提交上的历史只读自包含包恢复通过。 [首版失败的 HA source 作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47312729878/job/144971904948)

- 最终候选分组执行，签名合同组 97 项通过，其余 OTA 引擎与 Manager 控制面组 660 项通过，共 757 项通过。两项本地跳过由 Docker image-ID 和冻结 HA exact-binding CI 负责。两项本地未选为旧 pre-U1 精确工件和需要指定 Docker 路径的 Compose 测试。
- 两次恢复包构建复核了同一组 13 个 payload 文件。相对前代仅 `ha-recovery.pyz` 字节变化，PYZ 内只有本轮四个宿主运行模块变化。镜像构建目录及生产配置、迁移清单的 Git trees 相同。历史四 ZIP 的原件校验继续绑定原组合，更新后的恢复包单独绑定新源码。

目前等候最终候选的适用 GitHub Actions 和上传恢复包回验。S1-08 状态为 `IN_PROGRESS_MANAGER_REPAIR_EXACT_CI`。现场部署、签名发布与实机验收仍按原边界，后续阶段指向 S2。

`TEST_EVIDENCE_IDS=EV-20261204-029,EV-20261204-030,EV-20261204-031,EV-20261204-032`
