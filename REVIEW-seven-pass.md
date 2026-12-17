# Seven-pass review following b495ddf

## 1. Layout and architecture
- Pre-existing · dweather/cache.py:58,96,115. Reads and replacement checks independently parse disk data. A malformed value can be treated as a miss yet block a later refresh. Share parsing policy while keeping future-version protection.

## 2. Repetition and reuse
- Pre-existing · dweather/cache.py:98,126. The two JSON readers handle different exceptions. Share one loader so reads and replacement checks agree about unreadable records.
