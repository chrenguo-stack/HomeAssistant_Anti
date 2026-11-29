# BOTA-09.2 boot health repair — local validation and exact candidate binding

Operator-returned terminal evidence, 2026-11-29. Product source dc64425087557fa3d6c3d9e099aa6ba9b8fa980b; test-only RED head 055105d7cfee7d455e144bd059260eb85b17cbfd. Prior archive 76742867fc8d36dd91d9b8271904c10e54df021e, confirmed docs-only advance relative to repair source.

## Reported validation
Initial GitHub HTTPS fetch failed with HTTP2 framing layer error; HTTP/1.1 per-command workaround provided. Subsequent operator result:
SOURCE_SAFETY=PASS
DETERMINISTIC_BUILD=PASS
BUNDLE_INTEGRITY=PASS
DEPLOYED_REFERENCE_INTEGRITY=PASS
CANDIDATE_CLI=PASS
TRACKED_SOURCE_UNCHANGED=true
T1_MUTATION=false
RESULT=BOTA092_BOOT_HEALTH_LOCAL_VALIDATION_PASS

Exact candidate: source dc64425087557fa3d6c3d9e099aa6ba9b8fa980b; PYZ SHA256 b314e96c91742e3524ed5fe322722bab0014ef0fdbbc691fb1287c81ecd42733; size 631412; manifest SHA256 5617fdc1cf4a9ee7d14968b07a82a0a86da8dce686e16398e2120407d5d99801 (both builds). 13 payloads, 1 changed relative to deployed reference. Exact candidate remains on operator Mac, not uploaded to GitHub. Operator output gives full private local path; not needed in public archive.

## Local logs (reported SHA256, not independently read)
- red.log e18565181e2df332fc1c1951b54d66236a00327b5e77ebcad2b8b92daf79c5fd
- focused.log f86f2284889192d8c78b62d645665b4a91902366b61bc64cea5c8471f42b7464
- full-regression.log f4caaf2be130938f745a52ec4e38123e79a3ffd33230cecfe5be000b052c2ca1
- tools-unittest.log 31fee74ca91764ff428912a09870cbe01b998b86899b47ff32b2bbbf7fdc0d92

Exact test counts, expected RED failure assertions, skipped/deselected reasons and manifest payload comparison detail are not in the returned excerpt; collect concise log summaries and manifest before deployment admission. Do not infer counts. Previous local 459-pass result pertains to predecessor only. Previously scoped external-input deferrals remain not passed; no remote CI claim.

## Current boundary
Deployed source remains bd16b73e02b8252f4d5291a2a78af202da3b8b48 / b04760b7e4b876d12d52180e23e89077eddeb74542ede80303e150c1feb19333. Last observed boot bc2c81e2-ddfd-4eab-91b4-4ee9a47d732d, Broker terminal SHA256 5fc2ea3f5c135136e2d2d872322d93f2b83b3f8fe65809df6163f527f1e093bd; application HEALTHY, OS degraded after S6 attempt 01 retry recovery. S6 direct startup acceptance still NOT_PASS. No new T1 access/write/reboot authorized. Local summary and candidate binding closure next; fresh bounded deployment and repeat physical recovery require authorization. No merge, release or downstream advancement.
