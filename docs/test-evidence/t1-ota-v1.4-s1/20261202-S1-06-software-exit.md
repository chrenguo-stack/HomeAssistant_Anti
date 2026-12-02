# PR #12 · S1-06 产品操作与整盘拔除软件出口

日期 2026-12-02（新加坡时间）。远端 `main` 为 `92e90cb2a71e30a7d429538009fce5984a324c4c`。本轮从实施分支及开放草稿 PR #12 的 `34f15a352c7e2dfb4ffaa451ceafc19603538877` 续接。两项修复的精确源码为 `b5b9c76726bf80bf71a559ec69ea500c07b9a3bd`，tree 为 `17f0f3b52730a02e968fc6189aaf6b20460201f2`。

## 本地隔离验证 · EV-20261202-033

| 缺口 | 结果 |
| --- | --- |
| 普通用户的 Manager 与 Broker 操作 | HA 显示宿主批准候选的当前单项动作。经现有 Manager MQTT 和 Unix IPC 提交后，由宿主事务锁持久化，原有恢复定时器在没有前端连接时继续执行。两组件分别用合成签名发布完成 CHECK → PREPARE → INSTALL 与 COMMITTED，确认仍需各自绑定的一次性宿主授权。无效签名、路径注入、错绑授权、重复投递、换候选和中断重放均被拦截。 |
| 整盘安全拔除凭据 | 在合成 USB 拓扑与设备接口上验证终态绑定、全盘内核独占、同代文件系统核验、刷盘、USB 对象移除和消失后二次观察。错误事务、共享 USB 设备、外部或无法确认的挂载、设备忙、刷盘失败、代次变化、移除失败以及任一设备对象仍存在的路径均未签发凭据。读取拒绝跨启动和设备重现后的旧凭据。 |

- 宿主的 28 个源代码回归套件共 731 项通过、1 项跳过。使用本地容器客户端渲染合成 Compose 配置。精确源码的补充 IPC、签名候选及拔除回归 99 项通过。
- Manager 全量 1563 项通过、1 项跳过，Ruff 通过。用 Jinja2 3.1.6 渲染五种合成负载，覆盖新鲜、过期和缺失凭据，以及其它组件正在执行时的只读状态。
- 本地精确恢复包的 manifest SHA-256 为 `df031346ea89dba74ac9ab083c691e88377234fe3a231ff681424d616b0f9a6f`，PYZ SHA-256 为 `a430cd5bbe25ff95e21226ad063c2649be512de08560ffeec5556650a643fc21`。隔离 Python 可调用拔除命令帮助，包内包含意图与拔除模块，恢复重试单元可由意图账本触发。

[产品操作与拔除合同](../../development/N3W_T1_OTA_V1_4_1_S1_06_PRODUCT_ACTION_AND_EJECT_CONTRACT.md)

## 精确 GitHub Actions · EV-20261202-034

2026-12-02 19:03（新加坡时间）第三次复查，源码提交 `b5b9c76726bf80bf71a559ec69ea500c07b9a3bd` 的 27 个工作流通过、2 个按条件跳过，失败和待完成均为 0。

| 验证 | 作业及工件 |
| --- | --- |
| [greenhouse-manager CI](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46866156669) | scope `143407970208` 与 test `143408099411` 通过。固件跨语言作业按范围跳过。 |
| [HA target-binding](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46866156646) | source `143407969298` 和 exact-binding `143408672338` 通过。GitHub 工件 `15596546350`，ZIP SHA-256 `9113358c7925e021d7c4343cae52e8696a5de72a05ca1b59eccf8e73f00e629b`。 |
| [Manager A-to-B](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46866156634) | source `143407970489`、exact-manager-slice `143408796423`、KF-144 `143408796369` 与 pre-U1 simulation `143409763246` 均通过。KF-144 工件 `15596800490`，历史目标 slice 工件 `15595358786`。 |
| [独立 HA exact-artifact](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46866156631) | source `143407970674` 通过，冻结目标 exact-artifact `143408165695` 按条件跳过。 |
| 基线与安全 | [当前权威](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46866156137)、[公共仓库安全](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46866156099)及[快速源码与精确闭环](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46866156599)通过。 |

远端 ZIP 下载返回 HTTP 403。归档中的远端 ZIP 摘要来自 GitHub 工件元数据。本地恢复包摘要来自精确源提交的独立构建。

## 实机前停止 · EV-20261202-035

S1-06 的两项软件缺口均闭合。实机 T1 内核及 USB 桥的刷盘与移除行为、真实 HA 用户操作仍待单独验收。停止在 S1-06，S1-07 未开始。本轮没有访问 T1、板卡、USB 或生产环境，没有合并或发布。
