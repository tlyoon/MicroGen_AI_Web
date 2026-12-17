"""Nonblocking native long-stage guardian; no provider, Scheduler or grant writes.

The installed owner supplies a fixed protected guard argv. A tick retains an
actual suspended process start and returns immediately. The guardian retains
the long child's terminal evidence using the original QA executor. Restart may
read an original terminal or prove the same live identity; it never relaunches
an uncertain process or reconstructs terminal custody from a recycled PID.
"""
import ctypes as c
from ctypes import wintypes as w
import os
from pathlib import Path
import subprocess

from .development_hp_qa_process_v1 import encode, regular, read_record, sha, write_once
from .development_five_gates_v1 import require
from . import development_windows_owner_evidence_v1 as native
from . import development_zenbook_windows_observer_v1 as observer

MAX_SECONDS = 2400


class LongStage:
    def __init__(self, root, key):
        import re
        require(re.fullmatch(r"[a-f0-9]{64}", key) is not None, "HP_LONG_STAGE_EXACT_INTENT_REQUIRED")
        self.root = regular(Path(root), directory=True)
        self.folder = self.root / (key + ".long")
        self.key = key

    def record(self, name, value):
        raw = encode(value)
        write_once(self.folder / (sha(raw) + "." + name), raw)
        write_once(self.folder / name, raw)

    def original(self, name):
        value = read_record(self.folder / name)
        copies = list(self.folder.glob("*." + name))
        require(len(copies) == 1 and copies[0].name == sha(encode(value)) + "." + name
                and read_record(copies[0]) == value, "HP_LONG_STAGE_IMMUTABLE_RECORD_CHANGED")
        return value

    def start(self, argv, spec, *, owner=None, tick_parent=None):
        require(os.name == "nt" and type(argv) is list and argv
                and all(type(x) is str and "\0" not in x for x in argv), "HP_LONG_STAGE_NATIVE_ARGV_REQUIRED")
        if self.folder.exists():
            require(read_record(self.folder / "spec.json") == spec, "HP_LONG_STAGE_CHANGED_SOURCE_OR_REQUEST")
            return self.observe()
        require(type(spec["deadline_seconds"]) is int and 1 <= spec["deadline_seconds"] <= MAX_SECONDS,
                "HP_LONG_STAGE_BOUNDED_DEADLINE_REQUIRED")
        self.folder.mkdir()
        write_once(self.folder / "spec.json", encode(spec))
        intent = dict(argv=argv, spec_sha256=sha(encode(spec)), source=spec["source"],
                      independent_requested=owner is not None, key=self.key,
                      private_tick_job_handoff=tick_parent is not None,
                      status="PROCESS_OUTCOME_UNCERTAIN_NO_REPLAY")
        self.record("intent.json", intent)
        executable = regular(Path(argv[0]))
        retained = process = None
        try:
            with (self.folder / "guardian.stdout").open("xb") as out, (self.folder / "guardian.stderr").open("xb") as err:
                process = subprocess.Popen(argv, cwd=spec["source"], stdin=subprocess.DEVNULL,
                    stdout=out, stderr=err, shell=False,
                    creationflags=0x04 | subprocess.CREATE_NO_WINDOW | (0x01000000 if tick_parent else 0))
            retained = observer.Process(native.dll("kernel32"), int(process._handle), process.pid)
            boot = owner["boot"] if owner else native.boot_identity()
            start = native.bind_start(retained, owner, boot) if owner else native.retain_start(retained, boot)
            require(Path(start["image"]) == executable, "HP_LONG_STAGE_EXECUTABLE_CHANGED")
            if tick_parent is not None:
                from .development_hp_tick_process_v1 import in_job
                require(not in_job(int(process._handle), tick_parent["job_handle"]), "HP_LONG_STAGE_STILL_IN_SHORT_TICK_JOB")
            self.record("start.json", start)
            # No job owned by the short tick: closing its handle must not kill
            # valid long work. The guardian owns the bounded child job instead.
            require(native.api(native.dll("ntdll"), "NtResumeProcess", c.c_long, w.HANDLE)(int(process._handle)) == 0,
                    "HP_LONG_STAGE_RESUME_UNCERTAIN_NO_REPLAY")
        except BaseException:
            if process is not None and process.poll() is None: process.kill()
            raise
        finally:
            if retained is not None and getattr(retained, "_portable_binding", None):
                retained._portable_binding.close()
            if process is not None:
                process._handle.Close()
                process._child_created = False  # Intentional detach, no fabricated terminal code.
        return self.observe()

    def observe(self):
        regular(self.folder, directory=True)
        spec, intent = read_record(self.folder / "spec.json"), self.original("intent.json")
        require(intent["key"] == self.key and intent["spec_sha256"] == sha(encode(spec))
                and intent["source"] == spec["source"], "HP_LONG_STAGE_ORIGINAL_CHANGED")
        terminal = self.folder / "worker" / "terminal.json"
        if terminal.exists():
            from . import development_hp_independent_qa_v1 as qa
            proof = qa.verify_process(terminal.parent)
            return dict(status="TERMINAL", proof=proof, actual_start=self.original("start.json"),
                        independent_acceptance=False, provider_calls=0)
        if not (self.folder / "start.json").exists():
            return dict(status="UNCERTAIN", reason="HP_LONG_STAGE_START_MISSING_NO_REPLAY", provider_calls=0)
        original = self.original("start.json")
        require(Path(original["image"]) == Path(intent["argv"][0]), "HP_LONG_STAGE_IMAGE_BINDING_CHANGED")
        try:
            with observer.open_process(original["pid"]) as process:
                fresh = native.retain_start(process, native.boot_identity())
                require(all(fresh[k] == original[k] for k in ("pid", "creation_100ns", "image", "token"))
                        and all(fresh["boot"][k] == original["boot"][k] for k in ("boot_id", "firmware", "method")),
                        "HP_LONG_STAGE_PROCESS_OR_SESSION_CHANGED")
                current = native.bind_terminal(process, fresh)
                require(current["status"] == "RUNNING_HANDLE_OBSERVED", "HP_LONG_STAGE_TERMINAL_CUSTODY_UNAVAILABLE")
                from .development_portable_scheduler_v1 import now, SECOND
                require(0 <= now() - original["creation_100ns"] < (spec["deadline_seconds"] + 60) * SECOND,
                        "HP_LONG_STAGE_DEADLINE_EXCEEDED")
            return dict(status="RUNNING", actual_start=original, intent_sha256=sha(encode(intent)),
                        independent_acceptance=False, provider_calls=0)
        except (OSError, ValueError) as exc:
            return dict(status="UNCERTAIN", reason=str(exc), actual_start=original, provider_calls=0)
