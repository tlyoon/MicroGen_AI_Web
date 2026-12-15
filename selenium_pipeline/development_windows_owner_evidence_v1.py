"""Read-only Windows owner and retained-process evidence; no CIM dependency.

Observations are evidence, never enrollment authority. The installed owner guard
must independently authorize their exact source and machine-local descriptor.
Only query/token/read-control rights are used. No privilege is enabled here.
"""
from contextlib import contextmanager
import copy
import ctypes as c
from ctypes import wintypes as w
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import uuid
import winreg

from . import development_zenbook_windows_observer_v1 as kernel
from .development_five_gates_v1 import require


api = kernel._api
WRITE = 0xD0156 | 0x10000000 | 0x40000000  # replace/delete/DACL/owner + generic writes
TRUSTED = {"S-1-5-18", "S-1-5-32-544"}
TRUSTED_INSTALLER = "S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464"


def dll(name):
    require(os.name == "nt", "PORTABLE_WINDOWS_REQUIRED")
    return c.WinDLL(name, use_last_error=True, winmode=0x800)  # System32 only


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def sid_string(pointer):
    a, k = dll("advapi32"), dll("kernel32")
    out = w.LPWSTR()
    require(api(a, "IsValidSid", w.BOOL, c.c_void_p)(pointer), "PORTABLE_SID_INVALID")
    require(api(a, "ConvertSidToStringSidW", w.BOOL, c.c_void_p, c.POINTER(w.LPWSTR))(
        pointer, c.byref(out)), "PORTABLE_SID_READ_UNAVAILABLE")
    try:
        return out.value
    finally:
        api(k, "LocalFree", c.c_void_p, c.c_void_p)(out)


@contextmanager
def process_token(handle):
    a, k = dll("advapi32"), dll("kernel32")
    token = w.HANDLE()
    require(api(a, "OpenProcessToken", w.BOOL, w.HANDLE, w.DWORD, c.POINTER(w.HANDLE))(
        handle, 8, c.byref(token)), "PORTABLE_TOKEN_QUERY_UNAVAILABLE")
    try:
        yield token
    finally:
        api(k, "CloseHandle", w.BOOL, w.HANDLE)(token)


def token_information(token, kind):
    get = api(dll("advapi32"), "GetTokenInformation", w.BOOL, w.HANDLE, c.c_int,
              c.c_void_p, w.DWORD, c.POINTER(w.DWORD))
    size = w.DWORD()
    get(token, kind, None, 0, c.byref(size))
    require(0 < size.value <= 65536, "PORTABLE_TOKEN_INFORMATION_SIZE")
    data = c.create_string_buffer(size.value)
    require(get(token, kind, data, len(data), c.byref(size)), "PORTABLE_TOKEN_INFORMATION_UNAVAILABLE")
    return data


def token_identity(handle):
    with process_token(handle) as token:
        user = token_information(token, 1)  # TOKEN_USER.Sid is the first pointer
        sid = sid_string(c.cast(user, c.POINTER(c.c_void_p))[0])
        stats = token_information(token, 10)  # TOKEN_STATISTICS.AuthenticationId, TOKEN_TYPE
        require(len(stats) == 56, "PORTABLE_TOKEN_STATISTICS_ABI")
        auth = struct.unpack_from("<Q", stats, 8)[0]
        token_type = struct.unpack_from("<I", stats, 24)[0]
        scalar = lambda kind: struct.unpack_from("<I", token_information(token, kind))[0]
        groups = token_information(token, 2)
        count = struct.unpack_from("<I", groups)[0]
        class Group(c.Structure):
            _fields_ = [("sid", c.c_void_p), ("attributes", w.DWORD)]
        offset = c.alignment(Group)
        require(count <= 1024 and offset + count * c.sizeof(Group) <= len(groups),
                "PORTABLE_TOKEN_GROUPS_ABI")
        interactive = False
        for index in range(count):
            group = Group.from_buffer(groups, offset + index * c.sizeof(Group))
            if sid_string(group.sid) == "S-1-5-4" and group.attributes & 4 and not group.attributes & 16:
                interactive = True
        integrity = token_information(token, 25)
        integrity_sid = sid_string(c.cast(integrity, c.POINTER(c.c_void_p))[0])
        restricted = bool(api(dll("advapi32"), "IsTokenRestricted", w.BOOL, w.HANDLE)(token))
        return {"sid": sid, "session_id": scalar(12), "authentication_id": f"{auth:016x}",
                "elevated": bool(scalar(20)), "appcontainer": bool(scalar(29)),
                "restricted": restricted, "primary": token_type == 1,
                "interactive": interactive, "integrity_sid": integrity_sid}


