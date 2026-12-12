"""Same-controller Windows kernel-object continuity, never persistent authority.

An enrollment, a JSON receipt, monotonic uptime or a loader GUID cannot recreate
this capability. Two non-inheritable duplicate handles stay in this interpreter;
CompareObjectHandles verifies both the child and its original live controller.
System-time bias is recorded, not used as a reboot discriminator in this scope.
"""
import copy
import ctypes as c
from ctypes import wintypes as w
import os
import struct
import uuid
import weakref

from .development_five_gates_v1 import require
from .recovery_registry import lookup_mechanism

KIND = "retained_windows_process_continuity"
SIGNATURE = "HP_LIVE_RETAINED_PROCESS_REJECTED_BY_NATIVE_BOOT_TIME_BIAS_DRIFT"
METHOD = "SAME_CONTROLLER_DUPLICATE_KERNEL_OBJECT_AND_MONOTONIC_V1"


def sample():
    from . import development_windows_owner_evidence_v1 as n
    k = n.dll("kernel32")
    qpc, frequency = c.c_longlong(), c.c_longlong()
    require(n.api(k, "QueryPerformanceCounter", w.BOOL, c.POINTER(c.c_longlong))(c.byref(qpc))
            and n.api(k, "QueryPerformanceFrequency", w.BOOL, c.POINTER(c.c_longlong))(c.byref(frequency))
            and qpc.value > 0 and frequency.value > 0, "PORTABLE_MONOTONIC_QPC_UNAVAILABLE")
    interrupt, unbiased = c.c_ulonglong(), c.c_ulonglong()
    # Win32 realtime API-set exports resolve through KernelBase on this HP;
    # kernel32 does not export these names. Resolve the reviewed system API-set.
    realtime = n.dll("api-ms-win-core-realtime-l1-1-2")
    require(all(hasattr(realtime, name) for name in ("QueryInterruptTimePrecise", "QueryUnbiasedInterruptTimePrecise")),
            "PORTABLE_MONOTONIC_NATIVE_API_UNAVAILABLE")
    n.api(realtime, "QueryInterruptTimePrecise", None, c.POINTER(c.c_ulonglong))(c.byref(interrupt))
    n.api(realtime, "QueryUnbiasedInterruptTimePrecise", None, c.POINTER(c.c_ulonglong))(c.byref(unbiased))
    require(interrupt.value > 0 and unbiased.value > 0, "PORTABLE_MONOTONIC_TIME_UNAVAILABLE")
    return {**n.boot_sample(), "qpc": qpc.value, "qpc_frequency": frequency.value,
            "interrupt_100ns": interrupt.value, "unbiased_100ns": unbiased.value,
            "tick_ms": n.api(k, "GetTickCount64", c.c_ulonglong)()}


def check_samples(first, last):
    # Only called behind the live object checks. Not a cross-process boot test.
    for value in (first, last):
        raw90, raw3 = bytes.fromhex(value["class90_hex"]), bytes.fromhex(value["class3_hex"])
        require(len(raw90) == 32 and len(raw3) == 48, "PORTABLE_CONTINUITY_RAW_ABI_CHANGED")
        boot, current = struct.unpack_from("<qq", raw3)
        require(value["boot"] == {"boot_id": str(uuid.UUID(bytes_le=raw90[:16])),
            "firmware": struct.unpack_from("<I", raw90, 16)[0], "boot_time_100ns": boot,
            "method": "NtQuerySystemInformation:90:32+3:48"}
            and uuid.UUID(value["boot"]["boot_id"]).int != 0
            and value["boot"]["firmware"] in (1, 2) and 116444736000000000 < boot <= current,
            "PORTABLE_CONTINUITY_RAW_BOOT_CHANGED")
    require(all(first["boot"][key] == last["boot"][key]
                for key in ("boot_id", "firmware", "method")), "PORTABLE_PROCESS_BOOT_CHANGED")
    require(type(first["qpc_frequency"]) is int and type(last["qpc_frequency"]) is int
            and first["qpc_frequency"] == last["qpc_frequency"] > 0
            and all(type(first[key]) is int and type(last[key]) is int
                    and 0 < first[key] <= last[key]
                    for key in ("qpc", "interrupt_100ns", "unbiased_100ns", "tick_ms")),
            "PORTABLE_MONOTONIC_RESET_OR_DRIFT")


