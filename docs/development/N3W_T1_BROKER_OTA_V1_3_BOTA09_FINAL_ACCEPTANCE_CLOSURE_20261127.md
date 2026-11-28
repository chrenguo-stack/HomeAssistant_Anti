# N3-W T1 Core Stack OTA V1.3 — Broker OTA `BOTA-09` Final Acceptance Conclusion & Stage Closure (2026-11-28)

```text
STAGE_ID=N3W_T1_CORE_STACK_OTA_V1_3_BROKER_OTA
PLAN_ID=N3W_T1_CORE_STACK_OTA_V1_3_BROKER_OTA_PLAN_20261127
TASK_ID=BOTA-09
TASK_VERDICT=CLOSED_PASS
FINAL_ACCEPTANCE_VERDICT=PASS
STAGE_STATUS=CLOSED
STAGE_EXIT_CRITERIA_MET=6/6

TARGET_REPOSITORY=chrenguo-stack/HomeAssistant_Anti
BRANCH=feat/t1-broker-ota-v1-3-20261127
BASE_LOCKED_HA_V1_3_HEAD=676985216d6b653ff790d9f1109d0bc48ef15bf2
CONVERGED_PRODUCT_SOURCE_HEAD=626f6c80a650ba58f96d69a510a03090df7ae8d8
PRODUCT_SOURCE_DRIFT_SINCE_CONVERGED_HEAD=NONE

DETERMINISTIC_REBUILD_VERIFIED=EXACT_MATCH
LIVE_RECOVERY_PYZ_SHA256=6d49417ee2917cfc17c85ef3032e1ae4dfbd17e2d95751bead970bb4fca94686
LIVE_RECOVERY_PYZ_SIZE=623157
CANDIDATE_MANIFEST_SHA256=211ed2299b2b909404b214ddd1577d93a391ecd01ac6105fd46ab7ff7797f655
DROPIN_BROKER_ACTIVATION_SHA256=505345c5749906919542df4746c19a4c74f3ba6ddd9ace91e53ce32ca299bfdc
DROPIN_BROKER_CERT_LIFECYCLE_SHA256=a2b1c31276986d1bfb6f46e6e016663cf95fdf7ad30558c5444f53d187954e20
FROZEN_BROKER_214_MANIFEST_SHA256=74cefdd3008e9fea0829ef191ad4d483d12a0704e1018ce57ccfb8ab36d5e481
FROZEN_BROKER_214_TAR_SHA256=e20fd5e3abbc9715d82a8f5d3821e746d71ef1b530e3b146053423e8bb133a8c

KF_160_STATUS=GUARDED
KF_160_REPAIR_HEAD=626f6c80a650ba58f96d69a510a03090df7ae8d8

HOST_ED25519_FINGERPRINT=SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE
FINAL_BROKER_IMAGE_REF=local/n3w-mosquitto:2.1.4-5d96ab48
FINAL_BROKER_IMAGE_ID=sha256:77c0c69f40d3e57b7f4d964188e4fa8b280af80a7894fbdb3cfeb4b5e7f5657b
FINAL_BROKER_BINDING_MODE=dynamic
FINAL_DYNSEC_FILE_SHA256=b319d0027f67b9d5cf4c06fc4aed3eec45df6a1e11f286f724027cedcfa889cb
FINAL_DYNSEC_SEMANTIC_SHA256=38c3c8d2b7bb0b5e5754573978a5ff34336c9b698708c4110310589ac325f853
FINAL_BROKER_TX_ID=3e183a90de14990b71bfd6a6098bf9cc696a1aac791fd57614bab88b0d5596d5
FINAL_BROKER_TX_FILE_SHA256=066c1a823f2974966fd7af9bed63816873bec1d3db1512e9701ba776c4feb6cc
FINAL_HA_TX_FILE_SHA256=f99faf6ddf1858649ed52cb5b9a940a691001487fe4b56681cd5b02daa2ba2ba
FINAL_DOCKER_VOLUME_COUNT=0

UNARCHIVED_CRITICAL_RESULT_COUNT=0
NEXT_ACTION=STOP_BROKER_OTA_STAGE_CLOSED_SEPARATE_AUTH_REQUIRED_FOR_MULTI_COMPONENT_UPDATER_SELF_UPDATE_R9_R10
PRODUCTION_ROLLOUT_AUTHORIZED=false
```

