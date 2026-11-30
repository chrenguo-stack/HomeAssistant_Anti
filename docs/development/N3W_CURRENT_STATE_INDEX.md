## Current T1 Core Stack OTA authority index — V1.4 / S1 (2026-11-30)

- Current accepted stack authority: [t1-core-stack-current.json](../../infra/n3w-t1/production/t1-core-stack-current.json), product source `5b32e1ae82104a42f9e4e6907fe44d9172e87615`; Manager `local/greenhouse-manager:fresh-5b32e1ae8210`; Home Assistant `local/n3w-homeassistant:2026.10.0-0c73235a`; Broker `local/n3w-mosquitto:2.1.2-3184566d`; live state `APPLIED_ACCEPTED` (live upgrade accepted).
- Historical clean reference: source `24382caae4a1f5d459297f86e8d18f10a848ca64`; Manager `local/greenhouse-manager:fresh-24382caae4a1`.


- Product design authority: [T1 Core Stack OTA V1.4](N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.4_20261130.md), exact commit `338acf7c2b935a5643696363011c4b09585acc4b`, blob `ce0612ae183bb4ac315b528d90f1bdb9d7ea8c8e`. Approved and archived; not yet merged to main. The former V1.2 authority statement below is historical.
- Active task-chain authority: [S1 Single-Component OTA Stage Execution Plan](N3W_T1_SINGLE_COMPONENT_OTA_V1_4_S1_STAGE_EXECUTION_PLAN_20261130.md), exact blob `de861153e5040e64c922e942b9d9e5e088dd29f9`.
- Active coordinate: `N3W_T1_CORE_STACK_OTA_V1_4_S1_SINGLE_COMPONENT_CONVERGENCE / S1-01`; next task remains S1-01 until the execution source candidate is bound.
- Exact historical sources: HA R8 archive `676985216d6b653ff790d9f1109d0bc48ef15bf2`, HA product source `8bf8a94c071a0db2f6f9f2c12d2f5100b3dadd85`; Broker archive `bf98149da1c4d7cf997c87525fb76e7859825b15`, Broker product source `dc64425087557fa3d6c3d9e099aa6ba9b8fa980b`; retired MOTA history `f553c174a43f032bed00396e113a0598dc572cc8`.
- [V1.4 document PR #8](https://github.com/chrenguo-stack/HomeAssistant_Anti/pull/8) remains OPEN/DRAFT, not merged. Its documentation CI does not imply product test success.
- [Broker archive PR #7](https://github.com/chrenguo-stack/HomeAssistant_Anti/pull/7) remains separate and is not merge authority. MOTA implementation remains stopped; history is preserved.
- GitHub is the durable engineering workspace. A local Mac clone is not a prerequisite for remote Git review or CI. Local inspection is only required when local-only artifacts or environment state materially matter.
- S1 source integration candidate remains UNBOUND; main-only governance/security/evidence changes and HA/Broker source differences require candidate-level validation before product-source changes.

## Current T1 Core Stack authority index

### 2026-11-20 — T1 Core Stack OTA V1.2 architecture authority

- Product architecture: [T1 Core Stack OTA V1.2](N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.2_20261119.md). Implementation and live alignment are pending.
- Exact design source: [fixed architecture document](https://github.com/chrenguo-stack/HomeAssistant/blob/480afb109de59477b11f6d1cdf794f656eb39805/docs/development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.2_20261119.md),
  blob `82479d9723aace8555df0f24550c738b1074c977`.
- Transition evidence: [fixed handoff](https://github.com/chrenguo-stack/HomeAssistant/blob/b63f391ae6e087a648be17d3fac7dcaafcf6442c/docs/development/N3W_T1_CORE_STACK_OTA_V1_2_ARCHITECTURE_AUTHORITY_TO_MAIN_MERGE_NEW_CHAT_HANDOFF_V1.0_20261120.md).
- PRs #807, #809, #810 and #811 are open drafts. Their classification belongs to
  `N3W_T1_OTA_V1_2_PRE_ALIGNMENT_REPOSITORY_CONVERGENCE`, which starts separately.

### 2026-11-06 — PR #788 clean successor: mandatory-USB HA OTA R4 source converged

- The successor is based exactly on post-#797 main `a1f2b1e44eb02e4197b42818dafc1acfda9e26f6`.
- Current authority remains `infra/n3w-t1/production/t1-core-stack-current.json` at product source `5b32e1ae82104a42f9e4e6907fe44d9172e87615`.
- Accepted images remain `local/greenhouse-manager:fresh-5b32e1ae8210`, `local/n3w-homeassistant:2026.10.0-0c73235a` and `local/n3w-mosquitto:2.1.2-3184566d`; Live upgrade accepted.
- Historical clean reference remains `24382caae4a1f5d459297f86e8d18f10a848ca64` / `local/greenhouse-manager:fresh-24382caae4a1`.
- Historical R4 executable authority remains `506136a8f1fc42bb8788f8a3c0fae9220d689af4`; final historical docs head remains `5ad015c23b0522640c48a84b4da7e00507ee757b`.
- Forty-five non-overlapping R4 files are byte-identical to the historical authority.
- Four historical-package test files contain five successor-safe assertions that preserve current successor authority where applicable and prove fail-closed rejection of stale ancestry or USB-successor source drift.
- Twenty public-safe historical closure/architecture documents are archived byte-identically; the three current-state documents preserve both the R4 history and the already-converged #779-#787 successor line.
- The #797 P5 preauthorization successor remains fail-closed with `live_apply_authorized=false`; obsolete live-apply package state is not restored.
- Interrupted branch A is incomplete/redundant forensic evidence; interrupted branch B is incomplete and contains three stale-ancestry test assumptions, so neither is merge authority.
- Current production authority, compose, accepted images and live runtime remain unchanged.
- No T1 access, USB formatting, Docker mutation, service restart, live apply, credential mutation or board access occurs.
- Next gate remains `N3W_T1_HOMEASSISTANT_USB_MANDATORY_OTA_P5_R5_REAL_T1_READONLY_PREFLIGHT_20261106_01`, requiring separate explicit authorization.

## Task-navigation framework

- Governance authority: [STAGE_EXECUTION_PLAN_STANDARD.md](STAGE_EXECUTION_PLAN_STANDARD.md).
- Blank plan source: [STAGE_EXECUTION_PLAN_TEMPLATE.md](templates/STAGE_EXECUTION_PLAN_TEMPLATE.md).
- Current binding status: `ACTIVE_STAGE_EXECUTION_PLAN=UNBOUND`;
  `TASK_CHAIN_STATUS=FRAMEWORK_READY_TASKS_PENDING`.
- A future active stage plan will become the task-chain authority; this index and
  `N3W_CURRENT_STATE.md` will only point to the current coordinate on that chain.
- Existing technical authorities and `NEXT_ONE_GATE` records below are not changed by this scaffold.

## Historical index archive

Historical index entries prior to the 2026-11-20 T1 Core Stack OTA V1.2 authority index and 2026-11-06 PR #788 clean-successor summary above are archived verbatim (zero lines deleted) in:

- [N3W_CURRENT_STATE_INDEX_HISTORY_PRE_20261120.md](archive/N3W_CURRENT_STATE_INDEX_HISTORY_PRE_20261120.md)

Structured test and live validation records going forward live in:

- [docs/test-evidence/index.jsonl](../test-evidence/index.jsonl) (see [docs/test-evidence/README.md](../test-evidence/README.md))

Historical entries in `archive/` are read-only provenance and do not override the current authority index at the top of this file.
