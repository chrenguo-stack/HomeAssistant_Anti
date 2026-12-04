# S1-06 备用 T1 真实 HTTPS 发布验签与自动准备入口

2026-12-04（新加坡时间）。Mac 正式签包为 `EV-20261204-008`。操作员上传候选和索引后，备用 T1 的已装 R2 HTTPS 客户端从 `/host/s1-06-test/` 直接读取索引、清单、两份签名与兼容性文件。索引和清单摘要与签包回执匹配，签名和兼容性验证通过。备用 T1 用同一数据和被改动一个字节的清单签名复测，验签器返回 `signed_release_signature_invalid`。镜像 URL 直接响应 HTTP 200。现场结果 `CHANNEL_VERIFY=PASS sequence=5 archive_http=200 bad_signature=REJECTED`，证据 `EV-20261204-009`。 [签包回执](20261204-S1-06-manager-mac-signing-preparation.md)

下一步从 Mac 将固定提交的 [宿主准备命令](../../../tools/execution_packages/n3w/t1_ota_s1_06/manager-https-sequence-5/prepare_on_spare_t1.py) 送入现有备用 T1 终端。命令绑定 SSH 主机指纹、R2 摘要、空闲事务、前代组合和实测运行绑定。它重核已发布签名、序号及兼容性，复查原高水位 `4`，并确认 Manager 恢复门禁。原信任和原 Manager 批准作为私有文件备份在 OTA 状态根下的 `s1-06-manager-https-seq5-predecessor/`。在现有 worker 与事务锁内登记最低序号 `5` 的测试信任及单一候选批准，一并读回确认。原生定时器负责下载、验证和暂存 TAR。命令只观测匹配的 `UPGRADE` offer 和已准备 TAR 摘要，实际安装由操作员在 HA 点击触发。

使用逐字节复现的 R2 PYZ 验证事务锁、受保护的权威文件和原批准读取器。隔离测试注入批准写入失败，确认原文件恢复，固定备份保持可读。重试成功，同一输入再次执行仅复用登记结果。测试使用模拟运行前代。证据 `EV-20261204-010`。备用 T1 的正式信任登记、定时器下载及准备、HA 一键安装和健康验收仍待执行。

## 宿主登记已完成，自动准备待诊断

备用 T1 回传 `HTTPS_APPROVAL_ACTIVE`，原测试信任和原 Manager 批准已备份在 OTA 状态根下的 `s1-06-manager-https-seq5-predecessor/`。入口随后在 120 秒的观测窗口内返回 `HTTPS_AUTO_PREPARE=PENDING`。此结果确认受保护的登记及批准已经写入和读回。定时器是否到达候选处理、TAR 当前状态和拒绝原因仍待取证。HA 升级尚未触发。证据 `EV-20261204-011`。

诊断顺序为现有定时器及服务日志、实机准备状态和已登记的批准。如果现场仍空闲，且缓存中尚无确切候选，可在同一文件系统的私有临时目录使用已装 R2 的 `_refresh` 单独运行一次准备逻辑，显式返回原定时器吞掉的候选异常。该诊断与真实候选目录及 OTA 账本隔离，结果不能记作定时器自动准备通过。
