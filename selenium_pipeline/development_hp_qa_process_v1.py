"""Retained native Windows QA subprocesses, suspended until contained and witnessed.

No shell, token substitution, ACL edits, Scheduler access or process adoption.
The intent and streams survive controller loss; a missing terminal is uncertain.
"""
from __future__ import annotations

import ctypes as c
from ctypes import wintypes as w
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import time

from .development_five_gates_v1 import ContinuityHold, require


MAX_QA_WAIT_SECONDS = 2400


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def encode(value):
    return (json.dumps(value, sort_keys=True, indent=2) + "\n").encode("utf8")


def regular(path, *, directory=False):
    """Inspect every lexical component before resolving; junctions are reparse points."""
    path = Path(path)
    require(path.is_absolute() and str(path) == str(path.absolute()), "QA_ABSOLUTE_PATH_REQUIRED")
    require(not str(path).startswith(("\\\\", "//")), "QA_LOCAL_PATH_REQUIRED")
    for part in path.parts[1:]:
        require(part not in (".", "..") and part.rstrip(" .") == part
                and not any(ch in part for ch in ':*?<>|"\r\n'), "QA_UNSAFE_PATH_COMPONENT")
    for component in [*reversed(path.parents), path]:
        info = component.lstat()  # PermissionError is never converted to absence.
        require(not stat.S_ISLNK(info.st_mode)
                and not getattr(info, "st_file_attributes", 0) & 0x400,
                "QA_REPARSE_PATH_REJECTED")
    require(path.is_dir() if directory else path.is_file(), "QA_REGULAR_PATH_REQUIRED")
    return path


def write_once(path, raw):
    path = Path(path)
    regular(path.parent, directory=True)
    with path.open("xb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    require(regular(path).read_bytes() == raw, "QA_EVIDENCE_WRITE_CHANGED")


def read_record(path):
    raw = regular(path).read_bytes()
    require(len(raw) <= 4 * 1024 * 1024, "QA_RECORD_TOO_LARGE")
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, "QA_DUPLICATE_JSON_KEY")
            result[key] = value
        return result
    return json.loads(raw, object_pairs_hook=unique,
                      parse_constant=lambda _: require(False, "QA_NONFINITE_JSON"))


def execute(argv, *, cwd, folder, timeout=600, independent=False):
    """Run exactly once. Kernel handle, image, token and terminal exit are retained."""
    from . import development_windows_owner_evidence_v1 as native
    from . import development_zenbook_windows_observer_v1 as observer
    from .development_windows_job_v1 import _ExtendedLimit

    require(os.name == "nt" and type(argv) is list and argv
            and all(type(arg) is str and "\0" not in arg for arg in argv), "QA_NATIVE_ARGV_REQUIRED")
    require(type(timeout) is int and 1 <= timeout <= MAX_QA_WAIT_SECONDS, "QA_TIMEOUT_BOUND")
    folder, cwd = regular(folder, directory=True), regular(cwd, directory=True)
    executable = regular(argv[0])
    image_sha = sha(executable.read_bytes())
    if independent:
        observed = native.observe_current()
        owner = native.ordinary_owner(observed)
    else:
        # Author subprocess evidence needs no registered owner profile access.
        # Keep the actual restricted token visible; never label it independent.
        with observer.open_process(os.getpid()) as current:
            observed = {"machine": native.machine_name(), "boot": native.boot_identity(),
                        "process": native.process_identity(current)}
        owner = None
    # Author/hosted Windows fixtures attest their actual restricted token.
    # Only the independent production route requires the HP owner.
    require(not independent or native.machine_name().casefold() == "hp", "QA_HP_ONLY")
    intent = {"argv": argv, "cwd": str(cwd), "interpreter_sha256": image_sha,
              "observer": observed, "independent_requested": independent,
              "continuity_method": "SAME_CONTROLLER_DUPLICATE_KERNEL_OBJECT_AND_MONOTONIC_V1",
              "timeout_seconds": timeout,
              "status": "PROCESS_OUTCOME_UNCERTAIN_NO_REPLAY"}
    write_once(folder / "intent.json", encode(intent))
    env = {key: value for key, value in os.environ.items()
           if not key.upper().startswith(("PYTHON", "PYTEST", "PIP_"))}
    env.update(TMP=str(folder), TEMP=str(folder), PYTHONDONTWRITEBYTECODE="1", PIP_CONFIG_FILE=os.devnull,
               PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTHONIOENCODING="utf-8")
    kernel = native.dll("kernel32")
    api = native.api
    job = api(kernel, "CreateJobObjectW", w.HANDLE, c.c_void_p, w.LPCWSTR)(None, None)
    require(bool(job), "QA_JOB_UNAVAILABLE")
    process = retained = None
    start = terminal = None
    error = None
    try:
        limits = _ExtendedLimit()
        limits.basic.LimitFlags = 0x2000
        require(api(kernel, "SetInformationJobObject", w.BOOL, w.HANDLE, c.c_int, c.c_void_p, w.DWORD)(
            job, 9, c.byref(limits), c.sizeof(limits)), "QA_JOB_LIMITS_UNAVAILABLE")
        with (folder / "stdout.raw").open("xb") as out, (folder / "stderr.raw").open("xb") as err:
            process = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                stdout=out, stderr=err, shell=False,
                creationflags=0x04 | subprocess.CREATE_NO_WINDOW)
            require(api(kernel, "AssignProcessToJobObject", w.BOOL, w.HANDLE, w.HANDLE)(
                job, int(process._handle)), "QA_CONTAINMENT_UNAVAILABLE")
            retained = observer.Process(kernel, int(process._handle), process.pid)
            start = (native.bind_start(retained, owner, observed["boot"]) if independent
                     else native.retain_start(retained, observed["boot"]))
            require(Path(start["image"]) == executable
                    and sha(executable.read_bytes()) == image_sha, "QA_INTERPRETER_IMAGE_DRIFT")
            write_once(folder / "start.json", encode(start))
            write_once(folder / "start-continuity.json", encode(retained._portable_binding.start_evidence()))
            resume = api(native.dll("ntdll"), "NtResumeProcess", c.c_long, w.HANDLE)
            require(resume(int(process._handle)) == 0, "QA_RESUME_UNCERTAIN")
            process.wait(timeout=timeout)
            terminal = native.bind_terminal(retained, start)
            require(terminal["status"] == "EXITED_HANDLE_OBSERVED"
                    and terminal["terminal"]["exit_code"] == process.returncode,
                    "QA_TERMINAL_EXIT_UNCERTAIN")
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        error = {"type": type(exc).__name__, "detail": str(exc)}
    finally:
        # Also kills descendants if the direct child exits or the controller fails.
        api(kernel, "CloseHandle", w.BOOL, w.HANDLE)(job)
        if process is not None:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=15)
        if retained is not None and getattr(retained, "_portable_binding", None) is not None:
            retained._portable_binding.close()
    streams = {}
    for name in ("stdout", "stderr"):
        path = folder / (name + ".raw")
        if path.exists():
            streams[name + "_sha256"] = sha(regular(path).read_bytes())
    record = {"status": "TERMINAL" if terminal and error is None else "UNCERTAIN",
              "start": start, "terminal": terminal, "error": error, "argv": argv,
              "interpreter_sha256": image_sha, "timeout_seconds": timeout, **streams}
    write_once(folder / "terminal.json", encode(record))
    return record
