# N3-W T1 OTA V1.4.1 · R9-03 统一候选冻结清单

2026-12-05（新加坡时间）。统一候选待正式冻结，状态页产品包已通过隔离安装验收。R9-02 收口提交 `5cbd738a9d18fc9c02bf983839cdcb16fc0c3342` / tree `5639ba598fb808d5ab9dfba4ebf0fb42948bd9f9`。本轮产品源码 `c79e0b9bf3f0e4a08bd9121bdc9e6003fb7a587f` / tree `dd1a10921b98aea4930c1d0bca6d5cff9f61bd77`。 [R9-02 隔离收口](../test-evidence/t1-ota-v1.4-s3/20261205-R9-02-confirmed-baseline-host-rollback.md) · [V1.4.1 架构与门禁](N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.4.1_20261130.md)

## 候选身份

| 组件 | 候选绑定 | 冻结前工作 |
| --- | --- | --- |
| Manager | `fresh-c79e0b9bf3f0`，工件 `15931799235`，ZIP `8de5e641fd4b708350ff63c37a47431fc3037952285025ed615cc346c8cb497d`，TAR `ea899108015053d80617de8001e9168895c4e4d8b5d4cb9a8fe2ad1b30a81320`，config ID `sha256:f925711782b5aa88f144c22dc9777bf394537283ddb8cb3a52939222c41a8252` | 真实 HA 已验证升级前网址，并在当前仓库记录的前代上完成一次精确 Manager 升级。签名发布以批准前代及兼容组合为准。 [原生构建](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47519471505/artifacts/15931799235) · [原生验收](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47538552943/job/145731381765) |
| Home Assistant | `2026.10.4-5881590f`，OCI manifest `sha256:5881590fca108a6e6b5eb9fff1718baeddda9d6dd5b52d1594e3386fe33b4d66`，config ID `sha256:59160fc724d82aa83186f577f46aa8c8abe40af4052502eb32b621943582a5f6`。现验重封装 TAR.GZ `3c9105d222a280a50fbbf99901e4383e593cb91ed3b9dd67aa39f0e7268a8782` | 原 Actions ZIP `13391983948` 已不可取。将通过冻结装载器的传输字节作为新绑定，按批准前代和兼容组合作正式验签。 [HA 传输复验](../test-evidence/t1-ota-v1.4-s3/20261205-R9-02-exact-input-recovery.md) |
| Broker | `2.1.4-5d96ab48`，OCI manifest `sha256:5d96ab48dab65f1198659af538139d999ab474dd78ee1c231ffff0f4d52552e0`，config ID `sha256:7242e9c4722390ce92de3f4a9fb4f21ae8b2d4ed27783f4613d431d128f3af3f`，TAR `e20fd5e3abbc9715d82a8f5d3821e746d71ef1b530e3b146053423e8bb133a8c` | 固定导出器重建的 27,893,760 字节与旧摘要逐字节匹配。按拟开放的 Manager/HA 同伴组合闭合兼容证据。 [Broker 目标清单](../../infra/n3w-t1/upgrades/broker-2.1.4.json) |
| Updater | `0.2.0`，工件 `15860198124`，外层 ZIP `1871eaf5b1ea3a52d2ecf2e85a4210b812ed6759f5a42dfc58e9d17a94c431ce`，PYZ `3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05` | 同时绑定恢复 ZIP 与独立底座 ZIP。签名复核按独立更新轴和批准信任根办理。 [独立验签证据](../test-evidence/t1-ota-v1.4-s2/20261205-UOTA-05-exact-candidate-review.md) |

独立状态页随同候选交付，包版本 `0.1.0+gitc79e0b9bf3f0`，工件 `15932247644`，ZIP SHA-256 `3b93f9b106a8d9cf04fe6f71a358c5879746d7475d7d26b4925fcd7341340c8e`，DEB SHA-256 `ac6e87c1d2c5d948d10f53c70311ab75d5f800e2cb9f13d9007d922066231eb0`。上一轮 Manager `fresh-323baf0a0916` 的验收记录作为历史比较值保留。 [宿主包与新版 Manager 证据](../test-evidence/t1-ota-v1.4-s3/20261205-R9-03-status-product-delivery.md)

历史 Manager A 重建镜像 `r9-02-a-b863ddd95909` 的用户确认范围为 R9-02 隔离前代。当前仓库生产参考组合为 Manager `fresh-5b32e1ae8210`、HA `2026.10.0-0c73235a`、Broker `2.1.2-3184566d`。备用 T1 历史记录采用另一产品组合，在 R9-04 以只读现场采样确认实际组合。 [当前生产权威](../../infra/n3w-t1/production/t1-core-stack-current.json) · [备用 T1 历史记录](../test-evidence/t1-ota-v1.4-s2/20261205-UOTA-06-spare-signed-trial-accepted.md)

2026-12-06 的签名前复核确认，冻结 Updater 会拒绝直接使用仓库参考发布的历史 Compose 路径。必须以获准的实际前代读回为准，并用批准的站点及受控签名入口完成正式绑定。 [签名前审计与交接输入](../test-evidence/t1-ota-v1.4-s3/20261206-R9-03-signing-input-audit.md)

同一批精确工件已完成离线签名与回下载验签演练。正式授权和信任根仍待绑定。 [离线演练结果](../test-evidence/t1-ota-v1.4-s3/20261206-R9-03-signing-input-audit.md#精确候选离线签名与回验演练)

## 冻结门禁

- [ ] 统一包含冻结工件、签名索引、每个获准的单组件迁移及确切前代。每条迁移声明另外两个组件的身份、兼容性及失败回退边界。实机预检使用同一套可核验输入。
- [ ] 核对 HA 新传输的正式签名绑定，以及 Manager 和 Broker 的批准迁移和回退清单。独立回下载复算 ZIP 与内部载荷，通过与设备信任根一致的验签。
- [ ] 确认部署方批准的独立 HTTPS 根网址及认证方式。实际安装包、独立读取、systemd 恢复及无效网址撤销已完成隔离测试。后续将真实用户网络入口、设备链接及同一系统服务纳入最终交付绑定。 [实验结果](../test-evidence/t1-ota-v1.4-s3/20261205-R9-03-candidate-preparation.md#独立状态页)
- [ ] 准备同一冻结候选的 R9-04 备用 T1 只读检查输入。实机写入、故障注入与发布仍在各自授权阶段执行。
