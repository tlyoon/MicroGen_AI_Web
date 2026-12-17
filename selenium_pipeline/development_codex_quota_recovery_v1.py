"""Source-bound same-session quota recovery; no installed authority or CLI entry.

The read-only protocol is initialize/initialized/account/rateLimits/read only.
This source does not provision the native owner ports or authorize a model send.
Controller integration must independently verify authority and original receipts.
"""
from dataclasses import asdict, dataclass
import ctypes as c
from ctypes import wintypes as w
import json
import math
import os
from pathlib import Path
import queue
import re
import subprocess
import threading
import time

from .development_five_gates_v1 import require, ContinuityHold, global_claim_ref
from .development_hp_qa_process_v1 import encode, sha, regular, read_record, write_once
from .development_conditional_codex_supervisor_v1 import lock
from .recovery_registry import lookup_mechanism

KIND = "codex_quota_resume_recovery"
SIGNATURE = "DEFINITE_QUOTA_TERMINAL_STALL_AFTER_ORDINARY_ALLOWANCE_RETURNS"
MECHANISM = "READ_ONLY_ACTUAL_BUDGET_EXACT_ORIGINAL_SESSION_ONE_RESUME_NO_UNCERTAIN_REPLAY"
HEX = re.compile(r"[a-f0-9]{64}")
SESSION = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}")
INITIALIZE = {"id": 0, "method": "initialize", "params": {"clientInfo": {"name": "maw_quota_observer", "version": "1"}}}
INITIALIZED = {"method": "initialized", "params": {}}
READ = {"id": 6, "method": "account/rateLimits/read"}
PASSIVE_SIGNATURE = "READ_ONLY_QUOTA_RPC_INTERRUPTED_BY_REMOTE_CONTROL_STATUS_NOTIFICATION"


class ReadOnlyProtocol:
    """Finite response correlator; passive payloads are discarded, never acted on.

    Only these two notification names are recognized. Their JSON payload is
    deliberately opaque: no status, account, permission or quota is inferred
    from it. Exact envelope, bounded JSON tree, phase, count and timestamp are
    checked even though the payload is discarded. Server requests (any id),
    errors, unknown methods and duplicate responses always fail closed.
    """
    def __init__(self, *, clock=time.time):
        self.clock, self.seen, self.notifications = clock, set(), 0
        self.last_emitted = None

    def accept(self, raw, expected):
        item = unique_json(raw)
        require(type(item) is dict, "QUOTA_INVALID_RESPONSE")
        if "method" not in item:
            require(set(item) == {"id", "result"} and type(item["id"]) is int
                    and item["id"] == expected and expected not in self.seen
                    and type(item["result"]) is dict, "QUOTA_UNEXPECTED_RPC_OR_ERROR")
            self.seen.add(expected)
            return raw
        require(0 in self.seen and "id" not in item, "QUOTA_UNEXPECTED_RPC_OR_ERROR")
        method = item["method"]
        require(method in ("remoteControl/status/changed", "account/rateLimits/updated"),
                "QUOTA_UNEXPECTED_RPC_OR_ERROR")
        require(lookup_mechanism(KIND, PASSIVE_SIGNATURE) ==
                "STRICT_PASSIVE_NOTIFICATION_CORRELATION_WITHOUT_NEW_RPC_OR_AUTHORITY",
                "QUOTA_PASSIVE_RECOVERY_NOT_REGISTERED")
        keys = {"method", "params"}
        if method == "remoteControl/status/changed":
            keys.add("emittedAtMs")
        require(set(item) == keys and type(item["params"]) is dict,
                "QUOTA_PASSIVE_ENVELOPE_INVALID")
        if "emittedAtMs" in item:
            stamp = item["emittedAtMs"]
            now = int(self.clock() * 1000)
            require(type(stamp) is int and now - 300_000 <= stamp <= now + 5_000
                    and (self.last_emitted is None or stamp >= self.last_emitted),
                    "QUOTA_PASSIVE_TIMESTAMP_INVALID")
            self.last_emitted = stamp
        # This is an inert data envelope, not a protocol-extension dispatcher.
        remaining = 128
        def bounded(value, depth=0):
            nonlocal remaining
            remaining -= 1
            require(remaining >= 0 and depth <= 6, "QUOTA_PASSIVE_PAYLOAD_BOUND")
            if type(value) is dict:
                require(len(value) <= 32 and all(type(k) is str and 0 < len(k) <= 128 for k in value),
                        "QUOTA_PASSIVE_PAYLOAD_BOUND")
                for v in value.values(): bounded(v, depth + 1)
            elif type(value) is list:
                require(len(value) <= 32, "QUOTA_PASSIVE_PAYLOAD_BOUND")
                for v in value: bounded(v, depth + 1)
            else:
                require(value is None or type(value) in (bool, int, float, str), "QUOTA_PASSIVE_PAYLOAD_TYPE")
                require(type(value) is not str or len(value) <= 2048, "QUOTA_PASSIVE_PAYLOAD_BOUND")
                require(type(value) is not float or math.isfinite(value), "QUOTA_PASSIVE_NONFINITE_NUMBER")
                require(type(value) is not int or -(2**63) <= value < 2**63, "QUOTA_PASSIVE_INTEGER_BOUND")
        bounded(item["params"])
        self.notifications += 1
        require(self.notifications <= 8, "QUOTA_PASSIVE_NOTIFICATION_FLOOD")
        return None