def boot_sample():
    # SystemBootEnvironmentInformation (0x5a), Windows 8+ native ABI. This
    # information class is not a stable public Win32 contract. Reject any
    # unavailable API, NTSTATUS, changed length, firmware value or empty GUID.
    # Never approximate a boot identity from wallclock minus uptime.
    data, length = c.create_string_buffer(32), w.ULONG()
    status = api(dll("ntdll"), "NtQuerySystemInformation", c.c_long, c.c_int,
                 c.c_void_p, w.ULONG, c.POINTER(w.ULONG))(90, data, len(data), c.byref(length))
    require(status == 0 and length.value == 32, "PORTABLE_KERNEL_BOOT_UNAVAILABLE")
    identifier = uuid.UUID(bytes_le=data.raw[:16])
    firmware = struct.unpack_from("<I", data, 16)[0]
    require(identifier.int != 0 and firmware in (1, 2), "PORTABLE_KERNEL_BOOT_AMBIGUOUS")
    # The boot-environment GUID alone can identify a loader entry. Bind the
    # actual native boot time too; never call the GUID alone a boot session.
    clock, clock_length = c.create_string_buffer(48), w.ULONG()
    status = api(dll("ntdll"), "NtQuerySystemInformation", c.c_long, c.c_int,
                 c.c_void_p, w.ULONG, c.POINTER(w.ULONG))(3, clock, len(clock), c.byref(clock_length))
    require(status == 0 and clock_length.value == 48, "PORTABLE_KERNEL_BOOT_TIME_UNAVAILABLE")
    boot_time, current_time = struct.unpack_from("<qq", clock)
    require(116444736000000000 < boot_time <= current_time, "PORTABLE_KERNEL_BOOT_TIME_AMBIGUOUS")
    return {"boot": {"boot_id": str(identifier), "boot_time_100ns": boot_time, "firmware": firmware,
            "method": "NtQuerySystemInformation:90:32+3:48"},
            "class90_hex": data.raw.hex(), "class3_hex": clock.raw.hex()}


def boot_identity():
    # Exact equality remains the persistent enrollment/Scheduler requirement.
    # Class 3 is time-of-day data, not an immutable per-boot counter.
    return boot_sample()["boot"]


def machine_name():
    data, size = c.create_unicode_buffer(256), w.DWORD(256)
    require(api(dll("kernel32"), "GetComputerNameExW", w.BOOL, c.c_int, w.LPWSTR,
                c.POINTER(w.DWORD))(5, data, c.byref(size)) and data.value,
            "PORTABLE_MACHINE_UNAVAILABLE")
    return data.value.upper()


def registered_profile(handle, sid):
    with process_token(handle) as token:
        data, size = c.create_unicode_buffer(32768), w.DWORD(32768)
        require(api(dll("userenv"), "GetUserProfileDirectoryW", w.BOOL, w.HANDLE, w.LPWSTR,
                    c.POINTER(w.DWORD))(token, data, c.byref(size)), "PORTABLE_TOKEN_PROFILE_UNAVAILABLE")
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                        "SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion\\ProfileList\\" + sid,
                        0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
        registered, kind = winreg.QueryValueEx(key, "ProfileImagePath")
    # Expansion would trust inherited environment; ambiguous registration holds.
    require(kind in (winreg.REG_SZ, winreg.REG_EXPAND_SZ) and "%" not in registered
            and os.path.normcase(registered) == os.path.normcase(data.value),
            "PORTABLE_REGISTERED_PROFILE_MISMATCH")
    profile = Path(data.value)
    require(profile.is_absolute() and profile.drive.upper() == "C:" and len(profile.parts) == 3
            and profile.parts[1].casefold() == "users"
            and profile.name.casefold() not in ("public", "default"), "PORTABLE_PROFILE_NOT_LOCAL")
    return str(profile)


