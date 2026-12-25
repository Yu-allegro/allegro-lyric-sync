"""Optional, job-scoped desktop events. No torch import or CUDA allocation."""
from __future__ import annotations

import ctypes
import json
import os
import sys
import threading
from contextlib import contextmanager
from pathlib import Path

_LOCK = threading.Lock()


def _emit(**event) -> None:
    try:
        with _LOCK:
            sys.stdout.write("@@ALS@@" + json.dumps(event, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    except (OSError, ValueError, UnicodeError):
        pass


def stage(key: str, percent: int, label: str) -> None:
    _emit(event="stage", key=key, percent=percent, label=label)


def _monitor(stop: threading.Event) -> None:
    # Physical GPU 0, including other applications and nested alignment workers.
    try:
        lib = ctypes.CDLL(str(Path(os.environ["SystemRoot"]) / "System32" / "nvml.dll"))
        if lib.nvmlInit_v2():
            return
        try:
            handle = ctypes.c_void_p()
            if lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(handle)):
                return
            memory = (ctypes.c_ulonglong * 3)()  # total, free, used
            while not stop.is_set():
                if lib.nvmlDeviceGetMemoryInfo(handle, ctypes.byref(memory)):
                    break
                _emit(event="gpu", used=memory[2] >> 20, total=memory[0] >> 20)
                stop.wait(1)
        finally:
            lib.nvmlShutdown()
    except (AttributeError, KeyError, OSError):
        return


@contextmanager
def monitor():
    stop = threading.Event()
    thread = threading.Thread(target=_monitor, args=(stop,), daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=1)
