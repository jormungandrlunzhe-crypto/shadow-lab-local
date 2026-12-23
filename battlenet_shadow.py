import ctypes
from ctypes import wintypes


class ProcessInfo(ctypes.Structure):
    _fields_ = [("session", wintypes.DWORD), ("pid", wintypes.DWORD),
                ("name", wintypes.LPWSTR), ("sid", ctypes.c_void_p)]


def foreground_programs():
    api = ctypes.windll.wtsapi32
    entries = ctypes.POINTER(ProcessInfo)()
    count = wintypes.DWORD()
    if not api.WTSEnumerateProcessesW(None, 0, 1, ctypes.byref(entries), ctypes.byref(count)):
        raise ctypes.WinError()
    try:
        return {(entries[i].name or "").lower() for i in range(count.value)}
    finally:
        api.WTSFreeMemory(entries)