def process_identity(process, *, allow_exited=False):
    # All token/image/time reads refer to the retained handle. No token or
    # session query by PID can accidentally attest a replacement process.
    creation, exited = process.times()
    require(creation > 0 and (allow_exited or not exited), "PORTABLE_PROCESS_NOT_LIVE")
    token = token_identity(process.handle)
    image, size = c.create_unicode_buffer(32768), w.DWORD(32768)
    require(api(process.kernel, "QueryFullProcessImageNameW", w.BOOL, w.HANDLE, w.DWORD,
                w.LPWSTR, c.POINTER(w.DWORD))(process.handle, 0, image, c.byref(size)),
            "PORTABLE_PROCESS_IMAGE_UNAVAILABLE")
    require(process.times()[0] == creation, "PORTABLE_PROCESS_CREATION_CHANGED")
    return {"pid": process.pid, "creation_100ns": creation, "image": image.value, "token": token}


def observe_current():
    with kernel.open_process(os.getpid()) as process:
        observed = process_identity(process)
        return {"machine": machine_name(), "profile": registered_profile(process.handle, observed["token"]["sid"]),
                "boot": boot_identity(), "process": observed}


def diagnostic():
    """Independent bounded observations, including original native error codes."""
    values = {}
    with kernel.open_process(os.getpid()) as process:
        for name, read in (("machine", machine_name), ("boot", boot_identity),
                           ("process", lambda: process_identity(process)),
                           ("profile", lambda: registered_profile(process.handle,
                               token_identity(process.handle)["sid"]))):
            try:
                values[name] = {"status": "OBSERVED_UNENROLLED", "value": read()}
            except (ValueError, OSError) as exc:
                values[name] = {"status": "HELD", "reason": str(exc), "native_error": c.get_last_error()}
    return {"status": "DIAGNOSTIC_ONLY_NO_ENROLLMENT_AUTHORITY", "components": values}


