# R9-03 · 签名前工件与前代审计

2026-12-06（新加坡时间）。从 `a57022fb4798a497aaec590d22f35df94b1b249a` 继续，产品源码仍绑定 `c79e0b9bf3f0e4a08bd9121bdc9e6003fb7a587f`。审计使用工程证据目录中的冻结 Updater 0.2.0。 [统一候选冻结清单](../../development/N3W_T1_OTA_V1_4_1_R9_03_FREEZE_CHECKLIST_20261205.md)

## 可交给签名方的工件身份

| 对象 | 本轮确认 |
| --- | --- |
| Manager `15931799235` | GitHub 工件仍可用，外层 ZIP 摘要与绑定匹配。内层 TAR 和实际容器 ID 沿用精确候选原生作业的回下载验收。 [精确候选作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47538552943/job/145731381765) |
| HA 重封装与 Broker TAR | 冻结镜像读取器再次验证了各自准确长度、SHA-256、镜像标签、平台及 rootfs 层身份。HA 使用已核验的重封装字节。 |
| 独立状态页包 `15932247644` | GitHub 外层 ZIP 仍可用。重新复算已回下载的 Debian 包，SHA-256 与冻结清单候选值匹配。 |
| Updater `15860198124` | GitHub 外层 ZIP 仍可用。重新复算恢复 ZIP、独立底座 ZIP 及实际 PYZ，两个包的 ZIP CRC 与完整载荷清单均通过。 |
| 历史备用机 Updater 签名 | UOTA-06 的原始 Ed25519 签名独立验证成功，但时效校验返回 `signed_release_expired`。历史签名和已消费授权只用于追溯。 |

[结构化审计结果](artifacts/r9-03/signing-input-audit.json) · [历史备用机签名](../t1-ota-v1.4-s2/20261205-UOTA-06-spare-field-signature-verification.md)

## 前代组合和签名范围

- **仓库参考组合 1.0.0。** 归档的 Compose 路径为 `/opt/HomeAssistant/infra/n3w-t1/production/docker-compose.yml`，冻结校验器比较的路径为 `/etc/n3wfc4/docker-compose.yml`。用归档发布记录直接计算运行绑定会返回 `signed_release_accepted_predecessor_drift`。在仅用于比较的模型里改用冻结路径后，替入 Manager 构建 ID `80d34358…` 与历史实机运行 ID `228a42a8…` 会得到两个不同的运行绑定摘要。两个模型都没有作为正式签名输入。 [仓库参考发布](../../../infra/n3w-t1/releases/1.0.0/release.json) · [构建与历史运行 ID](../../../infra/n3w-t1/production/t1-core-stack-current.json)
- **Manager。** 冻结单组件计划确认新候选只修改 Manager，HA、Broker 与运行合同保持原值。原生隔离验收支持这一组合形状。正式清单仍需目标设备已接纳发布和同一快照内三项实测运行镜像 ID。
- **HA。** 仓库参考将 HA 标为 `legacy_static`，冻结运行门禁拒绝从该模式进入前代释放。把镜像升级和 Compose 绑定变更塞入同一笔签名发布也会被单组件签名契约拒绝。备用机历史已运行本轮 HA 目标标签，适用发布须以经批准的现行组合和待迁移目标判断。
- **Broker。** 候选字节明确，待批准的 Manager、HA 同伴和实际 Broker 绑定模式需进入正式迁移审查。Broker 保留自身冻结的回退逻辑。

## 签名交接所需输入

1. **部署方。** 批准的独立 HTTPS 根网址、访问策略和网关入口。提供配置或控制台入口即可。
2. **前代批准方。** 拟开放的单组件迁移，以及获准使用的、同一读回快照中的已接纳 Stack release（包括 release ID）、三个实际 Docker 镜像 ID、Compose 路径及三项绑定模式。历史快照保留其采样时间。签名前还要确认业务通道和当前索引高水位。
3. **签名方。** 使用各自受控的业务和 Updater 信任根。批准清单锁定实际前代、目标工件、兼容性摘要、正式序号与有效期。私钥留在签名端，复核回传原始签名索引及清单、分离签名、公钥指纹和回下载信息。
4. **独立复核。** 用固定信任根复核签名及序号，重新下载核对外层与内部字节。全部门禁通过后冻结 R9-03，随后执行 R9-04 只读预检。

本轮完成签名前材料归档。正式站点、目标设备批准快照及受控签名入口仍待提供。

`TEST_EVIDENCE_IDS=EV-20261206-001,EV-20261206-002`
