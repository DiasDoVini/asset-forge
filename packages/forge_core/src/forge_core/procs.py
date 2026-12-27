"""Identity of a process across time: the pid alone is not enough because the system reuses it."""
from __future__ import annotations

import os
import platform
import subprocess
from functools import lru_cache
from pathlib import Path


def host() -> str:
    return platform.node()


def start_token(pid: int) -> str | None:
    """Opaque value that changes if the pid is reused. "" = there is no such process; None = cannot tell."""
    if pid <= 0:
        return ""
    if os.name == "nt":
        return _windows(pid)
    if Path("/proc/self/stat").exists():
        try:
            stat = Path(f"/proc/{pid}/stat").read_text()
            boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        except (FileNotFoundError, ProcessLookupError):
            return ""
        except OSError:
            return None
        return f"{boot}:{stat.rsplit(')', 1)[1].split()[19]}"   # after the name, which may contain spaces
    try:
        r = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True, timeout=5,
                           env={**os.environ, "LC_ALL": "C"})
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip()


def _windows(pid: int) -> str | None:
    import ctypes
    from ctypes import wintypes

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = wintypes.HANDLE
    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    k.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    h = k.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return "" if ctypes.get_last_error() == 87 else None   # ERROR_INVALID_PARAMETER: no such pid
    try:
        code = wintypes.DWORD()
        if k.GetExitCodeProcess(h, ctypes.byref(code)) and code.value != 259:   # STILL_ACTIVE
            return ""   # ended, but somebody still holds a handle to it
        t = [wintypes.FILETIME() for _ in range(4)]
        if not k.GetProcessTimes(h, *map(ctypes.byref, t)):
            return None
        return str(t[0].dwHighDateTime << 32 | t[0].dwLowDateTime)
    finally:
        k.CloseHandle(h)


@lru_cache(maxsize=1)
def _own(pid: int) -> str | None:
    return start_token(pid)


def own_token() -> str | None:
    return _own(os.getpid())


def is_alive(pid: int, token: str | None) -> bool:
    """False only when it is certain that the process is gone."""
    now = start_token(pid)
    if now is None:
        return True
    return now != "" and (not token or now == token)