---

## 1. Independent Provenance & Reproducibility Audit

1. **Zero product drift**: Verified `git diff 626f6c80a650ba58f96d69a510a03090df7ae8d8..HEAD -- tools/n3w_t1_core_updater*.py infra/n3w-t1/systemd/ infra/n3w-t1/upgrades/broker-2.1.4.json` is empty. All subsequent commits (`814dd59`..`d8e8162`) touched only execution packages, execution-package unit tests, and closure documentation.
2. **Bit-for-bit deterministic rebuild**: Re-executed `tools/n3w_t1_core_updater_ha_recovery_deploy.py --source-head 626f6c80a650ba58f96d69a510a03090df7ae8d8` from repository `HEAD`:
   - Rebuilt `ha-recovery.pyz`: `6d49417ee2917cfc17c85ef3032e1ae4dfbd17e2d95751bead970bb4fca94686` (`623,157` B) — **byte-identical** to the live `/opt/n3w-t1-core-updater/ha-recovery.pyz` that ran `BOTA-08` Batches 1, 2, and 3 on spare T1.
   - Rebuilt `manifest.json`: `211ed2299b2b909404b214ddd1577d93a391ecd01ac6105fd46ab7ff7797f655`.
   - Broker systemd drop-ins: `ota-broker-recovery.conf` (`broker-activation`: `505345c5...`; `broker-certificate-lifecycle`: `a2b1c312...`) — **byte-identical** to spare T1.
   - Frozen target manifest `infra/n3w-t1/upgrades/broker-2.1.4.json`: `74cefdd3008e9fea0829ef191ad4d483d12a0704e1018ce57ccfb8ab36d5e481` (ARM64 `local/n3w-mosquitto:2.1.4-5d96ab48`, tar `e20fd5e3...`).
3. **Regression & safety verification**:
   - Local regression suite across all `tests/tools/test_n3w_t1_core_updater*.py` and `tests/tools/test_n3w_t1_broker_ota_*.py`: **421 passed, 0 product failures** (2 skipped; only external env-gated `U1_MANAGER_PACKAGE_DIR` historical package test excluded when env unset); prior full-stack convergence suite (`626f6c80`) verified **561 passed, 1 skipped, 0 failed** with zero HA V1.3 or Manager Generic V2 regression.
   - `python3 tools/check_public_repository_safety.py`: **passed** (zero private LAN IPs, zero credentials/secrets).

---

## 2. Known Hardware Defect Ledger

| ID | Discovery Point | Root Cause | Repair Commit & Guard | Status |
|---|---|---|---|---|
| `KF-160` | `BOTA-08` Batch 1 live `B8 -> B10A_COMMITTED` write | Negative-probe report key `"bad_password_1883"` matched `BrokerStateStore._FORBIDDEN_KEY_FRAGMENTS` (`"password"`), raising `broker_tx_forbidden_key:bad_password_1883`, and `_install_locked` exception handler passed mutated in-memory `tx` into `_execute_rollback()` | `626f6c80a650ba58f96d69a510a03090df7ae8d8`: renamed key to `"invalid_auth_1883"`, reloaded clean persisted `tx` before rollback, added direct `_check_no_secrets` regression test; live-verified via unmodified `--resume-pending` (`B8 -> B10A_COMMITTED`) | **GUARDED** |

---

## 3. Complete Spare-T1 Physical Transaction Ledger (`BOTA-08` Batches 1–3)

All transactions executed on spare T1 (`SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE`) with `ha-recovery.pyz` `6d49417e...`:

