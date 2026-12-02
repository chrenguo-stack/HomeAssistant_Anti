# PR #12 · S1-06 历史终态回读

2026-12-02（上海时间）。源码 `c007284f9c5e3e2f1da04c0c793758ef0dc6232e`，tree `8b24ad61a08fad8b7270b442258c924aeb76bf1d`。续接草稿 PR 基线 `d9aa61ff1b338156e323ac82b647a4b45eb9d937`，该基线 27 个工作流通过、2 个按条件跳过。

宿主 /2 状态返回各组件最近可验证的归档终态或明确不可用。现用账本、容器运行观测和介质信息独立。支持两种旧 Manager 格式、通用 V2、HA USB 及 Broker 格式。HA 归档中的活动准备记录被跳过。Broker 的准备拒绝保留原语义。Manager 通过原 HA Update 属性发布 /2，明确收到旧宿主拒绝格式时回退 /1。[状态合同](../../development/N3W_T1_OTA_V1_4_1_S1_06_READ_ONLY_STATUS_CONTRACT.md)

## 本地验证 · EV-20261202-019

- 90 项定向测试通过。覆盖五种归档格式、Broker 同秒后缀、跨组件隔离、HA 非终态记录、最新候选损坏或符号链接、归档并发变化、同秒结果冲突、写锁持有期间查询、旧协议回退及 HA Update 属性发布。查询前后账本及归档字节一致。
- Manager 全量回归 1553 项通过、1 项跳过。合并 Manager A-to-B 与 HA target-binding 的源码测试清单，去重后共 28 个文件，667 项通过、1 项跳过。冻结 HA 归档由精确 CI 提供。本地 Compose config 测试在测试进程内将系统绝对路径映射至已安装的 Compose 客户端。
- Manager Ruff、Python 语法检查、仓库安全扫描、证据台账、CI 策略和 Git 差异检查通过。精确源码构建的恢复包 manifest SHA-256 为 `32fd177736d8489974cb5a79e708eb11fbdd1f80ddf2ee330c130a0ff4b03aa8`，PYZ SHA-256 为 `711099f3e7561017fa456a0e1c0087ef2122ca0eec53ce1c36586ce1026699be`。包内隔离进程使用合成 legacy 归档验证 `--product-status-with-history`。测试初次借用 legacy 写入模块生成夹具，该模块未打包。改用直接构造既有归档格式后通过，源码与工件不变。

验证范围为本机临时账本、隔离进程、模拟容器响应与 MQTT。真实 HA 界面呈现、USB 在位和卸载证据，以及统一产品写入口继续留在 S1-06。本轮未访问物理 T1、板卡、USB 或生产环境，未合并或发布。
