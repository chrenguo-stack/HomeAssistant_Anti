# N3-W T1 OTA V1.4.1 · R9-03 统一候选冻结清单

2026-12-05（新加坡时间）。冻结状态为待完成门禁。R9-02 收口提交 `5cbd738a9d18fc9c02bf983839cdcb16fc0c3342` / tree `5639ba598fb808d5ab9dfba4ebf0fb42948bd9f9`。验证产品源码 `323baf0a0916d5f3fe72af2b566ce7ba792bd6b4` / tree `f568a9e070c2cd411e81e6b2604e74fdc5dd6c89`。 [R9-02 隔离收口](../test-evidence/t1-ota-v1.4-s3/20261205-R9-02-confirmed-baseline-host-rollback.md) · [V1.4.1 架构与门禁](N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.4.1_20261130.md)

## 候选身份

| 组件 | 候选绑定 | 冻结前工作 |
| --- | --- | --- |
| Manager | `fresh-323baf0a0916`，新构建工件 `15931945546`，ZIP `ccc30849e927d48263ddddc81b7746f0d4ce8fe1c27d83f7ddfce8b8b802d8d3`，TAR `dd1ca761054bb8c772ad332a4b08c0276a35ec6317d396e1ace2f18eae3ea1db`，config ID `sha256:82db3d3b54ad8fb6d9942e006e823bd6bed89329b49701c27afb6b81889b1d53` | 以现行 Manager `fresh-5b32e1ae8210` 及其已记录同伴作为隔离前代，真实 HA 单笔升级已通过。按最终拟开放前代制作并独立验签发布清单。 [候选原生构建](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47517690743/artifacts/15931945546) · [精确候选验收](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47517900373/job/145667448679) |
| Home Assistant | `2026.10.4-5881590f`，OCI manifest `sha256:5881590fca108a6e6b5eb9fff1718baeddda9d6dd5b52d1594e3386fe33b4d66`，config ID `sha256:59160fc724d82aa83186f577f46aa8c8abe40af4052502eb32b621943582a5f6`。现验重封装 TAR.GZ `3c9105d222a280a50fbbf99901e4383e593cb91ed3b9dd67aa39f0e7268a8782` | 原 Actions ZIP `13391983948` 已不可取。将通过冻结装载器的传输字节作为新绑定，按批准前代和兼容组合作正式验签。 [HA 传输复验](../test-evidence/t1-ota-v1.4-s3/20261205-R9-02-exact-input-recovery.md) |
| Broker | `2.1.4-5d96ab48`，OCI manifest `sha256:5d96ab48dab65f1198659af538139d999ab474dd78ee1c231ffff0f4d52552e0`，config ID `sha256:7242e9c4722390ce92de3f4a9fb4f21ae8b2d4ed27783f4613d431d128f3af3f`，TAR `e20fd5e3abbc9715d82a8f5d3821e746d71ef1b530e3b146053423e8bb133a8c` | 固定导出器重建的 27,893,760 字节与旧摘要逐字节匹配。按拟开放的 Manager/HA 同伴组合闭合兼容证据。 [Broker 目标清单](../../infra/n3w-t1/upgrades/broker-2.1.4.json) |
| Updater | `0.2.0`，工件 `15860198124`，外层 ZIP `1871eaf5b1ea3a52d2ecf2e85a4210b812ed6759f5a42dfc58e9d17a94c431ce`，PYZ `3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05` | 同时绑定恢复 ZIP 与独立底座 ZIP。签名复核按独立更新轴和批准信任根办理。 [独立验签证据](../test-evidence/t1-ota-v1.4-s2/20261205-UOTA-05-exact-candidate-review.md) |

历史 Manager A 重建镜像 `r9-02-a-b863ddd95909` 的用户确认范围为 R9-02 隔离前代。当前仓库生产参考组合为 Manager `fresh-5b32e1ae8210`、HA `2026.10.0-0c73235a`、Broker `2.1.2-3184566d`。备用 T1 历史记录采用另一产品组合，在 R9-04 以只读现场采样确认实际组合。 [当前生产权威](../../infra/n3w-t1/production/t1-core-stack-current.json) · [备用 T1 历史记录](../test-evidence/t1-ota-v1.4-s2/20261205-UOTA-06-spare-signed-trial-accepted.md)

## 冻结门禁

- [ ] 统一包含冻结工件、签名索引、每个获准的单组件迁移及确切前代。每条迁移声明另外两个组件的身份、兼容性及失败回退边界。实机预检使用同一套可核验输入。
- [ ] 核对 HA 新传输的正式签名绑定，以及 Manager 和 Broker 的批准迁移和回退清单。独立回下载复算 ZIP 与内部载荷，通过与设备信任根一致的验签。
- [ ] 确定独立状态页的产品接入地址、授权访问方式和持久部署单元。升级前在真实用户入口提供稳定网址，并复验 Manager、HA、MQTT 停止以及宿主 IPC 暂不可用时的行为。认证 TLS 接入、独立读取与 systemd 恢复已通过隔离验证。 [实验结果](../test-evidence/t1-ota-v1.4-s3/20261205-R9-03-candidate-preparation.md#独立状态页)
- [ ] 准备同一冻结候选的 R9-04 备用 T1 只读检查输入。实机写入、故障注入与发布仍在各自授权阶段执行。