def registered():
    require(lookup_mechanism(KIND, SIGNATURE) == MECHANISM, "QUOTA_RECOVERY_NOT_REGISTERED")


def hashed(value):
    return type(value) is str and HEX.fullmatch(value) is not None


def unique_json(raw):
    def unique(pairs):
        value = {}
        for key, item in pairs:
            require(key not in value, "QUOTA_DUPLICATE_RESPONSE_FIELD")
            value[key] = item
        return value
    require(type(raw) is bytes and 0 < len(raw) <= 65536, "QUOTA_RESPONSE_BOUND")
    return json.loads(raw, object_pairs_hook=unique, parse_constant=lambda _: require(False, "QUOTA_NONFINITE_RESPONSE"))


@dataclass(frozen=True)
class BudgetReceipt:
    binding_sha256: str
    approval_sha256: str
    response_sha256: str
    observed_at: int
    expires_at: int
    primary_used_percent: float
    secondary_used_percent: float
    ordinary_usage_allowed: bool
    spend_control: str
    schema_version: int = 1


def budget_receipt(raw, *, binding_sha256, approval_sha256, observed_at, now):
    """Discard identifiers/credit balances. Time passage never creates allowance.

    Only the ordinary codex bucket is used; paid/reset credits grant nothing.
    The optional ordinaryUsageAllowed flag may further deny admission. Unknown
    spend controls, unsupported/missing windows and reached limits fail closed.
    """
    require(hashed(binding_sha256) and hashed(approval_sha256), "QUOTA_BUDGET_BINDING_REQUIRED")
    require(type(observed_at) is int and type(now) is int and 0 <= now - observed_at <= 30, "QUOTA_RESPONSE_EXPIRED")
    value = unique_json(raw)
    require(type(value) is dict and set(value) == {"id", "result"} and type(value["id"]) is int and value["id"] == 6, "QUOTA_RESPONSE_NOT_VERIFIED")
    result = value["result"]
    require(type(result) is dict and set(result) <= {"rateLimits", "rateLimitsByLimitId", "rateLimitResetCredits", "ordinaryUsageAllowed", "spendControl", "effectiveMonthlyCreditLimit", "accountId", "rateLimitUpsell"}, "QUOTA_RESPONSE_SCHEMA_UNKNOWN")
    # Real 0.160.0 account/rateLimits/read includes identity and upsell
    # metadata. Do not retain identity, infer consent from it, or use credits.
    modern = "accountId" in result or "rateLimitUpsell" in result
    if modern:
        require(lookup_mechanism(KIND, "LIVE_CODEX_RATE_LIMIT_SCHEMA_REJECTS_ACTUAL_ALLOWANCE") ==
                "VALIDATE_OBSERVED_ACCOUNT_METADATA_AND_EXPLICIT_SPEND_CONTROL",
                "QUOTA_LIVE_SCHEMA_RECOVERY_NOT_REGISTERED")
        require("ordinaryUsageAllowed" in result and type(result.get("accountId")) is str
                and SESSION.fullmatch(result["accountId"]) is not None
                and "rateLimitUpsell" in result and result["rateLimitUpsell"] is None,
                "QUOTA_LIVE_ACCOUNT_METADATA_UNVERIFIED")
    bucket = result.get("rateLimits")
    if "rateLimitsByLimitId" in result:
        buckets = result["rateLimitsByLimitId"]
        require(type(buckets) is dict and type(buckets.get("codex")) is dict, "QUOTA_ORDINARY_BUCKET_MISSING")
        require(bucket is None or bucket == buckets["codex"], "QUOTA_BUCKET_VIEWS_DISAGREE")
        bucket = buckets["codex"]
    require(type(bucket) is dict and bucket.get("limitId") == "codex" and "rateLimitReachedType" in bucket, "QUOTA_ORDINARY_BUCKET_UNVERIFIED")
    percentages, resets = [], []
    for name in ("primary", "secondary"):
        window = bucket.get(name)
        require(type(window) is dict and set(window) == {"usedPercent", "windowDurationMins", "resetsAt"}, "QUOTA_WINDOW_UNVERIFIED")
        used, duration, reset = (window[k] for k in ("usedPercent", "windowDurationMins", "resetsAt"))
        require(type(used) in (int, float) and math.isfinite(used) and 0 <= used <= 100
                and type(duration) is int and duration > 0 and type(reset) is int and reset > now, "QUOTA_WINDOW_INVALID")
        percentages.append(float(used)); resets.append(reset)
    explicit = result.get("ordinaryUsageAllowed", True)
    require(type(explicit) is bool, "QUOTA_ALLOWANCE_FLAG_INVALID")
    # Monthly caps/controls need a separately reviewed schema, never inference.
    if modern or "spendControlReached" in bucket:
        require(type(bucket.get("spendControlReached")) is bool, "QUOTA_SPEND_CONTROL_STATE_UNVERIFIED")
    no_control = (result.get("spendControl") is None
                  and result.get("effectiveMonthlyCreditLimit") is None
                  and bucket.get("spendControlReached", False) is False
                  and bucket.get("individualLimit") is None)
    allowed = explicit and no_control and bucket["rateLimitReachedType"] is None and max(percentages) < 100
    return BudgetReceipt(binding_sha256, approval_sha256, sha(raw), observed_at,
        min(observed_at + 60, *resets), *percentages, allowed, "NONE_OBSERVED" if no_control else "HELD")


