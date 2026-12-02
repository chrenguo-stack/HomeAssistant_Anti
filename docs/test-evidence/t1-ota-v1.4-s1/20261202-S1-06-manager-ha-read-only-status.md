# PR #12 · S1-06 Manager 与 HA Update 只读状态

2026-12-02（新加坡时间）。源码提交 `b584ccf6fc55cb6efaf5085ee2c4afdf2e912737`，tree `4f37dc8a6f43be4cbd38839a498e62092aee11ba`，续接草稿 PR 基线 `f60feb1d31aff0e2c012376ce8fc35728c00dbb4`。该基线 26 个 GitHub 工作流通过，2 个按条件跳过。

Manager 沿用现有 Unix 套接字读取并验证三组件状态，再通过现有 HA Update JSON 属性主题发布 `product_ota_status` 和 UTC `observed_at`。旧宿主、读取失败或无效响应触发保留属性清空。宿主账本不可用时，合法响应仍提供可独立观测的容器信息。旧 HA 状态、发现主题与控制行为沿用原有路径。保留消息代表带采样时间的快照，停机时仍可通过宿主命令查询。[状态合同](../../development/N3W_T1_OTA_V1_4_1_S1_06_READ_ONLY_STATUS_CONTRACT.md)

## 本地验证 · EV-20261202-017

- 定向测试 80 项通过。实际本机 Unix 套接字测试验证宿主和 Manager 使用相同 schema，读取不改变 HA 事务账本。模拟 MQTT 测试验证三组件属性、清空旧快照、HA 命令与发现保持兼容、读取不生成控制 intent。
- Manager 全量回归 1549 项通过，1 项跳过。首次运行使用相对 Python 模块路径，3 个在子目录运行的 CLI 参数测试无法导入依赖。复跑从 Manager 工作目录使用绝对源码路径，三项通过，源码保持一致。CLI 测试只检查帮助文本和缺失参数的拒绝。
- Manager Ruff、仓库安全扫描、证据台账验证、CI 策略校验与 Git 差异检查通过。

验证使用本地隔离进程、临时账本与模拟 MQTT，范围到 HA Update 属性发布。真实 HA 界面呈现、历史终态归档回读、USB 在位与卸载，以及统一检查、准备和安装仍待验证或实现。未访问物理 T1、板卡、USB 或生产环境，未合并或发布。
