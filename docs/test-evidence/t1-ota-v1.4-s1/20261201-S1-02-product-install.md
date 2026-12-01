# S1-02 三组件产品 INSTALL 准入验证

PR #12。源提交 `bf590cb1d54bbcaa45862de82c8f9b49267d9c5b`，tree `6259c66b190b78bfb638b3b38dbb4c6e5f63108d`。源增量始于 D3 归档 `23c750cd`。现有宿主路径及准备材料格式见 [签名发布合同](../../development/N3W_T1_OTA_V1_4_1_S1_02_SIGNED_RELEASE_CONTRACT.md)。

| 产品路径 | 离线正例 | 停服前拒绝 |
| --- | --- | --- |
| Manager Generic V2 apply | 读取受保护缓存和未消费授权，绑定当前组合和镜像后完成可模拟的升级事务 | 缓存缺失、签名错、peer 漂移、授权缺失/过期/错意图/重放、归档权限、容量、同名内容冲突 |
| Broker PREPARE / INSTALL | 准备时验证和载入精确归档，B3 冻结发布绑定，安装时重核签名和当前备份空间 | 无保护归档、旧 B3 缺发布绑定、签名替换、授权与事务不匹配、备份空间不足 |
| HA 准备及安装工作器 | 原工作器验证宿主准备记录与签名，使用已认证的模拟原介质归档和原有授权完成两种空间布局的安装 | 已准备后替换签名，结果进入复核，服务保持运行且授权未消费 |

共有 27 个源级回归文件执行，570 项通过、1 项跳过。覆盖 Manager 与 HA workflow 的 pytest 源级清单，并加入 Broker 引擎、账本、备份和组合发布回归。跳过项通过 HA exact-binding CI 提供冻结工件。Manager 冻结包模拟由 Manager A-to-B workflow 提供归档。两处冻结工件验证以确切 CI 结果为准。

运行环境为隔离 Cloud 工作区，Python 3.12.14、pytest 8.4.2、OpenSSL 3.5.7。使用 `umask 022`。Compose 渲染测试的 `/usr/bin/docker compose … config` 由进程内转接到 Cloud 的 `/usr/local/bin/docker`，仅使用测试配置，不调用 Docker daemon。涉及宿主、介质、服务停止和授权的产品路径测试均使用测试夹具。

EV-20261201-011 记录早先 HA target-binding CI 的 P4 只读包导入退化。导入移到写入口后，隔离包测试通过。EV-20261201-013 记录三项历史容量夹具在新准入层被拒绝。容量测试的夹具现从验签后开始，完整 HA 产品工作器测试实际校验合成 Ed25519 签名及被篡改的签名。

本记录覆盖 S1-02 本地出口验证。包 CI 待归档。实机部署、正式授权签发和发布属于独立边界。