| Batch / Scenario | Transaction ID | Terminal Phase / Status | Key Physical Proof | Closure Archive |
|---|---|---|---|---|
| Batch 1: `2.1.2 (legacy_static) -> 2.1.4 (dynamic)` + `KF-160` live recovery | `3c40d608...` (`2d5cc152...`) | `B10A_COMMITTED` / `COMMITTED` | Atomic `legacy_static -> dynamic`, 8/8 V1.3 §6 checks PASS (`TLSv1.3` SNI, wrong-SNI reject, loopback `1883`, anon/bad-auth `CONNACK 135`, DynSec intact, 0 volumes) | `...BOTA08_BATCH1_COMMIT_CLOSURE_20261127.md` |
| Batch 2 / Test 1: Pre-stop `B2` `/` capacity shortage | `dfa2be79...` (`b9f085c1...`) | `B10B_ROLLED_BACK` / `ROLLED_BACK` | `broker_internal_target_space_insufficient`, written `0` B, zero service stop (container unchanged) | `...BOTA08_BATCH2_ROLLBACK_AND_CAPACITY_CLOSURE_20261127.md` |
| Batch 2 / Test 2: Post-stop `B5` backup `/` capacity shortage | `a4629386...` (`af334d5e...`) | `B10B_ROLLED_BACK` / `ROLLED_BACK` | `broker_internal_backup_space_insufficient`, written `0` B, healthy `2.1.4` restored, 0 volumes | `...BOTA08_BATCH2_ROLLBACK_AND_CAPACITY_CLOSURE_20261127.md` |
| Batch 2 / Test 3: Real fault-injection + canary + ext4 `renameat2` rollback | `67bb6da7...` (`8d8ea846...`) | `B10B_ROLLED_BACK` / `ROLLED_BACK` | Unmodified `evaluate_broker_acceptance()` failed `dynsec_semantic_continuity` 3/3; `renameat2(RENAME_EXCHANGE)` swapped ext4 inode `799985 -> 60306`; canary file & role eliminated; DynSec byte-identical `b319d002...` | `...BOTA08_BATCH2_ROLLBACK_AND_CAPACITY_CLOSURE_20261127.md` |
| Batch 3 / Test 1: `B5` stopped-Broker `SIGKILL` (`-9`) | `10ce6139...` (`01725f04...`) | `B10B_ROLLED_BACK` / `ROLLED_BACK` | All 3 guards blocked (`1`) mid-crash; unmodified `--resume-pending` recovered (`broker_pre_cutover_interrupted`) | `...BOTA08_BATCH3_SIGKILL_AND_REBOOT_CLOSURE_20261127.md` |
| Batch 3 / Test 2: `B9` `DATA_RESTORE PUBLISHED` secondary `SIGKILL` (`-9`) | `f0d3796d...` (`3400ecd6...`) | `B10B_ROLLED_BACK` / `ROLLED_BACK` | Killed after `step=PUBLISHED` (`60306 -> 39`); `--resume-pending` resumed with **`duplicate_overwrite_skipped=true`**, preserved inode `39 == 39`, cleaned leftover staging dir | `...BOTA08_BATCH3_SIGKILL_AND_REBOOT_CLOSURE_20261127.md` |
| Batch 3 / Test 3: `B7` `SIGKILL` + real `systemctl reboot` #1 (`12f3f772 -> dcfca7ef`) | `d17b9c89...` (`30e6f8a1...`) | `B10B_ROLLED_BACK` / `ROLLED_BACK` | Volatile `/run` start token cleared across reboot; host systemd autonomously converged (`broker_target_start_interrupted`), ext4 `renameat2` `39 -> 60328`, canary eliminated, healthy `2.1.4` | `...BOTA08_BATCH3_SIGKILL_AND_REBOOT_CLOSURE_20261127.md` |
| Batch 3 / Test 4a: Clean symmetric downgrade `2.1.4 -> 2.1.2` | `852aa551...` | `B10A_COMMITTED` / `COMMITTED` | Clean bidirectional downgrade verified on live stack | `...BOTA08_BATCH3_SIGKILL_AND_REBOOT_CLOSURE_20261127.md` |
| Batch 3 / Test 4b: Frozen-manifest `2.1.2 -> 2.1.4` + real `systemctl reboot` #2 (`dcfca7ef -> bb200ec6`) | `3e183a90...` (`066c1a82...`) | `B10A_COMMITTED` / `COMMITTED` | `broker-upgrade.json` byte-identical across reboot (`066c1a82...`), inode `60328 == 60328`, `--resume-pending` strict no-op, healthy `2.1.4-5d96ab48`, 0 volumes, 3/3 guards open | `...BOTA08_BATCH3_SIGKILL_AND_REBOOT_CLOSURE_20261127.md` |

