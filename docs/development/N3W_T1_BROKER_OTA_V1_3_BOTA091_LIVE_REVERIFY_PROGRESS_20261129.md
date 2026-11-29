# BOTA-09.1 Lightweight Physical Reverification

Date: 2026-11-29

## P2 Read-only preflight

Operator-returned physical evidence:

- Spare T1 identity: PASS.
- Boot ID: bb200ec6-b6f6-40ee-8cef-c6f8e0800ffe.
- Root available bytes: 4553039872.
- Broker, Manager and Home Assistant running.
- Docker volume count: 0.
- Manager transaction: COMMITTED.
- Broker transaction: B10A_COMMITTED.
- HA transaction: U13B_ROLLED_BACK.
- All observed transaction states terminal.
- Recovery startup and retry units still use HA-only path conditions.

Exact live SHA256:

- Recovery PYZ: 6d49417ee2917cfc17c85ef3032e1ae4dfbd17e2d95751bead970bb4fca94686
- Broker transaction: 066c1a823f2974966fd7af9bed63816873bec1d3db1512e9701ba776c4feb6cc
- HA transaction: f99faf6ddf1858649ed52cb5b9a940a691001487fe4b56681cd5b02daa2ba2ba
- DynSec: b319d0027f67b9d5cf4c06fc4aed3eec45df6a1e11f286f724027cedcfa889cb

## P3A Deterministic candidate rebuild

SOURCE_HEAD=d679188b707c3c7af10f5382176cef98da4ff1f8

PYZ_SHA256=3dbd3dde031c3192efa4e2bd0ff9c91b317e4ca246f99fad7491ae60f1a8abab

PYZ_SIZE=628904

MANIFEST_SHA256=d71c03d99e87c84b18a9e3b9fa3773be852f5d138c2074e6af0b5b59d8341eb9

PAYLOAD_FILE_COUNT=13

All 13 payload digests verified.

P2=PASS

P3A=PASS

T1_MUTATION=false

P3B_DEPLOYMENT=PENDING

P4_PHYSICAL_REBOOT_REVERIFY=PENDING

PRODUCTION_ROLLOUT=false

MERGE=false

## P3B Physical candidate deployment

P3B=PASS

LIVE_PYZ_SHA256=3dbd3dde031c3192efa4e2bd0ff9c91b317e4ca246f99fad7491ae60f1a8abab

LIVE_PAYLOAD_FILE_COUNT=13

CHANGED_FILE_COUNT=3

UNCHANGED_FILE_COUNT=10

PREDECESSOR_BACKUP=PASS

GUARDS=3_OF_3_PASS

PROTECTED_FILES_UNCHANGED=true

CONTAINER_RUNTIME_UNCHANGED=true

DOCKER_VOLUME_COUNT=0

REBOOT_EXECUTED=false

## P4 focused source review

Both recovery units now have HA-or-Broker transaction path
conditions. However, the startup entrypoint may return
NO_PRE_CUTOVER_RECOVERY without dispatching Broker recovery.
The timer entrypoint can dispatch Broker recovery through
NO_PENDING_RECOVERY.

This finding requires physical verification and must not be
classified as a successful independent startup recovery.

P4=PENDING
