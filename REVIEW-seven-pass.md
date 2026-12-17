# Seven-pass review following b495ddf

## 1. Layout and architecture
- Pre-existing · dweather/cache.py:58,96,115. Reads and replacement checks independently parse disk data. A malformed value can be treated as a miss yet block a later refresh. Share parsing policy while keeping future-version protection.

## 2. Repetition and reuse
- Pre-existing · dweather/cache.py:98,126. The two JSON readers handle different exceptions. Share one loader so reads and replacement checks agree about unreadable records.

## 3. Object design
- Important · dweather/cache.py:96. A deeply nested cache entry raised RecursionError and blocked refresh. Centralized decoding for both operations, keeping other I/O errors visible to writers. All 23 data tests passed.

## 4. Overall quality
- Pre-existing · dweather/cache.py:108. Dynamic data still needs runtime shape checks despite a clean package Pyright result. Keep rejecting non-object and unknown-version records before accessing timestamps.