def _close(k, handles):
    from . import development_windows_owner_evidence_v1 as n
    for handle in handles:
        n.api(k, "CloseHandle", w.BOOL, w.HANDLE)(handle)


class RetainedBinding:
    def __init__(self, process, start):
        from . import development_windows_owner_evidence_v1 as n
        require(lookup_mechanism(KIND, SIGNATURE) == METHOD, "PORTABLE_CONTINUITY_NOT_REGISTERED")
        self.process = weakref.ref(process)
        self.handle, self.start = process.handle, copy.deepcopy(start)
        self.k, self.compare = n.dll("kernel32"), n.api(n.dll("kernelbase"), "CompareObjectHandles", w.BOOL, w.HANDLE, w.HANDLE)
        self.current = n.api(self.k, "GetCurrentProcess", w.HANDLE)()
        self.pid = os.getpid()
        self.machine = n.machine_name()
        handles = []
        try:
            for original in (process.handle, self.current):
                duplicate = w.HANDLE()
                require(n.api(self.k, "DuplicateHandle", w.BOOL, w.HANDLE, w.HANDLE, w.HANDLE,
                              c.POINTER(w.HANDLE), w.DWORD, w.BOOL, w.DWORD)(
                    self.current, original, self.current, c.byref(duplicate), 0, False, 2),
                    "PORTABLE_RETAINED_DUPLICATE_UNAVAILABLE")
                handles.append(duplicate.value)
            self.anchor, self.controller = handles
            self.controller_identity = n.process_identity(n.kernel.Process(self.k, self.controller, self.pid))
            self.check_objects(process, start)
            self.first = sample()
            check_samples(self.first, self.first)
            # Enrollment/start authority remains exact. No retrospective drift exception.
            require(self.first["boot"] == start["boot"], "PORTABLE_PROCESS_BOOT_CHANGED")
            self.last = copy.deepcopy(self.first)
        except BaseException:
            _close(self.k, handles)
            raise
        self.finalizer = weakref.finalize(process, _close, self.k, handles)

    def check_objects(self, process, start):
        from . import development_windows_owner_evidence_v1 as n
        require(self.process() is process and self.handle == process.handle and self.start == start
                and os.getpid() == self.pid, "PORTABLE_ORIGINAL_RETAINED_HANDLE_REQUIRED")
        require(self.compare(self.current, self.controller)
                and self.compare(process.handle, self.anchor), "PORTABLE_RETAINED_KERNEL_OBJECT_CHANGED")
        get_pid = n.api(self.k, "GetProcessId", w.DWORD, w.HANDLE)
        require(get_pid(process.handle) == get_pid(self.anchor) == start["pid"] == process.pid
                and process.times()[0] == start["creation_100ns"], "PORTABLE_PROCESS_REUSED_OR_CHANGED")
        require(n.process_identity(n.kernel.Process(self.k, self.controller, self.pid)) == self.controller_identity,
                "PORTABLE_ORIGINAL_CONTROLLER_CHANGED")

    def start_evidence(self):
        return copy.deepcopy({"method": METHOD, "machine": self.machine, "controller": self.controller_identity,
            "original_handle": self.handle, "anchor_handle": self.anchor, "controller_handle": self.controller,
            "sample": self.first})

    def verify(self, process, start):
        from . import development_windows_owner_evidence_v1 as n
        require(self.finalizer.alive, "PORTABLE_ORIGINAL_RETAINED_HANDLE_REQUIRED")
        self.check_objects(process, start)
        last = sample()
        require(n.machine_name() == self.machine, "PORTABLE_RETAINED_MACHINE_CHANGED")
        if self.machine != "HP":
            require(last["boot"] == self.first["boot"], "PORTABLE_PROCESS_BOOT_CHANGED")
        check_samples(self.last, last)
        self.check_objects(process, start)
        self.last = copy.deepcopy(last)
        return {"method": METHOD, "start": self.start_evidence(), "end": last,
                "same_child_object": True, "same_live_controller_object": True,
                "boot_time_delta_100ns": last["boot"]["boot_time_100ns"] - self.first["boot"]["boot_time_100ns"]}

    def close(self):
        self.finalizer()


def binding(process, start):
    retained = getattr(process, "_portable_binding", None)
    require(type(retained) is RetainedBinding and retained.start == start,
            "PORTABLE_ORIGINAL_RETAINED_HANDLE_REQUIRED")
    return retained
