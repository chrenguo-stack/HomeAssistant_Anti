# BOTA-09.2 startup dispatch repair progress

Date: 2026-11-29

## Authority and scope

Predecessor physical finding and evidence:
01a3191ef1b2ba5f461fadbf5cb13b8ca986677a,
N3W_T1_BROKER_OTA_V1_3_BOTA091_LIVE_REVERIFY_PROGRESS_20261129.md.

Regression test head: f860da6821398647670a7fc928044c61a0086bcb.
Product source head: bd16b73e02b8252f4d5291a2a78af202da3b8b48.

The source repair is based on the latest Broker development lineage,
including the existing pre-R9 HA acceptance and data-evidence hardening.
The previous physically deployed BOTA-09.1 candidate remains installed.
This is not a rollback to the earlier HA evidence implementation.

## Repair

The default startup CLI previously treated HA NO_PRE_CUTOVER_RECOVERY
as a final status rather than offering the Broker recovery engine a
chance to run. The new route dispatches Broker recovery in that case
only if the HA ledger is absent or terminal (COMMITTED or ROLLED_BACK).
The pending-only retry path, existing HA recovery routes and no-work
return semantics remain unchanged. No systemd or transaction schema
changes were made.

The B7 interrupted recovery test now executes both actual recovery CLI
entrypoints with a real Broker state store and a simulated host. New
tests cover absent ledgers, terminal Broker immutability, and HA
precedence including emergency state. The combined diff contains only
the startup module and the Broker engine regression test file.

## Validation gates

- Reproduce the original startup regression at the test-only head;
  confirm the repaired startup and retry tests pass at the source head.
- Run the updater/Broker regression suite on Linux (the rollback
  implementation requires renameat2). Distinguish the previously
  documented externally provisioned U1 package test from actual failures.
- Run the repository safety checker and build the exact candidate twice.
  Record source and manifest hashes and compare all payloads to the
  deployed BOTA-09.1 package. Expected change: PYZ only.
- New physical deployment and active Broker-only interruption/reboot
  test require a separate bounded execution decision; never infer active
  recovery from terminal-transaction evidence.
- Downstream HA and MOTA lineage reconciliation remains required before
  packaging; no merge or publication performed.

SOURCE_REPAIR=COMMITTED
SOURCE_DIFF_REVIEW=PASS
REGRESSION_TESTS=AUTHORED_NOT_RUN
LOCAL_CI=PENDING
EXACT_CANDIDATE=PENDING
T1_MUTATION=false
PHYSICAL_RECOVERY_TEST=PENDING
PRODUCTION_ROLLOUT=false
MERGE=false
