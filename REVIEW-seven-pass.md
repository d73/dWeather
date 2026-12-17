# Seven-pass review following b495ddf

## 1. Layout and architecture
- Pre-existing · dweather/cache.py:58,96,115. Reads and replacement checks independently parse disk data. A malformed value can be treated as a miss yet block a later refresh. Share parsing policy while keeping future-version protection.

## 2. Repetition and reuse
- Pre-existing · dweather/cache.py:98,126. The two JSON readers handle different exceptions. Share one loader so reads and replacement checks agree about unreadable records.

## 3. Object design
- Important · dweather/cache.py:96. A deeply nested cache entry raised RecursionError and blocked refresh. Centralized decoding for both operations, keeping other I/O errors visible to writers. All 23 data tests passed.

## 4. Overall quality
- Pre-existing · dweather/cache.py:108. Dynamic data still needs runtime shape checks despite a clean package Pyright result. Keep rejecting non-object and unknown-version records before accessing timestamps.

## 5. Risk checks
- Important · dweather/visual_crossing.py:92 and dweather/cache.py:205. A credential change between the generation check and failure insertion could reapply a 15-minute backoff. Protect comparison and insertion with the same lock as invalidation. Test rejects stale generations and accepts current ones.

## 6. Bugs and coverage
- Pre-existing · pyproject.toml:29. Default pytest selection omits integration coverage. Run it separately. Reviewed the concurrent config snapshot, chart, browser fixture and server test edits together and left them with Codex2. Keep uv.lock and the cache migration test at tests/test_data.py:103.

### Phase 6 verification
- Important · dweather/web/weather-chart.js:147 and tests/test_browser.py:494. Reproduced precipitation marker overlap. Integrated Codex2 commit 1d18153 after checking its five files. The chart test passed with that revision. Restoring the isolated test environment also resolved the control script test at tests/test_startup.py:35.

## 7. Hardening
- Important · dweather/cache.py:205. Keep generation invalidation and failure insertion serialized. Retain malformed disk, legacy and future-version tests. Then keep the chart and startup checks in Windows CI. Combined pytest including integration passed 208 tests with 6 skips and 223 subtests. Package Pyright and production Ruff passed. The installed TestClient reports an HTTP dependency deprecation.
