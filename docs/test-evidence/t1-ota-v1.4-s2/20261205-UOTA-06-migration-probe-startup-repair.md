# UOTA-06 · 首次迁移 IPC 探针启动修复

2026-12-05（新加坡时间）。备用机完整探针的导入阶段耗时 4,178 毫秒，超过原 4 秒的子进程上限。同一 IPC 进程和宿主锁下，只导入独立底座的现场测量在 861 毫秒内成功。现场上一次尝试停在 `plan`，迁移授权未认领。 [备用机计时与停点](20261205-UOTA-06-spare-ipc-preflight-stop.md#备用机计时确认导入开销)

精确源提交 `b56285dc6229dc8a8e21b10326e2c68db9e85e04`，树 `068dd2611cf50256035fe6ec3e6f3a8b3e244b91`。迁移 PYZ 的入口识别 `--probe-updater-ipc` 后直接调用原底座的状态检查。其余命令进入原迁移执行器。IPC UID、进程与监听身份、状态判据和 4 秒门限保持原绑定。

```text
STATUS=REVIEW_ONLY
PHYSICAL_USE_READY=false
PRODUCTION_AUTHORITY=false
```

| 工件 | 精确绑定 |
| --- | --- |
| 修复迁移执行器 | `migration.pyz` SHA-256 `77d2a55556f080685d4df24f0f0adce044474be39577c90b2ae88df16de6c697` |
| 修复迁移 ZIP | `migration.zip` SHA-256 `c4f6ee067c7b16d0fbb8c092ece2c545364e9d24283dee0b39478c7874967b12`，迁移清单 `73d8a7c2ddb44c28d7b991ebab7be755ca324869a4fd40544066964f95659d1c` |
| 兼容前代 `0.1.0` | 内层 ZIP `f67895ae80b4b8eaf79cc2d8f3d55d42a3062c0598ad44cb2085b6c43ab8b55c`，清单 `505f30f7ea2195754b30c84d1c48400014202c3e4f6db171761f0429318c8786`。清单更新源提交，全部 13 件载荷字节与前一工件一致。PYZ `4ee7ae91f7d08012d9f164e7982da1403d57354e8b40b5da2b87f6553e628c4c`。 |
| 独立底座与冻结候选 | 独立底座 ZIP `83a469085a263adbba3f178932e3ade4fbafd26609f7b9ccf8aabb77fee9a9c2`。UOTA-05 候选保持源 `80e45af247bf260c2bd54e51acb7689a93d7bdeb`、原件 `15860198124` 与 PYZ `3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05` 的冻结绑定。 [UOTA-05 原件与验签](20261205-UOTA-05-exact-candidate-review.md) |

两次本地构建逐字节一致。独立读取器核对精确源码、两代普通包成员、12 件旧配套文件及冻结候选的原始签名。新增回归使用实际归档 R2、旧 Unix IPC、共享宿主锁和 UID 999，在固定时限内检查探针已使用底座并报告实际加载的模块。旧工件在新回归中被识别为仍在加载迁移模块。

修复提交的 461 项定向测试和 16 个断网场景均通过，包含首次迁移中断后的 R2 恢复以及冻结候选试运行失败后的兼容前代回退。

GitHub 独立复核与备用机只读 `plan` 按各自回执记录。现场迁移通过新执行器及清单重新绑定授权。后续签名试运行仍使用独立授权。

`TEST_EVIDENCE_IDS=EV-20261205-029,EV-20261205-030`
