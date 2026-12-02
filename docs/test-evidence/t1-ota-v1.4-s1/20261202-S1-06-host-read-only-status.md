# PR #12 · S1-06 宿主只读状态

2026-12-02（新加坡时间）。源码 `1e7d65daf07e1ef02d5afe62b2c42eee4c6ae39a` / tree `9f7aaacdce384158fead5f7bc4ad0d9b87d3fdd7`，续接 PR 基线 `d949e063e3977689aec1b00525f8274c4f2e8ec5`。该基线 26 个 GitHub 工作流通过、2 个按条件跳过。

实现 [宿主只读状态合同](../../development/N3W_T1_OTA_V1_4_1_S1_06_READ_ONLY_STATUS_CONTRACT.md)。宿主 socket 沿用既有 peer UID，新增只读 schema。维护时可由有权限的本机操作员通过恢复包读取相同响应。对四份现用账本做验证及双读，分别输出活动组件和各组件的阶段、终态、恢复责任。容器列表只调用一次带时限的 Docker 只读查询。已记录 HA 介质资格及容量等待来自账本，终态仍明确标成 `EJECT_NOT_VERIFIED`。

## 本地验证

- 72 项定向用例通过，覆盖旧 HA IPC、实际 socket activation 测试进程、三组件交错、旧账本、脱敏、写锁持有、读取时账本变化、容器观测缺失和介质容量。CLI 和新请求复用相同投影。测试核对账本字节及目录结构保持，状态读取不调用 intent resolver 或主动探针。
- 云端 Debian 13、Python 3.12.14、pytest 8.4.2，干净 checkout。Manager 和 HA workflows 的源码测试清单加 Broker 兼容与 HA 精确工件 CI 合同，共 30 个文件，669 项通过、1 个冻结 HA 归档用例本地跳过。Compose config 读取测试仅在进程内将缺失的系统绝对路径映射到已安装的 Compose 客户端。
- Ruff 语法和未定义名称检查、CI 策略校验、仓库安全扫描及 Git 差异检查通过。从精确源码生成的恢复包支持 `--product-status`，在隔离 Python 进程以合成运行和账本输入执行成功。包 manifest SHA-256 `b7fb47889b72f7bc4458cb4b8c417c86d93049bb5e6796acebb8e943ff331aba`，PYZ SHA-256 `b6cd07cf73f1049f718c940d396d88244edba0dab66d28890898e678e481cf9d`。
- EV-20261202-015 绑定本地验证。范围为宿主只读入口，Manager 和前端消费、归档终态回读、USB 在位/卸载事实和统一写入口继续留在 S1-06。