---

## 4. `STAGE_EXIT_CRITERIA` Verification (6 / 6 PASS)

| # | Exit Criterion (`N3W_T1_BROKER_OTA_V1_3_STAGE_EXECUTION_PLAN_20261127.md`) | Verdict |
|---|---|---|
| 1 | Broker single-component OTA design & `B0`–`B10A`/`B10B` implementation adhere strictly to V1.3 product architecture and `module-lifecycle-rules.md` | **PASS** (`BOTA-01`–`BOTA-06`) |
| 2 | Previously accepted Home Assistant OTA V1.3 & Manager Generic V2 regression suites have zero degradation | **PASS** (561/421 passed, 0 failures; live `homeassistant-usb-upgrade.json` byte-unchanged `f99faf6d...`) |
| 3 | Local Docker real Mosquitto integration tests prove TLS 8883+SNI, anonymous/bad-auth rejection, DynSec semantic continuity, and zero orphan Docker volumes | **PASS** (`BOTA-04`–`BOTA-06`) |
| 4 | Spare T1 physical acceptance passes normal `B10A` commit, real fault-injection `B10B` rollback (with `/var/lib/n3wfc4-broker` atomic `renameat2` restore), dynamic `/` capacity guards, and `SIGKILL` / real `systemctl reboot` resume | **PASS** (`BOTA-08` Batches 1–3, 9 live transactions, 3 distinct kernel `boot_id`s) |
| 5 | User-facing terminal contract strictly exposes only two terminal states (`COMMITTED` / `ROLLED_BACK`) with no `FAILED_EMERGENCY` exposure | **PASS** |
| 6 | Source head, tests, deterministic candidate package, live transactions, and archive records are cryptographically bound with `UNARCHIVED_CRITICAL_RESULT_COUNT=0` | **PASS** |

---

## 5. Non-Blocking Follow-Up Note for Downstream Packaging / R10

- **Fresh-device boot recovery trigger**: `infra/n3w-t1/systemd/n3w-t1-ha-recovery-startup.service` and `n3w-t1-ha-recovery-retry.service` currently gate on `ConditionPathExists=/var/lib/n3w-t1-core-updater/homeassistant-usb-upgrade.json`. On spare T1 that file exists from R8, so both units executed normally on reboot; before production Updater packaging / R10, adding `ConditionPathExists=|/var/lib/n3w-t1-core-updater/broker-upgrade.json` (triggering condition OR alongside `ConditionPathExists=|/var/lib/n3w-t1-core-updater/homeassistant-usb-upgrade.json`) will guarantee Broker-only OTA boot recovery on brand-new devices that have never executed an HA OTA.

---

## 6. Stage Stop Boundary

Stage **`N3W_T1_CORE_STACK_OTA_V1_3_BROKER_OTA`** (`BOTA-01` through `BOTA-09`) is now **`CLOSED` (`FINAL_ACCEPTANCE_VERDICT=PASS`, `UNARCHIVED_CRITICAL_RESULT_COUNT=0`)**.
Per the stage execution plan stop boundary, execution stops here and does **not** automatically initiate:
- Multi-component coordinated commit (`Broker + Manager` / `Broker + HA`),
- `T1_Core_Updater` signed self-update delivery pipeline,
- R9 end-user UI acceptance, or
- R10 merge to canonical `chrenguo-stack/HomeAssistant`, release tagging, or production T1 rollout.
