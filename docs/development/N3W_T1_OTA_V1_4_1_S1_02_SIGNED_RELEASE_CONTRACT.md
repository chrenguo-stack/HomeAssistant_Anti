# V1.4.1 S1-02 D3 单组件签名发布合同

本合同适用于 Manager、Broker 和 Home Assistant。使用现有 [组合发布身份](../../tools/n3w_t1_core_stack_release.py) 和 [便携镜像校验](../../tools/n3w_t1_portable_image_identity.py)。已有 HA 签名发布格式及 HA 专用候选、准备和恢复判定继续使用原 schema。

## 签名数据

| 文件 | Schema 和约束 |
| --- | --- |
| 签名索引 | `gh.n3w-t1-ota-single-component-index/1`，字段为 `sequence`、`expires_at_unix`、`entries`。序号为正整数，必须达到宿主本地信任策略下限。每个条目包含 `component`、`release_id`、`release_path`、`release_sha256`。路径和清单摘要各自唯一。同一索引可公布多个独立迁移。 |
| 签名发布清单 | `gh.n3w-t1-ota-single-component-release/1`，字段为 `component`、`expires_at_unix`、`predecessor`、`predecessor_runtime_image_ids`、`target`、`archive`、`compatibility_sha256`、`minimum_updater_version`、`required_updater_capabilities`。两份组合身份均使用现有 stack release schema。索引条目的组件、目标 release ID 和清单原始字节 SHA-256 必须匹配。 |
| 目标工件 | `archive` 包含 `path`、`size_bytes`、`sha256`、`platform`。路径为限定相对路径。平台为 `linux/arm64`。目标组合以 `tar_sha256` 绑定工件，归档内容必须通过便携镜像校验并只能载入目标镜像引用。 |
| 兼容性复核 | `compatibility_sha256` 绑定由宿主独立验证的本地复核材料，覆盖前代到目标的兼容性及目标到前代的回滚。宿主当前 Updater 版本和能力必须满足清单声明。 |

索引和清单均使用现有信任策略的 Ed25519 公钥验证独立签名。签名覆盖原始字节。拒绝过期、重复字段、未知字段、非预期 schema 和未经签名索引绑定的清单。产品分发沿用受限 HTTPS 来源，缓存重核按本地签名材料进行。

前代与目标组合必须恰有一个组件发生变化，另两个组件记录完全相同。本合同要求当前执行原语保持运行合同一致。零差异、合同单独变化、多组件变化、同一镜像引用指向不同内容均拒绝。

## 本地重核

准备时保留签名索引与清单原始字节及各自签名，并用 `ReleasePin` 绑定索引序号、索引 SHA-256、目标 release ID 和发布清单 SHA-256。安装适配器在本笔事务锁内调用 `recheck_component_install`。本地材料齐全时可离线重核。

- 宿主使用当前本地信任根、有效索引序号下限、实际 Updater 版本和能力重新验签，核对准备时的发布绑定。
- 宿主从实际健康前代和接受记录核对组合。运行事实采用规范 JSON SHA-256，根字段为 `release_id`、`runtime_contract`、`components`，每个组件包含 `reference`、`runtime_id` 和 `platform`。目标前代与两个 peer 都必须和签名组合匹配。
- 宿主按组件规则独立核实兼容性、可信恢复材料和当前容量。调用方传入的事实必须来自宿主测量及本地可信记录。
- 使用同一个本地流重新校验目标工件的长度、摘要、镜像引用和平台。最后检查事务、发布绑定、安装意图 SHA-256、未消费状态和有效期。失败时直接返回，调用方在成功返回后才可消费意图或停服。

`t1-core-updater check-component-release` 是工程侧只读入口，使用显式选择的信任策略，从缓存目录读取 `index.json`、`index.json.sig`、`release.json`、`release.json.sig`，并校验指定镜像归档。它返回经过校验的工件和发布身份。组件引擎接入时仍须提供本地事务、运行事实、兼容性、恢复和容量证据。

## 回归覆盖

- 三组件合成签名清单使用相同入口。有效本地材料在网络调用被禁用时仍可重核。
- 签名、索引绑定、过期、组件差异、同名镜像、工件、实际前代与 peer、Updater、授权、恢复和容量各有拒绝用例。
- HA 旧格式继续经过现有验证、候选暂存和安装意图回归。Manager 和 HA 工程包包含共用验证依赖。
