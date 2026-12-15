"""Kernel identity and terminal observation for the Zenbook owner guard."""
from contextlib import contextmanager
import ctypes
from ctypes import wintypes as w
import os

from .development_five_gates_v1 import require


def _kernel():
    require(os.name == "nt", "ZENBOOK_WINDOWS_REQUIRED")
    return ctypes.WinDLL("kernel32", use_last_error=True)


def filetime(value):
    return (value.dwHighDateTime << 32) | value.dwLowDateTime


def _api(dll, name, result, *args):
    function = getattr(dll, name)
    function.restype, function.argtypes = result, args
    return function


def token_elevated():
    k = _kernel()
    a = ctypes.WinDLL("advapi32", use_last_error=True)
    current = _api(k, "GetCurrentProcess", w.HANDLE)
    open_token = _api(a, "OpenProcessToken", w.BOOL, w.HANDLE, w.DWORD, ctypes.POINTER(w.HANDLE))
    get_info = _api(a, "GetTokenInformation", w.BOOL, w.HANDLE, ctypes.c_int,
                    ctypes.c_void_p, w.DWORD, ctypes.POINTER(w.DWORD))
    close = _api(k, "CloseHandle", w.BOOL, w.HANDLE)
    token, elevated, length = w.HANDLE(), w.DWORD(), w.DWORD()
    require(open_token(current(), 8, ctypes.byref(token)), "ZENBOOK_TOKEN_UNAVAILABLE")
    try:
        require(get_info(token, 20, ctypes.byref(elevated), ctypes.sizeof(elevated), ctypes.byref(length)),
                "ZENBOOK_TOKEN_ELEVATION_UNAVAILABLE")
        return bool(elevated.value)
    finally:
        close(token)


def command_argv(command):
    k = _kernel()
    s = ctypes.WinDLL("shell32", use_last_error=True)
    parse = _api(s, "CommandLineToArgvW", ctypes.POINTER(w.LPWSTR), w.LPCWSTR, ctypes.POINTER(ctypes.c_int))
    free = _api(k, "LocalFree", ctypes.c_void_p, ctypes.c_void_p)
    count = ctypes.c_int()
    argv = parse(command, ctypes.byref(count))
    require(bool(argv), "ZENBOOK_KERNEL_COMMAND_LINE_INVALID")
    try:
        return argv[:count.value]
    finally:
        free(argv)


class Process:
    def __init__(self, kernel, handle, pid):
        self.kernel, self.handle, self.pid = kernel, handle, pid

    def times(self):
        get_times = _api(self.kernel, "GetProcessTimes", w.BOOL, w.HANDLE, *([ctypes.POINTER(w.FILETIME)] * 4))
        times = [w.FILETIME() for _ in range(4)]
        require(get_times(self.handle, *(ctypes.byref(value) for value in times)), "ZENBOOK_KERNEL_TIMES_UNAVAILABLE")
        return filetime(times[0]), filetime(times[1])

    def identity(self):
        query_image = _api(self.kernel, "QueryFullProcessImageNameW", w.BOOL, w.HANDLE, w.DWORD,
                           w.LPWSTR, ctypes.POINTER(w.DWORD))
        query_session = _api(self.kernel, "ProcessIdToSessionId", w.BOOL, w.DWORD, ctypes.POINTER(w.DWORD))
        image, length, session = ctypes.create_unicode_buffer(32768), w.DWORD(32768), w.DWORD()
        require(query_image(self.handle, 0, image, ctypes.byref(length))
                and query_session(self.pid, ctypes.byref(session)), "ZENBOOK_KERNEL_IMAGE_OR_SESSION_UNAVAILABLE")
        creation, exited = self.times()
        require(not exited, "ZENBOOK_PROCESS_ALREADY_EXITED")
        return {"pid": self.pid, "creation_100ns": creation, "session_id": session.value, "image": image.value}

    def terminal(self, wait_ms=0):
        wait = _api(self.kernel, "WaitForSingleObject", w.DWORD, w.HANDLE, w.DWORD)
        result = wait(self.handle, wait_ms)
        if result == 258:
            return None
        require(result == 0, "ZENBOOK_KERNEL_WAIT_FAILED")
        get_exit = _api(self.kernel, "GetExitCodeProcess", w.BOOL, w.HANDLE, ctypes.POINTER(w.DWORD))
        code = w.DWORD()
        creation, exited = self.times()
        require(get_exit(self.handle, ctypes.byref(code)) and exited >= creation, "ZENBOOK_KERNEL_EXIT_UNAVAILABLE")
        return {"pid": self.pid, "creation_100ns": creation, "exit_100ns": exited, "exit_code": code.value}


@contextmanager
def open_process(pid):
    require(type(pid) is int and 0 < pid < 2**32, "ZENBOOK_PROCESS_ID_INVALID")
    k = _kernel()
    open_ = _api(k, "OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
    close = _api(k, "CloseHandle", w.BOOL, w.HANDLE)
    handle = open_(0x101000, False, pid)  # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION
    require(bool(handle), "ZENBOOK_PROCESS_HANDLE_UNAVAILABLE")
    process = Process(k, handle, pid)
    try:
        yield process
    finally:
        retained = getattr(process, "_portable_binding", None)
        if callable(getattr(retained, "close", None)):
            retained.close()
        close(handle)
