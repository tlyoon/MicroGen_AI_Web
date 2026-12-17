"""Short protected native tick with a query-only guardian handoff capability.

QA keeps its original no-breakaway containment. Only the protected local tick
has a private breakaway job; its fixed guardian owns a different bounded QA job.
The readonly kernel handle is duplicated into the actual suspended tick, never
interpreted as owner/model authority. No Scheduler, ACL or credential is changed.
"""
import ctypes as c
from ctypes import wintypes as w
import os
from pathlib import Path
import subprocess

from .development_five_gates_v1 import require
from .development_hp_qa_process_v1 import encode, regular, read_record, sha, write_once
from . import development_windows_owner_evidence_v1 as native
from . import development_zenbook_windows_observer_v1 as observer
from .development_windows_job_v1 import _ExtendedLimit
from .recovery_registry import lookup_mechanism

ENVIRONMENT = "MAW_TICK_GUARDIAN_PARENT"


def in_job(process, job=None):
    value = w.BOOL()
    require(native.api(native.dll("kernel32"), "IsProcessInJob", w.BOOL, w.HANDLE, w.HANDLE, c.POINTER(w.BOOL))(
        process, job, c.byref(value)), "HP_TICK_JOB_MEMBERSHIP_UNAVAILABLE")
    return bool(value.value)


def parent_binding(path):
    value = read_record(regular(Path(path)))
    copies = list(Path(path).parent.glob("*.guardian-parent.json"))
    require(len(copies) == 1 and copies[0].name == sha(encode(value)) + ".guardian-parent.json"
            and read_record(copies[0]) == value, "HP_TICK_QUERY_CAPABILITY_CHANGED")
    require(type(value.get("job_handle")) is int and value["job_handle"] > 0
            and value["job_flags"] == 0x2800 and 1 <= value["timeout_seconds"] <= 780,
            "HP_TICK_QUERY_CAPABILITY_INVALID")
    with observer.open_process(os.getpid()) as current:
        identity = native.process_identity(current)
        require(identity == {k: value["tick_start"][k] for k in identity}
                and in_job(current.handle, value["job_handle"]), "HP_TICK_QUERY_CAPABILITY_WRONG_PROCESS")
    return value


