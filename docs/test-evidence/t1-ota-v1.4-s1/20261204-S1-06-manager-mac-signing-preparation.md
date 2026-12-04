# S1-06 Manager HTTPS 候选与 Mac 离线签包准备

2026-12-04（新加坡时间）。证据 `EV-20261204-005`。备用 T1 前代与真实 HTTPS 探测已记录为 `EV-20261204-004`。 [基线及探测](20261204-S1-06-spare-t1-https-readonly.md)

操作员从 Mac 导出了 Ed25519 DER 公钥。使用项目 `trust_key` 检查格式并复算 SHA-256，结果 `a81ab2c446f9fd160c090f97e3c08af88e85e25d8302d29351c978facdfbb425` 与操作员的独立 `shasum` 输出一致。

候选使用 Manager 原生 ARM64 工件 `15733014507`，绑定源码 `051ee767a901b52131386470ed8d5fa96a82d2f7`、组合 `0.0.6`、release ID `9368976c0ff9692e63859f365d2bde3782c29700e03f1b295bbda6b6aff2e29d` 和实测前代运行绑定。测试渠道使用序号 `5`，下限为 `5`，签名时钟起算有效期 24 小时。正式发布前再次核对备用 T1 基线和高水位。 [候选工件](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47130926214/artifacts/15733014507)

Mac 入口要求 Python 3.12、OpenSSL 3、原始 GitHub Actions ZIP 和签名方私有目录。它先校验公钥、ZIP、构建绑定、恢复清单与镜像 TAR，再调用既有离线工具签索引与发布清单。仅在私有临时副本中选择 OpenSSL 可执行文件。交付目录由既有工具在签名、兼容性和镜像内容复核成功后生成，只含六个网站文件。 [入口](../../../tools/execution_packages/n3w/t1_ota_s1_06/manager-https-sequence-5/build_on_mac.py)

隔离验收使用历史 Broker TAR 作为样本，并构造对应工件外层 ZIP。SHA-256 错误时拒绝。匹配后通过 ZIP、清单与 TAR 检查，签出并重新验证六个文件，拒绝覆盖既有输出。此前仅替换可执行路径的签包回归也已通过。该结果范围为本地签名入口验证。Mac 上的真实 Manager ZIP 复算、用正式测试公钥签包、发布、公钥登记和备用 T1 升级仍待执行。