class NativeReadOnlyStdio:
    """Headless direct .exe, one-process kill-on-close job, bounded JSONL.

    Used only by a reviewed controller port after exact source/approval checks.
    No account/read, login, model/list, thread, turn, reset or billing RPC exists.
    """
    def exchange(self, executable, cwd, *, timeout=20):
        from . import development_windows_owner_evidence_v1 as native
        from .development_windows_job_v1 import _ExtendedLimit
        require(os.name == "nt" and type(timeout) is int and 1 <= timeout <= 20, "QUOTA_NATIVE_WINDOWS_BOUND")
        kernel, api = native.dll("kernel32"), native.api
        job = api(kernel, "CreateJobObjectW", w.HANDLE, c.c_void_p, w.LPCWSTR)(None, None)
        require(bool(job), "QUOTA_PROBE_JOB_UNAVAILABLE")
        process = None
        try:
            limits = _ExtendedLimit()
            limits.basic.LimitFlags = 0x2000 | 0x8
            limits.basic.ActiveProcessLimit = 1
            require(api(kernel, "SetInformationJobObject", w.BOOL, w.HANDLE, c.c_int, c.c_void_p, w.DWORD)(job, 9, c.byref(limits), c.sizeof(limits)), "QUOTA_PROBE_CONTAINMENT_REQUIRED")
            process = subprocess.Popen([str(executable), "app-server", "--listen", "stdio://"], cwd=cwd,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, shell=False,
                creationflags=0x04 | subprocess.CREATE_NO_WINDOW)
            require(api(kernel, "AssignProcessToJobObject", w.BOOL, w.HANDLE, w.HANDLE)(job, int(process._handle)), "QUOTA_PROBE_CONTAINMENT_REQUIRED")
            require(api(native.dll("ntdll"), "NtResumeProcess", c.c_long, w.HANDLE)(int(process._handle)) == 0, "QUOTA_PROBE_RESUME_FAILED")
            messages, failure = queue.Queue(maxsize=64), threading.Event()
            def stdout_reader():
                try:
                    while True:
                        line = process.stdout.readline(65537)
                        if not line: break
                        if len(line) > 65536: failure.set(); break
                        messages.put_nowait(line)
                except (OSError, ValueError, queue.Full): failure.set()
                finally:
                    try: messages.put_nowait(None)
                    except queue.Full: failure.set()
            def discard_stderr():
                try:
                    count = 0
                    while block := process.stderr.read(4096):
                        count += len(block)
                        if count > 65536: failure.set(); break
                except (OSError, ValueError): failure.set()
            readers = [threading.Thread(target=stdout_reader, daemon=True), threading.Thread(target=discard_stderr, daemon=True)]
            for thread in readers: thread.start()
            deadline = time.monotonic() + timeout
            protocol = ReadOnlyProtocol()
            def send(item):
                process.stdin.write(encode(item).replace(b"\n", b" ") + b"\n")
                process.stdin.flush()
            def response(expected):
                while True:
                    require(time.monotonic() < deadline, "QUOTA_STDIO_TIMEOUT")
                    require(not failure.is_set(), "QUOTA_STDIO_BOUND_OR_FAILURE")
                    try:
                        line = messages.get(timeout=max(0.001, deadline-time.monotonic()))
                    except queue.Empty as exc:
                        raise ContinuityHold("QUOTA_STDIO_TIMEOUT") from exc
                    require(line is not None, "QUOTA_MISSING_RESPONSE")
                    if protocol.accept(line, expected) is not None:
                        return line
            send(INITIALIZE); response(0)
            send(INITIALIZED); send(READ)
            raw = response(6)
            process.stdin.close()
            require(process.wait(timeout=max(0.001, deadline-time.monotonic())) == 0, "QUOTA_PROBE_EXIT_FAILED")
            for thread in readers:
                thread.join(timeout=max(0.001, deadline-time.monotonic()))
                require(not thread.is_alive(), "QUOTA_STDIO_TIMEOUT")
            require(not failure.is_set(), "QUOTA_STDIO_BOUND_OR_FAILURE")
            while not messages.empty():
                trailing = messages.get_nowait()
                if trailing is not None:
                    require(protocol.accept(trailing, 6) is None, "QUOTA_DUPLICATE_RESPONSE")
            return raw
        finally:
            api(kernel, "CloseHandle", w.BOOL, w.HANDLE)(job)
            if process is not None:
                if process.poll() is None: process.kill()
                process.wait(timeout=5)
                for stream in (process.stdin, process.stdout, process.stderr): stream.close()


