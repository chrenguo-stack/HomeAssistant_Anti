## Current T1 Core Stack authority

### Current T1 Core Stack OTA authority — V1.4, 2026-11-30

[T1 Core Stack OTA V1.4](N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.4_20261130.md) is the sole current OTA product architecture authority. Its fixed source is commit 338acf7c2b935a5643696363011c4b09585acc4b, blob ce0612ae183bb4ac315b528d90f1bdb9d7ea8c8e. PR #8 is OPEN / DRAFT / MERGEABLE / NOT MERGED; this branch is a review successor and does not claim main has already adopted V1.4.

The S1 task chain is bound to the master plan below. Current State records only the current task coordinate; the master plan remains the sole task-chain authority.

MASTER_TASK_DOCUMENT=docs/development/N3W_T1_SINGLE_COMPONENT_OTA_V1_4_STAGE_EXECUTION_PLAN_20261130.md
MASTER_TASK_DOCUMENT_SHA=6e290015a3b3f734cbe3156cb746800934495d78
MASTER_TASK_DOCUMENT_VERSION=1.0
MASTER_TASK_PLAN_STATUS=ACTIVE_REVIEW_BRANCH
ACTIVE_STAGE_ID=S1
CURRENT_TASK_ID=S1-01
NEXT_TASK_ID=S1-02
TASK_CHAIN_STATUS=ALIGNED
TASK_ALIGNMENT=PASS
TASK_CHAIN_MUTATION_ALLOWED=false

ARCHITECTURE_VERSION=V1.4
ARCHITECTURE_COMMIT=338acf7c2b935a5643696363011c4b09585acc4b
ARCHITECTURE_PR=8
ARCHITECTURE_PR_MERGED=false
BROKER_ARCHIVE_HEAD=bf98149da1c4d7cf997c87525fb76e7859825b15
BROKER_PRODUCT_SOURCE_HEAD=dc64425087557fa3d6c3d9e099aa6ba9b8fa980b
HA_R8_ARCHIVE_HEAD=676985216d6b653ff790d9f1109d0bc48ef15bf2
HA_R8_PRODUCT_SOURCE_HEAD=8bf8a94c071a0db2f6f9f2c12d2f5100b3dadd85
BOTA092_ACCEPTANCE=CLOSED_PASS_SCOPED_LAB
BOTA092_REMOTE_CI=DEFERRED_NOT_PASS
HA_PRE_R9_PHYSICAL_FOLLOWUP=OPEN
HISTORICAL_MOTA_IMPLEMENTATION=STOPPED
ACTIVE_EXECUTION_SOURCE_HEAD=UNBOUND
S1_01_STATUS=IN_PROGRESS
S1_SOURCE_AUDIT=STATIC_REVIEW_REFINED
S1_CONFIRMED_GAPS=UNSIGNED_DIRECT_ENTRY;LEGACY_MANAGER_CROSS_LEDGER;COMMITTED_ROLLBACK;BROKER_STALE_START_TOKEN;BROKER_PREINSTALL_PEER_REVALIDATION;MANAGER_BOOT_RECOVERY;BROKER_BINARY_ACCEPTANCE;HA_ONLY_MANAGER_IPC
S1_EXISTING_REUSE=SHARED_STATE_ROOT_FLOCK;V2_HA_BROKER_CROSS_LEDGER_CHECKS;HA_USB_RECOVERY;BOTA092_BROKER_RECOVERY
S1_MANAGER_DATA_IMPACT=CONDITIONAL_BACKUP_FOR_LEGACY_CREDENTIAL_SCHEMA_MIGRATION;HISTORY_STORE_RUNTIME_PATH_PENDING
S1_SOURCE_LINEAGE_AUDIT=docs/development/N3W_T1_OTA_V1_4_S1_SOURCE_LINEAGE_AUDIT_20261130.md
S1_SOURCE_LINEAGE_AUDIT_BLOB=8c510790dab6ca7b9a3c609eb59b715b8250dd16
KNOWN_FAILURES_SOURCE_HEAD=bf98149da1c4d7cf997c87525fb76e7859825b15
KNOWN_FAILURES_BLOB=a9b20fc51714c20968cd013306ebf6e21d2f90db
KNOWN_FAILURES_LATEST_NUMERIC_KF=KF-159
BOTA092_UNNUMBERED_FINDINGS=2_PENDING_SHARED_REGISTRY_RECONCILIATION
NEXT_ONE_GATE=N3W_T1_CORE_STACK_OTA_V1_4_S1_01_SOURCE_SUCCESSOR_BINDING
AUTO_EXECUTE_NEXT_GATE=false

REMOTE_GITHUB_SOURCE_OF_TRUTH=true
LOCAL_MAC_WORKTREE_IS_SOURCE_AUTHORITY=false
LOCAL_WORKTREE_STATUS=UNKNOWN_NOT_REQUIRED_FOR_REMOTE_DOCS_ONLY_WORK
LOCAL_WORKTREE_MUTATION=false
PRODUCT_SOURCE_MUTATION=false
T1_ACCESS=false
T1_MUTATION=false
MERGE=false
RELEASE=false

V1.2 authority block below is retained as historical state and is superseded by V1.4. Existing R4 and earlier evidence remains historical and retains its original scope.

### Historical OTA product architecture — V1.2, 2026-11-20 (superseded by V1.4)

[T1 Core Stack OTA V1.2](N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.2_20261119.md) was the previous product design authority; it is superseded by V1.4 and is retained here as historical context.
The current executable OTA code and T1 runtime have yet to align with V1.2.

```text
CURRENT_T1_CORE_STACK_OTA_ARCHITECTURE=docs/development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.2_20261119.md
ARCHITECTURE_VERSION=V1.2
ARCHITECTURE_STATUS=HISTORICAL_SUPERSEDED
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
