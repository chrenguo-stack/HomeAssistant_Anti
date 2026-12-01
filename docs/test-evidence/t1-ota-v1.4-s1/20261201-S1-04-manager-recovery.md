# S1-04 Manager 数据范围与恢复

S1-03 出口由 EV-20261201-021 验证。S1-04 从 PR #12 的 `dcf563dc50f3c7d39f0285656255be45d8fb20d0` 开始。本检查点涵盖 Manager 安装认领之前的数据与写入者校验。

## 已核对的数据与写入者

- 生产 Compose 源文件中的 Manager 有两个可写 bind mount，分别是 `/var/lib/greenhouse-manager/manager` 和 `/var/lib/greenhouse-manager/n3w`。前者容纳配对与历史共用的 SQLite 库，后者容纳回放、Relay 授权、信任与凭据生命周期数据库，以及 Relay 密钥目录。信任和凭据生命周期数据库的默认路径由 Manager 的 Settings 提供。静止备份需要纳入这些目录中的 SQLite 伴随文件与密钥资料。
- Manager 与 HA 由同一个 systemd 应用服务停启。HA 使用自己的持久目录。Broker 由独立服务管理。Manager 恢复需要保留两个 peer 的镜像身份和各自数据。
- 认领前对照渲染后的 Compose 和运行中 Manager 的持久路径、可写 bind mount、只读容器根文件系统和重启策略。运行中的其他 Docker 容器若通过可写挂载覆盖 Manager 数据目录、子目录或上级路径，拒绝认领。只读观察挂载仍可用。此校验覆盖 Docker 挂载，宿主侧写入约束与停服后复核属于后续恢复实现。

## 本地验证

源码提交 `573e71ac688093520fd000fa7b209e92ab304ddd`，tree `0811b704ab474dfebfa73fa41c92be73f125bf2d`。

- 7 项定向用例通过。合法布局从 Generic V2 plan 入口通过。挂载遮挡、额外可写挂载、运行中来源或数据库路径漂移、第二个可写容器和自动重启，从 Generic V2 apply 入口在任何账本认领与停服前被拒绝。
- 从 Manager 和 HA 工作流收集的本地源码回归共 27 个测试文件，595 项通过。冻结 HA 工件用例在本地跳过，由 GitHub Actions 提供工件。
- 使用合成环境值运行 Docker Compose v2.40.3 的 `config`，确认当前 Manager 布局可被新校验识别。该命令仅渲染配置。

EV-20261201-022 记录此检查点。下一步是用静止和动态容量证据建立恢复点，将备份发布和恢复进度写入现有 Generic V2 账本，然后接入开机和定时补验。S1-04 出口尚未验收。
