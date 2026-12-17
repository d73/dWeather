# dWeather review · 17 December 2026

Reviewed through 1d18153 on Windows. Includes b495ddf. Source Ruff and Pyright passed. All 212 tests and 223 subtests passed with integration enabled. One Starlette deprecation warning remains.

## 1. Layout and architecture

- **Pre-existing · dWeather · dweather/server.py:80 and dweather/cache.py:115.** A refresh and city removal need the same lock order. Keep city validation outside disk locking and serialize disk work inside Cache. Fixed for writes.

## 2. Repetition and reuse

- **Pre-existing · dWeather · dweather/cache.py:96,109.** Reads and writes disagreed on valid timestamps. Both now reject negative and nonfinite values. Keep checks paired when adding cache formats.

## 3. Object-oriented design

- **Pre-existing · dWeather · dweather/cache.py:41,115.** File validation and replacement belonged to different critical sections. Cache now owns both in one locked operation.

## 4. Overall quality

- **Pre-existing · dWeather · dweather/config.py:205.** Rapid same-size rewrites of unversioned files can share timestamps. Bypass snapshot reuse for legacy files and retain atomic replacement for current files. Fixed.

## 5. Risk checks

- **Important · dWeather · dweather/cache.py:96,115.** NaN can suppress expiration forever and invalid UTF-8 blocked replacement. Treat these as cache misses, protect newer versions and serialize replacement. Fixed.

## 6. Bugs, legacy paths and coverage

- **Important · dWeather · tests/test_browser.py:85,495,508 and dweather/web/weather-chart.js:147.** Profile layouts intentionally hide built-in grips, the rain glyph could overlap the top label, and the tooltip assertion used an obsolete chart size. Select the built-in layout for the legacy test, shrink the glyph and check centering against the rendered chart. Profile-specific tests remain separate.

## 7. Prioritized hardening

- **Important · dWeather · dweather/cache.py:115.** Keep the locked migration and invalid timestamp cases in CI. Otherwise a stale forecast can remain indefinitely. Fixed.
- **Nit · dWeather · tests/test_browser.py:83.** Test lint identified long lines and multiple statements. Split these separately from behavioral fixes. Maintain Windows integration checks and run each supported native target before shipping.
