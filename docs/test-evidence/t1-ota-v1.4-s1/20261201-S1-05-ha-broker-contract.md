# S1-05 HA/Broker 定向契约验证

S1-04 源码级出口证据为 EV-20261201-029。S1-05 从 PR #12 的 `15aa8300f01cfc2de6a305fa4b4a78fea66153c2` 接续。

## Broker 准备拒绝与已接受的安装失败

源码 `f09f8e1aec251f1f91208f83f1796dd5acc3864f`，tree `f346b55bb66cb53dede92cf3cd33c96780f1f85b`。

- Broker 的 PREPARE 结果和状态区分 `B2R_PREPARE_REJECTED` 与 `B10B_ROLLED_BACK`。容量不足、摘要不匹配、装载出错，以及 B1/B2 中断都产生前者。准备未认领即遇到无效清单、本地签名拒绝或锁忙时，调用返回 `PREPARE_REJECTED`，无需新建账本记录。CLI 返回非零退出码，脱敏原因保存在响应中。
- 已持久化的准备拒绝记录不含 INSTALL 授权，也没有停服、恢复数据或目标写入。共享锁将该 Broker 记录判为已结束的准备。之后的新准备会归档原记录并获得新的事务标识。已有合法历史回滚记录继续可读。
- INSTALL 阶段的恢复要求账本已记录授权认领、消费和有效摘要。安装接受后，停服后的空间不足仍恢复旧版并写 `ROLLED_BACK`。伪造阶段但缺少持久授权摘要的记录不会触发恢复写入。
- 启动与定时接管保留原有 HA/Broker 分派。后续检查点处理持久三值验收、组合重核，以及相应的持续补验。此检查点使用隔离宿主模拟。

126 项 Broker 与签名定向测试通过。初次定向回归有 1 项断言需要与已有 `signed_release_` 错误码前缀对齐。最终完整源码回归涵盖 28 个文件，618 项通过、1 项冻结 HA 工件用例在本地跳过。证据为 EV-20261201-030。

## Broker 准备拒绝的精确包 CI

验证 head `983583df1d5933c1803f612c2cb7ec2f7ecc63c1`，tree `e4696f249e894c23008d0aadf34ee68c8974f390`。源码和测试与本地通过的 `f09f8e1aec251f1f91208f83f1796dd5acc3864f` 一致。

- Manager 的 source、exact-manager-slice、KF-144 successor package 和 pre-U1 V2 simulation 均通过。[Manager A-to-B](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46655725764)
- HA 的 source 和 exact-binding 均通过，冻结工件用例在 exact-binding 中通过。独立 HA exact-artifact 作业跳过。[HA target-binding](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46655726090) · [独立 HA exact-artifact](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46655726002)
- 当前权威、仓库安全、快速源码与精确闭环、部署门禁检查通过。本地从两种 Manager CI 模块清单构建的独立 pyz 都验证了 Broker 无效清单返回 `PREPARE_REJECTED`。作业编号和工件摘要由 EV-20261201-031 归档。

S1-05 接续 Broker 持久三值验收和安装前的完整组合重核。
