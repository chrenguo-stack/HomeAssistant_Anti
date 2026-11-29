# BOTA-09.2 S4 native Linux validation — operator PASS and exact candidate binding

Date: 2026-11-29. Scope: Anti active branch only. Evidence is the operator-returned successful terminal tail, plus earlier RED/GREEN and attempt-01 records; no direct Mac or T1 access.

## Exact authority

```text
PRODUCT_SOURCE_HEAD=bd16b73e02b8252f4d5291a2a78af202da3b8b48
RED_TEST_HEAD=f860da6821398647670a7fc928044c61a0086bcb
PREVIOUS_ARCHIVE_HEAD=902f2076bfdd973a0a48e5d316dff347323e4771
ORIGINAL_DEFECT_REPRODUCED=PASS
GREEN_FOCUSED=PASS (12 passed, 11 deselected)
FULL_REGRESSION_ATTEMPT01=FAIL (47 failed)
FULL_REGRESSION_RETRY=PASS_BY_FAIL_CLOSED_EXECUTION_TERMINAL
FULL_REGRESSION_RETRY_COUNTS=NOT_RETURNED
FULL_REGRESSION_RETRY_SKIP_REASONS=NOT_RETURNED
SOURCE_SAFETY=PASS
DETERMINISTIC_BUILD=PASS
BUNDLE_INTEGRITY=PASS
BOTA091_REFERENCE_INTEGRITY=PASS
PAYLOAD_FILE_COUNT=13
CHANGED_FILE_COUNT=1
CHANGED_PAYLOAD=ha-recovery.pyz
PYZ_SHA256=b04760b7e4b876d12d52180e23e89077eddeb74542ede80303e150c1feb19333
PYZ_SIZE=630958
MANIFEST_SHA256=7592e71a884d2b408b8d497c57aa5fcb064c0c8194efa4f4cd8f5a99dedbebe6
CANDIDATE_CLI=PASS
TRACKED_SOURCE_UNCHANGED=true
RESULT=BOTA092_LOCAL_VALIDATION_PASS
S4_EXECUTION=PASS_OPERATOR_REPORTED
S4_EVIDENCE_CLOSURE=PENDING_LOG_SUMMARIES_AND_PRIVATE_DIGESTS
S5_OFFLINE_PREPARATION=PERMITTED
S5_T1_ACCESS=false
S5_DEPLOYMENT=NOT_AUTHORIZED
S6=NOT_AUTHORIZED
GITHUB_CI=NOT_VERIFIED
T1_MUTATION=false
MERGE=false
RELEASE=false
MOTA_ENTRY=false
```

Both builds returned the identical manifest digest. All 13 payloads were checked against the new manifest and the previous BOTA-09.1 reference; 12 payload files were unchanged. The manifest itself necessarily changes with source binding and PYZ content. The previous PYZ was 628904 bytes, new PYZ 630958 bytes. The terminal output reaches the final result after all prior fail-closed checks, supporting a successful full applicable regression exit, but does not include its actual counts or skip reasons. Do not infer 459 passes or 2 skips from the previous prediction. The original historical U1 external-package test exclusion remains. Docker integration and GitHub required checks are not established by this output.

## Evidence and next safe entry

Previous attempt: N3W_T1_BOTA092_NATIVE_LINUX_ATTEMPT01_ENVIRONMENT_CORRECTION_20261129.md. The retry used the existing native guest, with full Git history, origin and restrictive-enough fixture permissions as instructed. The terminal tail does not independently show the actual original umask, ancestor probes or fixture modes. No new product source changes were needed for the successful retry. Do not weaken guards or classify unobserved environmental details as measured.

Private candidate and logs remain in the operator's local retry evidence directory (path class: home-directory/n3w-bota092-retry-*/bundle-a; actual path retained privately). No absolute account path or raw logs published. Obtain the pytest summary and skip reasons from full-regression-retry.log, unittest summary from tools-unittest.log, and their SHA256 and size without rerunning tests. The candidate digest is recorded above; direct private filesystem audit remains pending. The branch comparison against GREEN before this archive contained documentation changes only.

S5: prepare an exact-PYZ-only controlled deployment with predecessor backup and digest binding, fresh spare-T1 read-only baseline and explicit user authorization before any T1 operation. Verify other installed payloads against reference, terminal transaction state, identity and guards. Do not replay terminal transactions. S6 active Broker-only interrupted recovery and reboot require separate authorization. No production rollout, USB mutation, merge, publication or MOTA. Update the master/current-state/known-failure records when the remaining S4 evidence is returned; until then do not mark full acceptance or live recovery closed.
