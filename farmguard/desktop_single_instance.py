"""Windows Single-Instance Mutex & existing-window focus activation for Desktop Client."""
from __future__ import annotations

import os
import sys

ERROR_ALREADY_EXISTS = 183
SW_RESTORE = 9


class SingleInstanceGuard:
    """Guarantees only one desktop instance owns hardware/SQLite at a time on Windows."""

    def __init__(self, mutex_name: str = "Local\\FieldGuardian_Desktop_SingleInstance_v2"):
        self.mutex_name = mutex_name
        self._handle = None
        self.already_running = False

    def acquire(self) -> bool:
        if os.name != "nt":
            return True
        import ctypes

        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        handle = kernel32.CreateMutexW(None, False, self.mutex_name)
        last_err = kernel32.GetLastError()
        self._handle = handle
        if handle and last_err == ERROR_ALREADY_EXISTS:
            self.already_running = True
            self.release()
            return False
        return bool(handle)

    def release(self) -> None:
        if os.name != "nt" or not self._handle:
            return
        try:
            import ctypes

            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(self._handle))
        except Exception:
            pass
        finally:
            self._handle = None

    @staticmethod
    def focus_existing_window(window_title: str) -> bool:
        if os.name != "nt":
            return False
        try:
            import ctypes

            user32 = ctypes.windll.user32
            hwnd = user32.FindWindowW(None, window_title)
            if hwnd:
                user32.ShowWindow(hwnd, SW_RESTORE)
                user32.SetForegroundWindow(hwnd)
                return True
        except Exception:
            pass
        return False