def ordinary_owner(observed):
    require(type(observed) is dict and set(observed) == {"machine", "profile", "boot", "process"},
            "PORTABLE_OWNER_EVIDENCE_SCHEMA")
    boot, process = observed["boot"], observed["process"]
    require(type(boot) is dict and set(boot) == {"boot_id", "boot_time_100ns", "firmware", "method"}
            and type(boot["boot_id"]) is str
            and re.fullmatch(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", boot["boot_id"])
            and uuid.UUID(boot["boot_id"]).int != 0 and type(boot["firmware"]) is int
            and boot["firmware"] in (1, 2) and type(boot["boot_time_100ns"]) is int
            and boot["boot_time_100ns"] > 116444736000000000
            and boot["method"] == "NtQuerySystemInformation:90:32+3:48",
            "PORTABLE_KERNEL_BOOT_EVIDENCE_REQUIRED")
    require(type(process) is dict and set(process) == {"pid", "creation_100ns", "image", "token"}
            and type(process["pid"]) is int and 0 < process["pid"] < 2**32
            and type(process["creation_100ns"]) is int and process["creation_100ns"] > 116444736000000000
            and type(process["image"]) is str and Path(process["image"]).is_absolute(),
            "PORTABLE_KERNEL_PROCESS_EVIDENCE_REQUIRED")
    token = observed["process"]["token"]
    require(type(token) is dict and set(token) == {"sid", "session_id", "authentication_id", "elevated",
                "appcontainer", "restricted", "primary", "interactive", "integrity_sid"}
            and type(token["sid"]) is str and re.fullmatch(r"S-1-5-21-(?:[0-9]+-){3}[0-9]+", token["sid"])
            and type(token["session_id"]) is int and type(token["authentication_id"]) is str
            and re.fullmatch(r"[0-9a-f]{16}", token["authentication_id"])
            and all(type(token[key]) is bool for key in ("elevated", "appcontainer", "restricted", "primary", "interactive")),
            "PORTABLE_NATIVE_TOKEN_EVIDENCE_REQUIRED")
    require(token["elevated"] is False, "PORTABLE_NON_ELEVATED_OWNER_REQUIRED")
    require(token["session_id"] > 0 and token["interactive"] is True and token["primary"] is True,
            "PORTABLE_INTERACTIVE_PRIMARY_TOKEN_REQUIRED")
    require(token["restricted"] is False and token["appcontainer"] is False
            and token["integrity_sid"] == "S-1-16-8192", "PORTABLE_UNRESTRICTED_MEDIUM_OWNER_REQUIRED")
    require(token["authentication_id"] != "0000000000000000", "PORTABLE_LOGON_ID_REQUIRED")
    return {"machine": observed["machine"], "profile": observed["profile"], "boot": observed["boot"],
            "sid": token["sid"], "session_id": token["session_id"],
            "authentication_id": token["authentication_id"]}


def validate_acl(owner, aces, sid, *, ancestor=False, hp_volume_root=False):
    trusted = TRUSTED | {sid}
    require(not hp_volume_root or ancestor, "PORTABLE_VOLUME_ROOT_SCOPE_REQUIRED")
    owners = trusted | {TRUSTED_INSTALLER} if hp_volume_root else trusted if ancestor else {sid}
    require(owner in owners, "PORTABLE_PATH_OWNER_MISMATCH")
    require(type(aces) is list and aces, "PORTABLE_NULL_OR_EMPTY_DACL")
    for ace in aces:
        # Reject conditional, object, callback and unknown ACE semantics.
        require(ace["type"] in (0, 1), "PORTABLE_ACL_SEMANTICS_UNSUPPORTED")
        # INHERIT_ONLY is not effective on the existing volume root. Every
        # existing descendant is separately locked and checked; this grants
        # no trust to a new child inheriting these ACEs.
        if hp_volume_root and ace.get("flags", 0) & 8:
            continue
        mask = (0xD0040 | 0x10000000 | 0x40000000) if ancestor else WRITE
        creator = ancestor and ace["sid"] == "S-1-3-0" and bool(ace.get("flags", 0) & 8)
        require(not (ace["type"] == 0 and ace["mask"] & mask and ace["sid"] not in trusted and not creator),
                "PORTABLE_PATH_SHARED_WRITE")


def handle_acl(handle, sid, *, ancestor=False, hp_volume_root=False):
    a, k = dll("advapi32"), dll("kernel32")
    owner, dacl, sd = c.c_void_p(), c.c_void_p(), c.c_void_p()
    status = api(a, "GetSecurityInfo", w.DWORD, w.HANDLE, c.c_int, w.DWORD,
                 c.POINTER(c.c_void_p), c.c_void_p, c.POINTER(c.c_void_p), c.c_void_p,
                 c.POINTER(c.c_void_p))(handle, 1, 5, c.byref(owner), None, c.byref(dacl), None, c.byref(sd))
    require(status == 0 and bool(sd), "PORTABLE_ACL_READ_UNAVAILABLE")
    try:
        require(bool(dacl), "PORTABLE_NULL_OR_EMPTY_DACL")
        header = c.string_at(dacl, 8)
        size, count = struct.unpack_from("<HH", header, 2)
        require(8 <= size <= 65535 and count <= 4096, "PORTABLE_ACL_SIZE")
        rows = []
        for index in range(count):
            pointer = c.c_void_p()
            require(api(a, "GetAce", w.BOOL, c.c_void_p, w.DWORD, c.POINTER(c.c_void_p))(
                dacl, index, c.byref(pointer)), "PORTABLE_ACE_READ_UNAVAILABLE")
            kind, flags, length, mask = struct.unpack("<BBHI", c.string_at(pointer, 8))
            require(kind in (0, 1) and 16 <= length <= size, "PORTABLE_ACL_SEMANTICS_UNSUPPORTED")
            rows.append({"type": kind, "flags": flags, "mask": mask, "sid": sid_string(pointer.value + 8)})
        owner_sid = sid_string(owner)
        try:
            validate_acl(owner_sid, rows, sid, ancestor=ancestor, hp_volume_root=hp_volume_root)
        except ValueError as exc:
            # Diagnostic evidence, never an alternate admission path.
            exc.acl_evidence = {"owner": owner_sid, "aces": rows, "ancestor": ancestor}
            raise
        return {"owner": owner_sid, "aces": rows}
    finally:
        api(k, "LocalFree", c.c_void_p, c.c_void_p)(sd)


@contextmanager
def locked_path(path, sid, *, directory=False, ancestor=False, hp_volume_root=False):
    """Hold each controlled path against replacement while checking/reading it."""
    k = dll("kernel32")
    require(not hp_volume_root or (directory and ancestor and Path(path) == Path("C:/")
            and machine_name() == "HP"), "PORTABLE_VOLUME_ROOT_SCOPE_REQUIRED")
    open_ = api(k, "CreateFileW", w.HANDLE, w.LPCWSTR, w.DWORD, w.DWORD,
                c.c_void_p, w.DWORD, w.DWORD, w.HANDLE)
    handle = open_(str(path), 0x20000 | (0 if directory else 0x80000000),
                   3 if directory else 1, None, 3, 0x02200000, None)
    require(handle not in (None, c.c_void_p(-1).value), "PORTABLE_LOCAL_PATH_UNAVAILABLE")
    try:
        class Info(c.Structure):
            _fields_ = [("attributes", w.DWORD), ("creation", w.FILETIME), ("access", w.FILETIME),
                        ("write", w.FILETIME), ("volume", w.DWORD), ("size_high", w.DWORD),
                        ("size_low", w.DWORD), ("links", w.DWORD), ("index_high", w.DWORD), ("index_low", w.DWORD)]
        info = Info()
        require(api(k, "GetFileInformationByHandle", w.BOOL, w.HANDLE, c.POINTER(Info))(
            handle, c.byref(info)), "PORTABLE_PATH_INFORMATION_UNAVAILABLE")
        require(not info.attributes & 0x400 and bool(info.attributes & 0x10) == directory
                and (directory or info.links == 1), "PORTABLE_REDIRECTED_OR_SHARED_PATH")
        try:
            security = handle_acl(handle, sid, ancestor=ancestor, hp_volume_root=hp_volume_root)
        except ValueError as exc:
            exc.authority_operand = {"path": str(path), "directory": directory,
                                     "acl": getattr(exc, "acl_evidence", None)}
            raise
        yield handle, {"volume": info.volume, "index": (info.index_high << 32) | info.index_low,
                       "security": security}
    finally:
        api(k, "CloseHandle", w.BOOL, w.HANDLE)(handle)


def read_handle(handle, limit=262144):
    data, count = c.create_string_buffer(limit + 1), w.DWORD()
    require(api(dll("kernel32"), "ReadFile", w.BOOL, w.HANDLE, c.c_void_p, w.DWORD,
                c.POINTER(w.DWORD), c.c_void_p)(handle, data, len(data), c.byref(count), None)
            and 0 < count.value <= limit, "PORTABLE_LOCAL_RECORD_SIZE_OR_READ")
    return data.raw[:count.value]


def console_approval(plan_sha):
    """Future ordinary-owner use only. Never read approval from stdin/arguments."""
    k = dll("kernel32")
    get = api(k, "GetStdHandle", w.HANDLE, w.DWORD)
    stdin, stdout, mode = get(-10), get(-11), w.DWORD()
    for handle in (stdin, stdout):
        require(api(k, "GetConsoleMode", w.BOOL, w.HANDLE, c.POINTER(w.DWORD))(
            handle, c.byref(mode)), "PORTABLE_NATIVE_CONSOLE_APPROVAL_REQUIRED")
    expected = "APPROVE PORTABLE OWNER READBACK " + plan_sha
    message = "Review the exact local proposal. No Scheduler activation is authorized.\r\n" + expected + "\r\n> "
    count = w.DWORD()
    require(api(k, "WriteConsoleW", w.BOOL, w.HANDLE, w.LPCWSTR, w.DWORD,
                c.POINTER(w.DWORD), c.c_void_p)(stdout, message, len(message), c.byref(count), None),
            "PORTABLE_CONSOLE_OUTPUT_UNAVAILABLE")
    data = c.create_unicode_buffer(256)
    require(api(k, "ReadConsoleW", w.BOOL, w.HANDLE, w.LPWSTR, w.DWORD,
                c.POINTER(w.DWORD), c.c_void_p)(stdin, data, 255, c.byref(count), None)
            and data.value.rstrip("\r\n") == expected, "PORTABLE_EXACT_LOCAL_APPROVAL_REQUIRED")


def protect_record(raw, *, unprotect=False):
    """Current-user DPAPI custody; never machine-wide or exported as trust."""
    class Blob(c.Structure):
        _fields_ = [("size", w.DWORD), ("data", c.c_void_p)]
    require(type(raw) is bytes and 0 < len(raw) <= 262144, "PORTABLE_SEAL_INPUT_SIZE")
    buffer, result = c.create_string_buffer(raw), Blob()
    source = Blob(len(raw), c.cast(buffer, c.c_void_p))
    name = "CryptUnprotectData" if unprotect else "CryptProtectData"
    function = api(dll("crypt32"), name, w.BOOL, c.POINTER(Blob), c.c_void_p, c.c_void_p,
                   c.c_void_p, c.c_void_p, w.DWORD, c.POINTER(Blob))
    require(function(c.byref(source), None, None, None, None, 1, c.byref(result)),
            "PORTABLE_MACHINE_LOCAL_SEAL_UNAVAILABLE")
    try:
        require(0 < result.size <= 262144, "PORTABLE_SEAL_OUTPUT_SIZE")
        return c.string_at(result.data, result.size)
    finally:
        api(dll("kernel32"), "LocalFree", c.c_void_p, c.c_void_p)(result.data)


def retain_start(process, boot):
    """Capture live identity and keep it attached to this exact open handle."""
    observed = process_identity(process)
    start = copy.deepcopy({**observed, "boot": boot})
    from .development_retained_process_continuity_v1 import RetainedBinding
    require(getattr(process, "_portable_binding", None) is None, "PORTABLE_RETAINED_START_ALREADY_BOUND")
    process._portable_binding = RetainedBinding(process, start)
    return start


def bind_start(process, owner, boot):
    start = retain_start(process, boot)
    observed = start
    require(owner.get("boot") == boot and observed["token"]["sid"] == owner["sid"]
            and observed["token"]["session_id"] == owner["session_id"]
            and observed["token"]["authentication_id"] == owner["authentication_id"],
            "PORTABLE_PROCESS_OWNER_OR_BOOT_MISMATCH")
    require(observed["token"]["elevated"] is False and observed["token"]["restricted"] is False
            and observed["token"]["appcontainer"] is False and observed["token"]["primary"] is True
            and observed["token"]["interactive"] is True and observed["token"]["integrity_sid"] == "S-1-16-8192",
            "PORTABLE_PROCESS_TOKEN_MISMATCH")
    return start


def bind_terminal(process, start, *, wait_ms=0):
    require(type(wait_ms) is int and 0 <= wait_ms <= 60000, "PORTABLE_BOUNDED_WAIT_REQUIRED")
    from .development_retained_process_continuity_v1 import binding
    retained = binding(process, start)
    retained.verify(process, start)
    require(process.pid == start["pid"] and process.times()[0] == start["creation_100ns"],
            "PORTABLE_PROCESS_REUSED_OR_CHANGED")
    terminal = process.terminal(wait_ms)
    if terminal is None:
        observed = process_identity(process)
        require(observed == {key: start[key] for key in ("pid", "creation_100ns", "image", "token")},
                "PORTABLE_PROCESS_REUSED_OR_CHANGED")
        return {"status": "RUNNING_HANDLE_OBSERVED", "start": start,
                "continuity": retained.verify(process, start)}
    # QueryFullProcessImageNameW may legitimately fail after exit. Original
    # live image/token evidence remains bound to this retained kernel object.
    require(terminal["pid"] == start["pid"] and terminal["creation_100ns"] == start["creation_100ns"]
            and terminal["exit_100ns"] >= start["creation_100ns"] > 0, "PORTABLE_TERMINAL_IDENTITY_MISMATCH")
    return {"status": "EXITED_HANDLE_OBSERVED", "start": start, "terminal": terminal,
            "continuity": retained.verify(process, start)}


if __name__ == "__main__":
    # Diagnostic only: it cannot enroll, approve, dispatch or change the OS.
    try:
        print(json.dumps(diagnostic(), sort_keys=True))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print(json.dumps({"status": "HELD_NATIVE_OBSERVATION", "reason": str(exc)}))
        raise SystemExit(2)