def read_budget(*, executable, executable_sha256, cwd, folder, binding_sha256,
                approval_sha256, verify_authority, clock=time.time, transport=None):
    """One read-only probe intent. No unknown native authority is inferred."""
    registered()
    executable, cwd, folder = regular(Path(executable)), regular(Path(cwd), directory=True), regular(Path(folder), directory=True)
    require(folder != cwd and folder not in cwd.parents and cwd not in folder.parents, "QUOTA_PROBE_STATE_SOURCE_OVERLAP")
    require(executable.name.casefold() == "codex.exe" and hashed(executable_sha256)
            and sha(executable.read_bytes()) == executable_sha256, "QUOTA_APPROVED_DIRECT_EXECUTABLE_REQUIRED")
    require(hashed(binding_sha256) and hashed(approval_sha256) and verify_authority() is True, "QUOTA_PROBE_REVIEWED_AUTHORITY_REQUIRED")
    now = int(clock())
    intent = dict(binding_sha256=binding_sha256, approval_sha256=approval_sha256,
        executable_sha256=executable_sha256, argv=[str(executable), "app-server", "--listen", "stdio://"],
        cwd=str(cwd), observed_at=now, methods=[INITIALIZE, INITIALIZED, READ], model_requests=0)
    require(not (folder / "probe.intent.json").exists(), "QUOTA_PROBE_ORIGINAL_UNCERTAIN_NO_REPLAY")
    write_once(folder / "probe.intent.json", encode(intent))
    raw = (transport or NativeReadOnlyStdio()).exchange(executable, cwd, timeout=20)
    require(verify_authority() is True and sha(executable.read_bytes()) == executable_sha256, "QUOTA_PROBE_AUTHORITY_OR_SOURCE_DRIFT")
    receipt = budget_receipt(raw, binding_sha256=binding_sha256, approval_sha256=approval_sha256, observed_at=now, now=int(clock()))
    write_once(folder / "budget.receipt.json", encode(asdict(receipt)))
    return receipt