def execute_tick(argv, *, cwd, folder, timeout=780, owner=None):
    """Fixed native-owner caller only; author fixtures retain their actual token."""
    require(os.name == "nt" and type(timeout) is int and 1 <= timeout <= 780,
            "HP_TICK_NATIVE_BOUNDED_WAIT_REQUIRED")
    require(lookup_mechanism("maw_authorization_lifecycle",
                "HP_SHORT_TICK_KILL_ON_CLOSE_JOB_TERMINATES_NONBLOCKING_QA_GUARDIAN") ==
            "PRIVATE_TICK_QUERY_HANDOFF_AND_BOUNDED_GUARDIAN_JOB_SEPARATION", "HP_TICK_JOB_RECOVERY_NOT_REGISTERED")
    cwd, folder = regular(Path(cwd), directory=True), regular(Path(folder), directory=True)
    require(type(argv) is list and argv and all(type(a) is str for a in argv), "HP_TICK_NATIVE_ARGV_REQUIRED")
    executable = regular(Path(argv[0])); image = sha(executable.read_bytes())
    observed = native.observe_current() if owner is not None else None
    if owner is not None:
        fresh = native.ordinary_owner(observed)
        require(all(fresh[k] == owner[k] for k in ("machine", "profile", "sid", "session_id", "authentication_id"))
                and fresh["machine"].upper() == "HP", "HP_TICK_GENUINE_OWNER_REQUIRED")
        owner = fresh
    kernel, api = native.dll("kernel32"), native.api
    current_handle = api(kernel, "GetCurrentProcess", w.HANDLE)()
    ancestor = None
    if in_job(current_handle):
        limits = _ExtendedLimit()
        require(api(kernel, "QueryInformationJobObject", w.BOOL, w.HANDLE, c.c_int, c.c_void_p, w.DWORD, c.c_void_p)(
            None, 9, c.byref(limits), c.sizeof(limits), None), "HP_TICK_ANCESTOR_JOB_LIMITS_UNAVAILABLE")
        ancestor = int(limits.basic.LimitFlags)
        # Do not claim a guardian can outlive a destructive enclosing task job.
        require(owner is None or bool(ancestor & 0x1800),
                "HP_TICK_ANCESTOR_JOB_CANNOT_RETAIN_LONG_WORK_OWNER_COMPOSITION_REQUIRED")
    intent = dict(argv=argv, cwd=str(cwd), interpreter_sha256=image, observer=observed,
                  independent_requested=owner is not None, timeout_seconds=timeout,
                  continuity_method="SAME_CONTROLLER_DUPLICATE_KERNEL_OBJECT_AND_MONOTONIC_V1",
                  job_flags=0x2800, enclosing_job_flags=ancestor, status="PROCESS_OUTCOME_UNCERTAIN_NO_REPLAY")
    write_once(folder / "intent.json", encode(intent))
    job = api(kernel, "CreateJobObjectW", w.HANDLE, c.c_void_p, w.LPCWSTR)(None, None)
    require(bool(job), "HP_TICK_JOB_UNAVAILABLE")
    process = retained = start = terminal = None; error = None
    try:
        limits = _ExtendedLimit(); limits.basic.LimitFlags = 0x2800  # KILL_ON_CLOSE | BREAKAWAY_OK
        require(api(kernel, "SetInformationJobObject", w.BOOL, w.HANDLE, c.c_int, c.c_void_p, w.DWORD)(
            job, 9, c.byref(limits), c.sizeof(limits)), "HP_TICK_PRIVATE_JOB_UNAVAILABLE")
        env = {k:v for k,v in os.environ.items() if not k.upper().startswith(("PYTHON", "PYTEST", "PIP_"))}
        env.update(TMP=str(folder), TEMP=str(folder), PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8",
                   **{ENVIRONMENT:str(folder / "guardian-parent.json")})
        with (folder/"stdout.raw").open("xb") as out, (folder/"stderr.raw").open("xb") as err:
            process = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                       shell=False, creationflags=4 | subprocess.CREATE_NO_WINDOW)
            require(api(kernel, "AssignProcessToJobObject", w.BOOL, w.HANDLE, w.HANDLE)(job, int(process._handle)), "HP_TICK_CONTAINMENT_REQUIRED")
            retained = observer.Process(kernel, int(process._handle), process.pid)
            boot = owner["boot"] if owner else native.boot_identity()
            start = native.bind_start(retained, owner, boot) if owner else native.retain_start(retained, boot)
            require(Path(start["image"]) == executable and sha(executable.read_bytes()) == image, "HP_TICK_IMAGE_DRIFT")
            write_once(folder/"start.json", encode(start))
            write_once(folder/"start-continuity.json", encode(retained._portable_binding.start_evidence()))
            query = w.HANDLE()
            require(api(kernel, "DuplicateHandle", w.BOOL, w.HANDLE, w.HANDLE, w.HANDLE, c.POINTER(w.HANDLE), w.DWORD, w.BOOL, w.DWORD)(
                current_handle, job, int(process._handle), c.byref(query), 4, False, 0), "HP_TICK_QUERY_HANDOFF_UNAVAILABLE")
            binding = dict(job_handle=int(query.value), job_flags=0x2800, tick_start=start, source=str(cwd), timeout_seconds=timeout)
            raw = encode(binding)
            write_once(folder/(sha(raw)+".guardian-parent.json"), raw)
            write_once(folder/"guardian-parent.json", raw)
            require(api(native.dll("ntdll"), "NtResumeProcess", c.c_long, w.HANDLE)(int(process._handle)) == 0, "HP_TICK_RESUME_UNCERTAIN")
            process.wait(timeout=timeout)
            terminal = native.bind_terminal(retained, start)
            require(terminal["status"] == "EXITED_HANDLE_OBSERVED", "HP_TICK_TERMINAL_UNCERTAIN")
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        error = dict(type=type(exc).__name__, detail=str(exc))
    finally:
        api(kernel, "CloseHandle", w.BOOL, w.HANDLE)(job)
        if process is not None:
            if process.poll() is None: process.kill()
            process.wait(timeout=15)
        if retained is not None and getattr(retained, "_portable_binding", None): retained._portable_binding.close()
    streams = {name+"_sha256":sha(regular(folder/(name+".raw")).read_bytes()) for name in ("stdout","stderr")
               if (folder/(name+".raw")).exists()}
    record = dict(status="TERMINAL" if terminal and error is None else "UNCERTAIN", start=start, terminal=terminal,
                  error=error, argv=argv, interpreter_sha256=image, timeout_seconds=timeout,
                  **streams)
    write_once(folder/"terminal.json", encode(record))
    return record
