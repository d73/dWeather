"""Windows worker-lock recovery during a short restart overlap."""
import ctypes
import os
import threading
import time
import uuid
from pathlib import Path
from unittest.mock import patch

import pytest

from dweather.worker import Worker


@pytest.mark.skipif(os.name != "nt", reason="Windows named mutex")
def test_worker_retries_until_existing_mutex_is_released():
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    name = rf"Local\dWeatherTest{uuid.uuid4().hex}"
    held = kernel.CreateMutexW(None, False, name)
    assert held
    refreshed = threading.Event()
    worker = Worker(Path(__file__).parent, object(), mutex_name=name)
    try:
        with (patch("dweather.worker.MUTEX_RETRY_SECONDS", 0.05),
              patch("dweather.worker.refresh_once", side_effect=lambda *_: refreshed.set())):
            worker.start()
            deadline = time.monotonic() + 3
            while worker.error_code != "E_BACKGROUND_BUSY" and time.monotonic() < deadline:
                time.sleep(0.01)
            assert worker.error_code == "E_BACKGROUND_BUSY"
            assert not refreshed.is_set()
            kernel.CloseHandle(held)
            held = None
            assert refreshed.wait(3)
            assert worker.error_code is None
            worker.stop()
            assert not worker.thread.is_alive()
    finally:
        worker.stop()
        if held:
            kernel.CloseHandle(held)


@pytest.mark.skipif(os.name != "nt", reason="Windows named mutex")
def test_stopping_worker_interrupts_mutex_wait():
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    name = rf"Local\dWeatherTest{uuid.uuid4().hex}"
    held = kernel.CreateMutexW(None, False, name)
    assert held
    worker = Worker(Path(__file__).parent, object(), mutex_name=name)
    try:
        with patch("dweather.worker.refresh_once") as refresh:
            worker.start()
            deadline = time.monotonic() + 3
            while worker.error_code != "E_BACKGROUND_BUSY" and time.monotonic() < deadline:
                time.sleep(0.01)
            assert worker.error_code == "E_BACKGROUND_BUSY"
            worker.stop()
            assert not worker.thread.is_alive()
            refresh.assert_not_called()
    finally:
        worker.stop()
        kernel.CloseHandle(held)