class QuotaResumeRecovery:
    """One SAME unfinished task/session, existing claim, explicit resume authority.

    Fixed reviewed ports verify original native terminal/claim/policies/source,
    authority, current process state and original resume start/terminal. There
    is no claim-create port and no new creative-task admission in this handler.
    """
    def __init__(self, root, ports):
        registered()
        self.root, self.ports = regular(Path(root), directory=True), ports

    def checked(self, original):
        p = self.ports
        require(type(original) is dict and p.verify_original(original) is True, "QUOTA_ORIGINAL_EVIDENCE_UNVERIFIED")
        require(type(original.get("task")) is str and re.fullmatch(r"[a-z][a-z0-9-]{2,79}", original["task"])
                and type(original.get("session")) is str and SESSION.fullmatch(original["session"])
                and re.fullmatch(r"[a-f0-9]{40}", original.get("base", "")), "QUOTA_TASK_SESSION_BASE_INVALID")
        require(all(hashed(original.get(k)) for k in ("source_sha256", "patch_sha256", "terminal_sha256", "approval_sha256", "resume_argv_sha256", "executable_sha256"))
                and type(original.get("policy_hashes")) is dict and original["policy_hashes"]
                and all(type(k) is str and hashed(v) for k,v in original["policy_hashes"].items()), "QUOTA_SOURCE_POLICY_BINDING_INVALID")
        require(original.get("claim_ref") == global_claim_ref(original["task"])
                and original.get("claim_sha") == original["base"] and original.get("owner_pc") == "HP"
                and original.get("terminal_reason") == "CODEX_USAGE_LIMIT"
                and type(original.get("exit_code")) is int and original["exit_code"] == 1
                and original.get("definite_terminal") is True, "QUOTA_DEFINITE_ORIGINAL_QUOTA_TERMINAL_REQUIRED")
        require(p.verify_authority(original) is True, "QUOTA_RESUME_AUTHORITY_MISSING_OR_EXPIRED")
        snapshot = p.reconcile(original)
        require(snapshot.get("binding_sha256") == sha(encode(original))
                and snapshot.get("current_main_sha") == original["base"]
                and snapshot.get("source_head_sha") == original["base"]
                and snapshot.get("source_sha256") == original["source_sha256"]
                and snapshot.get("policy_hashes") == original["policy_hashes"]
                and snapshot.get("claim_ref") == original["claim_ref"]
                and snapshot.get("claim_sha") == original["base"]
                and snapshot.get("session") == original["session"]
                and snapshot.get("terminal_sha256") == original["terminal_sha256"]
                and snapshot.get("uncertain_effect") is False, "QUOTA_RECONCILIATION_DRIFT_OR_UNCERTAINTY")
        require(snapshot.get("worker_state") in ("ABSENT", "TERMINAL"), "QUOTA_ACTIVE_OR_UNKNOWN_WORKER_NO_RESUME")
        cwd = regular(Path(p.worktree(original)), directory=True)
        require(self.root != cwd and self.root not in cwd.parents and cwd not in self.root.parents, "QUOTA_STATE_SOURCE_OVERLAP")
        argv = p.resume_argv(original)
        require(type(argv) is list and len(argv) >= 4 and all(type(a) is str and "\0" not in a for a in argv)
                and argv[1:4] == ["exec", "resume", original["session"]]
                and sha(encode(argv)) == original["resume_argv_sha256"], "QUOTA_EXACT_RESUME_ARGV_REQUIRED")
        exe = regular(Path(argv[0]))
        require(exe.name.casefold() == "codex.exe" and sha(exe.read_bytes()) == original["executable_sha256"], "QUOTA_DIRECT_EXECUTABLE_CHANGED")
        return argv

    def readback(self, original, key, *, reconciled):
        value = self.ports.original_resume(original, key)
        require(type(value) is dict and self.ports.verify_resume(value, original, key) is True, "QUOTA_RESUME_ORIGINAL_START_UNVERIFIED")
        require(value.get("intent_sha256") == key and value.get("session") == original["session"]
                and value.get("task") == original["task"] and value.get("claim_ref") == original["claim_ref"], "QUOTA_RESUME_READBACK_IDENTITY_CHANGED")
        require(value.get("state") in ("ACTIVE", "TERMINAL") and type(value.get("pid")) is int and value["pid"] > 0
                and type(value.get("creation_100ns")) is int and value["creation_100ns"] > 0, "QUOTA_RESUME_START_REQUIRED")
        if value["state"] == "TERMINAL":
            require(type(value.get("exit_code")) is int and hashed(value.get("terminal_sha256")), "QUOTA_RESUME_TERMINAL_REQUIRED")
        return dict(status="RESUME_" + value["state"], reconciled=reconciled,
            intent_sha256=key, original_sha256=sha(encode(value)), model_requests=0 if reconciled or self.ports.mock_effects else 1,
            mock_effects=self.ports.mock_effects, independent_acceptance=False)

    def run(self, original):
        attempted = False
        try:
            cwd = regular(Path(self.ports.worktree(original)), directory=True)
            require(self.root != cwd and self.root not in cwd.parents and cwd not in self.root.parents, "QUOTA_STATE_SOURCE_OVERLAP")
            require(self.ports.verify_state_root(self.root, original) is True, "QUOTA_PRIVATE_STATE_CUSTODY_REQUIRED")
            require(type(original) is dict and type(original.get("task")) is str and type(original.get("session")) is str, "QUOTA_ORIGINAL_REQUIRED")
            name = sha(encode([original["task"], original["session"]]))
            path = self.root / (name + ".resume.intent.json")
            # Reject invalid original operands read-only, before lock creation.
            # An existing intent is reconciled without renewing authority.
            if not path.exists(): self.checked(original)
            with lock(self.root):
                require(type(original) is dict and type(original.get("task")) is str and type(original.get("session")) is str, "QUOTA_ORIGINAL_REQUIRED")
                name = sha(encode([original["task"], original["session"]]))
                path = self.root / (name + ".resume.intent.json")
                attempted = path.exists()
                binding = sha(encode(original))
                if path.exists():
                    intent = read_record(path)
                    require(intent["binding_sha256"] == binding and self.ports.verify_original(original) is True, "QUOTA_ORIGINAL_INTENT_DRIFT")
                    # No entitlement probe, claim, send or expired-authority
                    # renewal on restart. Read the one original effect only.
                    return self.readback(original, sha(encode(intent)), reconciled=True)
                argv = self.checked(original)
                receipt = self.ports.read_budget(original)
                current = self.ports.now()
                require(type(receipt) is BudgetReceipt and self.ports.verify_budget(receipt, original) is True
                        and receipt.binding_sha256 == binding and receipt.approval_sha256 == original["approval_sha256"]
                        and receipt.ordinary_usage_allowed is True and receipt.spend_control == "NONE_OBSERVED"
                        and receipt.schema_version == 1 and hashed(receipt.response_sha256)
                        and type(current) is int and type(receipt.observed_at) is int and type(receipt.expires_at) is int
                        and all(type(v) in (int, float) and math.isfinite(v) and 0 <= v < 100 for v in
                                (receipt.primary_used_percent, receipt.secondary_used_percent))
                        and 0 <= current - receipt.observed_at < 60
                        and current < receipt.expires_at <= receipt.observed_at + 60, "QUOTA_ACTUAL_CURRENT_ORDINARY_ALLOWANCE_REQUIRED")
                require(self.checked(original) == argv, "QUOTA_PRELAUNCH_DRIFT")
                require(self.ports.now() < receipt.expires_at, "QUOTA_BUDGET_EXPIRED_BEFORE_INTENT")
                intent = dict(binding_sha256=binding, budget=asdict(receipt), argv_sha256=sha(encode(argv)), headless=True, same_claim=True, maximum_resumes=1)
                write_once(path, encode(intent))
                attempted = True
                key = sha(encode(intent))
                self.ports.launch_resume(original, argv, key)  # reviewed fixed native port, direct argv + retained process proof
                return self.readback(original, key, reconciled=False)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError, queue.Empty) as exc:
            return dict(status="HELD", reason=str(exc) if isinstance(exc, ContinuityHold) else "QUOTA_RECOVERY_RECONCILIATION_REQUIRED",
                no_replay=True, model_requests=None if attempted else 0, independent_acceptance=False, mock_effects=self.ports.mock_effects)


def recover(recovery, original):
    return recovery.run(original)
