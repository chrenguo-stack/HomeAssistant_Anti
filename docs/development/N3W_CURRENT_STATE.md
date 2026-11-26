## Current T1 Core Stack authority

### OTA product architecture — V1.2, 2026-11-20

[T1 Core Stack OTA V1.2](N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.2_20261119.md) is the product design authority for OTA implementation and acceptance.
The current executable OTA code and T1 runtime have yet to align with V1.2.

```text
CURRENT_T1_CORE_STACK_OTA_ARCHITECTURE=docs/development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.2_20261119.md
ARCHITECTURE_VERSION=V1.2
ARCHITECTURE_STATUS=PRODUCT_ARCHITECTURE_AUTHORITY
IMPLEMENTATION_STATUS=NOT_YET_ALIGNED
LIVE_RUNTIME_ALIGNED_TO_V1_2=false
NEXT_ONE_GATE=N3W_T1_OTA_V1_2_PRE_ALIGNMENT_REPOSITORY_CONVERGENCE
AUTO_EXECUTE_NEXT_GATE=false
```

PRs [#807](https://github.com/chrenguo-stack/HomeAssistant/pull/807), [#809](https://github.com/chrenguo-stack/HomeAssistant/pull/809), [#810](https://github.com/chrenguo-stack/HomeAssistant/pull/810)
and [#811](https://github.com/chrenguo-stack/HomeAssistant/pull/811) remain open drafts for later classification.
The earlier implementation and live-acceptance entries below remain historical evidence.
Their execution routes and authorization records do not carry forward into V1.2.

### Latest authority — 2026-11-06 PR #788 clean successor: mandatory-USB HA OTA R4 source converged

```text
AUTHORITY_STATE=HA_USB_MANDATORY_OTA_R4_SUCCESSOR_SOURCE_CONVERGED
CURRENT_AUTHORITY_MANIFEST=infra/n3w-t1/production/t1-core-stack-current.json
AUTHORITY_SCHEMA=gh.n3w-t1-core-stack-current-authority/2
CURRENT_REPOSITORY_PRODUCT_SOURCE_HEAD=5b32e1ae82104a42f9e4e6907fe44d9172e87615
CURRENT_REPOSITORY_MANAGER=local/greenhouse-manager:fresh-5b32e1ae8210
CURRENT_REPOSITORY_HOMEASSISTANT=local/n3w-homeassistant:2026.10.0-0c73235a
CURRENT_REPOSITORY_BROKER=local/n3w-mosquitto:2.1.2-3184566d
HISTORICAL_CLEAN_REFERENCE_SOURCE_HEAD=24382caae4a1f5d459297f86e8d18f10a848ca64
HISTORICAL_CLEAN_REFERENCE_MANAGER=local/greenhouse-manager:fresh-24382caae4a1
LIVE_DEPLOYMENT_STATE=APPLIED_ACCEPTED

SUCCESSOR_AUTHORITY_PARENT_HEAD=a1f2b1e44eb02e4197b42818dafc1acfda9e26f6
HISTORICAL_R4_EXECUTABLE_SOURCE_HEAD=506136a8f1fc42bb8788f8a3c0fae9220d689af4
HISTORICAL_FINAL_DOCS_HEAD=5ad015c23b0522640c48a84b4da7e00507ee757b
R4_IMPLEMENTATION_BLOB_PARITY=PASS
R4_TEST_SUCCESSOR_SAFE_FILE_COUNT=4
R4_TEST_SUCCESSOR_SAFE_ASSERTION_COUNT=5
R4_ARCHIVE_DOC_BLOB_PARITY=PASS
R4_ARCHIVE_DOC_COUNT=20

P4_SUCCESSOR_AUTHORITY_PARENT_HEAD=dcd295e7f31afc7fe23f67655516fe4b56594bca
P4_HISTORICAL_PACKAGE_REJECTS_USB_SUCCESSOR_DRIFT=true
P5_PREAUTH_SUCCESSOR_AUTHORITY_PRESERVED=true
P5_LIVE_APPLY_AUTHORIZED=false

INTERRUPTED_BRANCH_A_DISPOSITION=INCOMPLETE_REDUNDANT_FORENSIC_EVIDENCE
INTERRUPTED_BRANCH_B_DISPOSITION=INCOMPLETE_THREE_ANCESTRY_REGRESSIONS_FORENSIC_EVIDENCE
CLEAN_SUCCESSOR_BRANCH=integrate/n3w-pr788-clean-successor-20261106

CURRENT_AUTHORITY_MANIFEST_CHANGED=false
PRODUCTION_COMPOSE_CHANGED=false
PRODUCTION_MANAGER_IMAGE_REBUILT=false
LIVE_T1_RUNTIME_STACK_CHANGED=false
T1_ACCESS=false
T1_MUTATION=false
REAL_USB_FORMAT=false
REAL_DOCKER_MUTATION=false
SERVICE_RESTART=false
BOARD_ACCESS=false

NEXT_ONE_GATE=N3W_T1_HOMEASSISTANT_USB_MANDATORY_OTA_P5_R5_REAL_T1_READONLY_PREFLIGHT_20261106_01
R5_SCOPE=REAL_T1_READONLY_PREFLIGHT
R5_REQUIRES_SEPARATE_EXPLICIT_AUTHORIZATION=true
AUTO_EXECUTE_NEXT_GATE=false
STOP_BOUNDARY=BEFORE_R5_ENTRY
```

The clean successor carries the reviewed mandatory-USB Home Assistant OTA R4 implementation onto
the canonical post-#797 main line without restoring obsolete P4/P5 ancestry or activating the
retired P5 live-apply package. Forty-five non-overlapping R4 files remain byte-identical to the
historical R4 executable authority. Four historical-package test files contain five successor-safe
assertions: they preserve the current P4 authority where applicable and explicitly prove fail-closed
rejection of stale ancestry or source drift. Historical public-safe closure and architecture
documents are archived byte-for-byte. No T1, USB, Docker, service, production runtime or board
mutation occurs. R5 remains a separate real-T1 read-only authorization boundary.

## Task-navigation framework — scaffold ready, task chain pending

The repository now separates long-term task planning from current-state and handoff snapshots.
The governance authority is [STAGE_EXECUTION_PLAN_STANDARD.md](STAGE_EXECUTION_PLAN_STANDARD.md);
specific long-task chains will be created later from
[STAGE_EXECUTION_PLAN_TEMPLATE.md](templates/STAGE_EXECUTION_PLAN_TEMPLATE.md).

```text
TASK_NAVIGATION_FRAMEWORK=READY
STAGE_EXECUTION_PLAN_STANDARD=docs/development/STAGE_EXECUTION_PLAN_STANDARD.md
STAGE_EXECUTION_PLAN_TEMPLATE=docs/development/templates/STAGE_EXECUTION_PLAN_TEMPLATE.md

ACTIVE_STAGE_EXECUTION_PLAN=UNBOUND
ACTIVE_STAGE_EXECUTION_PLAN_SHA=UNBOUND
ACTIVE_STAGE_ID=UNBOUND
CURRENT_TASK_ID=UNBOUND
NEXT_TASK_ID=UNBOUND
TASK_CHAIN_STATUS=FRAMEWORK_READY_TASKS_PENDING
TASK_CHAIN_MUTATION_ALLOWED=false
```

This scaffold does **not** replace or reinterpret the technical OTA state below. Until a concrete
master Stage Execution Plan is populated and bound, existing architecture authority, exact
`NEXT_ONE_GATE` facts, authorization boundaries and fresh evidence remain unchanged.

## Historical state archive

Historical entries prior to the 2026-11-20 T1 Core Stack OTA V1.2 authority freeze and 2026-11-06 PR #788 clean-successor summary above are archived verbatim (zero lines deleted) in:

- [N3W_CURRENT_STATE_HISTORY_PRE_20261120.md](archive/N3W_CURRENT_STATE_HISTORY_PRE_20261120.md)

Maintenance rules:

- Keep `docs/development/N3W_CURRENT_STATE.md` focused on current authority, active task-navigation coordinates, and active blockers.
- Record test, simulation, board, and T1 execution results in `docs/test-evidence/index.jsonl` (via `tools/record_test_evidence.py`) rather than appending raw test logs here.
- Historical entries in `archive/` are read-only provenance and do not grant execution or merge authority.
