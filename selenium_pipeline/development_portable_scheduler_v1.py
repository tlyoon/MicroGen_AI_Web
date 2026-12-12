"""Fixed-purpose HP Scheduler activation, with explicit composition ports.

No production mutation entrypoint is installed by this independent lane.
Enrollment is identity readback, never operation approval. Ports must retain
native owner/source/ACL locks throughout an operation, not deserialize trust
from a caller's JSON. See the composition runbook before supplying live ports.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import subprocess
import time
import xml.etree.ElementTree as ET

from .development_five_gates_v1 import ContinuityHold, require
from .development_zenbook_native_supervisor_v1 import strict_record
from .recovery_registry import lookup_mechanism
from . import development_hp_owner_layout_v1 as layout

KIND = "portable_scheduler_activation"
SIGNATURE = "HP_PORTABLE_OWNER_READBACK_WITHOUT_SAFE_SCHEDULER_ACTIVATION"
MECHANISM = "EXACT_HP_COM_PLAN_INTENT_READBACK_AND_RETAINED_PROCESS_NO_REPLAY"
TASK_NAME = "MicroGen_HP_Portable_EngineeringSupervisor_v1"
TASK_PATH = "\\" + TASK_NAME
RUNNER = "scripts/Enter-PortableEngineeringSupervisor.py"
BRIDGE = "scripts/Invoke-PortableEngineeringScheduler.ps1"
MODULE = "selenium_pipeline/development_portable_scheduler_v1.py"
OPERATIONS = ("register_disabled", "enable", "start", "stop")
POWERSHELL = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
NS = "{http://schemas.microsoft.com/windows/2004/02/mit/task}"
EPOCH = 116444736000000000
SECOND = 10000000
SHA = re.compile(r"[a-f0-9]{64}\Z")


def record(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":")) + "\n").encode("utf8")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def now():
    return EPOCH + time.time_ns() // 100


def fields(value, names):
    require(type(value) is dict and set(value) == set(names.split()), "HP_SCHEDULER_RECORD_SCHEMA")


def pinned(value, length=64):
    return type(value) is str and re.fullmatch(r"[a-f0-9]{" + str(length) + "}", value) is not None


def action_for(context, nonce):
    require(pinned(nonce), "HP_SCHEDULER_NONCE_REQUIRED")
    owner = context["owner"]
    home = layout.home(owner)
    source = home / "source"
    interpreter = layout.interpreter(owner)
    require(context["source"]["interpreter"] == str(interpreter), "HP_SCHEDULER_DIRECT_OWNER_PYTHON_REQUIRED")
    execute = interpreter.with_name("pythonw.exe") if "windowless_sha256" in context["source"] else interpreter
    return {"execute": str(execute),
            "arguments": '-I -B -S "' + str(home / "owner-guard/Enter-PortableEngineeringSupervisor.py") + '" --ticket ' + nonce,
            "working_directory": str(source)}


def check_context(context, current):
    fields(context, "owner source enrollment_sha256 verified_100ns expires_100ns")
    owner, source = context["owner"], context["source"]
    fields(owner, "machine profile boot sid session_id authentication_id")
    # This lane is authorized only for HP. The port must observe this natively;
    # this comparison does not make the machine string an identity authority.
    require(owner["machine"].upper() == "HP" and re.fullmatch(r"S-1-5-21-(?:[0-9]+-){3}[0-9]+", owner["sid"])
            and type(owner["session_id"]) is int and owner["session_id"] > 0
            and re.fullmatch(r"[a-f0-9]{16}", owner["authentication_id"])
            and owner["authentication_id"] != "0" * 16
            and type(owner["boot"]) is dict and owner["boot"], "HP_SCHEDULER_NATIVE_OWNER_REQUIRED")
    profile = PureWindowsPath(owner["profile"])
    require(profile.drive.upper() == "C:" and profile.is_absolute() and ".." not in profile.parts
            and not any(x in str(profile) for x in ('"', '\r', '\n', '%', '$')), "HP_SCHEDULER_LOCAL_PROFILE_REQUIRED")
    fields(source, "main tree manifest_sha256 release_sha256 guard_sha256 interpreter interpreter_sha256 files" +
           (" windowless_sha256" if "windowless_sha256" in source else ""))
    require("windowless_sha256" not in source or pinned(source["windowless_sha256"]), "HP_SCHEDULER_WINDOWLESS_PIN_REQUIRED")
    require(all(pinned(source[x], 40) for x in ("main", "tree"))
            and all(pinned(source[x]) for x in ("manifest_sha256", "release_sha256", "guard_sha256", "interpreter_sha256"))
            and type(source["files"]) is dict and all(pinned(x) for x in source["files"].values())
            and {RUNNER, BRIDGE, MODULE} <= set(source["files"])
            and pinned(context["enrollment_sha256"]), "HP_SCHEDULER_EXACT_PROTECTED_SOURCE_REQUIRED")
    require(type(current) is int and type(context["verified_100ns"]) is int and type(context["expires_100ns"]) is int
            and EPOCH < context["verified_100ns"] <= current < context["expires_100ns"]
            and current - context["verified_100ns"] <= 30 * SECOND
            and context["expires_100ns"] - current <= 7200 * SECOND, "HP_SCHEDULER_STALE_ENROLLMENT_READBACK")


def compile_xml(sid, action):
    """One fixed limited interactive, disabled, trigger-free, bounded action."""
    require(type(sid) is str and re.fullmatch(r"S-1-5-21-(?:[0-9]+-){3}[0-9]+", sid), "HP_SCHEDULER_PRINCIPAL_REQUIRED")
    fields(action, "execute arguments working_directory")
    ET.register_namespace("", NS[1:-1])
    root = ET.Element(NS + "Task", version="1.2")
    def add(parent, name, text=None, **attrs):
        node = ET.SubElement(parent, NS + name, attrs)
        node.text = text
        return node
    add(add(root, "RegistrationInfo"), "URI", TASK_PATH)
    add(root, "Triggers")
    principal = add(add(root, "Principals"), "Principal", id="Owner")
    for name, text in (("UserId", sid), ("LogonType", "InteractiveToken"), ("RunLevel", "LeastPrivilege")):
        add(principal, name, text)
    settings = add(root, "Settings")
    for name, text in (("MultipleInstancesPolicy", "IgnoreNew"), ("DisallowStartIfOnBatteries", "false"),
                       ("StopIfGoingOnBatteries", "false"), ("AllowHardTerminate", "true"),
                       ("StartWhenAvailable", "false"), ("RunOnlyIfNetworkAvailable", "false"),
                       ("AllowStartOnDemand", "true"), ("Enabled", "false"), ("Hidden", "false"),
                       ("RunOnlyIfIdle", "false"), ("WakeToRun", "false"), ("ExecutionTimeLimit", "PT120S"),
                       ("Priority", "7")):
        add(settings, name, text)
    idle = add(settings, "IdleSettings")
    for name, text in (("Duration", "PT10M"), ("WaitTimeout", "PT1H"), ("StopOnIdleEnd", "true"), ("RestartOnIdle", "false")):
        add(idle, name, text)
    execute = add(add(root, "Actions", Context="Owner"), "Exec")
    for name, value in (("Command", action["execute"]), ("Arguments", action["arguments"]), ("WorkingDirectory", action["working_directory"])):
        add(execute, name, value)
    return ET.tostring(root, encoding="unicode")


def xml_shape(xml, *, ignore_enabled=False):
    require(type(xml) is str and 0 < len(xml) < 64000 and "<!" not in xml, "HP_SCHEDULER_XML_INVALID")
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise ContinuityHold("HP_SCHEDULER_XML_INVALID") from exc
    require(root.tag == NS + "Task" and root.attrib == {"version": "1.2"}, "HP_SCHEDULER_XML_ROOT_DRIFT")
    def shape(node, parent=None):
        children = list(node)
        require(len({child.tag for child in children}) == len(children), "HP_SCHEDULER_XML_DUPLICATE")
        text = node.text or ""
        if children:
            require(not text.strip(), "HP_SCHEDULER_XML_MIXED_CONTENT")
            text = ""
        require(not (node.tail or "").strip(), "HP_SCHEDULER_XML_MIXED_CONTENT")
        require(node.tag.startswith(NS), "HP_SCHEDULER_XML_NAMESPACE")
        if ignore_enabled and node.tag == NS + "Enabled" and parent == NS + "Settings":
            require(text in ("true", "false"), "HP_SCHEDULER_XML_ENABLED_INVALID")
            text = "<enabled>"
        # COM serializes equivalent duration forms on some Windows builds.
        if node.tag == NS + "ExecutionTimeLimit" and text in ("PT2M", "PT2M0S"):
            text = "PT120S"
        return (node.tag, tuple(sorted(node.attrib.items())), text, tuple(sorted(shape(child, node.tag) for child in children)))
    return shape(root)


def compile_recurring_xml(sid, action, created):
    """Disabled create-only plan; its first automatic tick follows review expiry.

    PT15M is a native TimeTrigger repetition, not an in-process sleep or logon
    trigger. The windowless bootstrap and all descendants suppress consoles.
    """
    from datetime import datetime, timezone
    root = ET.fromstring(compile_xml(sid, action))
    trigger = ET.SubElement(root.find(NS + "Triggers"), NS + "TimeTrigger")
    repetition = ET.SubElement(trigger, NS + "Repetition")
    ET.SubElement(repetition, NS + "Interval").text = "PT15M"
    ET.SubElement(repetition, NS + "StopAtDurationEnd").text = "false"
    stamp = datetime.fromtimestamp((created - EPOCH) / SECOND + 900, timezone.utc)
    ET.SubElement(trigger, NS + "StartBoundary").text = stamp.strftime("%Y-%m-%dT%H:%M:%SZ")
    ET.SubElement(trigger, NS + "Enabled").text = "true"
    root.find(NS + "Settings/" + NS + "Hidden").text = "true"
    root.find(NS + "Settings/" + NS + "ExecutionTimeLimit").text = "PT14M"
    return ET.tostring(root, encoding="unicode")


def inventory(value):
    require(type(value) is dict and value.get("path") == TASK_PATH and type(value.get("absent")) is bool,
            "HP_SCHEDULER_INVENTORY_UNAVAILABLE")
    if value["absent"]:
        fields(value, "path absent folder_sddl")
    else:
        fields(value, "path absent folder_sddl xml sddl enabled state instances last_result")
        require(type(value["enabled"]) is bool and type(value["state"]) is int and value["state"] in (1, 3, 4)
                and type(value["instances"]) is list and len(value["instances"]) <= 1
                and type(value["last_result"]) is int, "HP_SCHEDULER_TASK_STATE_AMBIGUOUS")
        for instance in value["instances"]:
            fields(instance, "id engine action")
            require(type(instance["engine"]) is int and instance["engine"] > 0
                    and re.fullmatch(r"\{?[0-9a-fA-F-]{36}\}?", instance["id"])
                    and type(instance["action"]) is str, "HP_SCHEDULER_INSTANCE_AMBIGUOUS")
        require(type(value["sddl"]) is str and value["sddl"], "HP_SCHEDULER_TASK_ACL_UNAVAILABLE")
    require(type(value["folder_sddl"]) is str and value["folder_sddl"], "HP_SCHEDULER_FOLDER_ACL_UNAVAILABLE")
    return value


def validate_scheduler_acl(owner_sid, aces, expected_sid, *, folder=False):
    """Reject ambiguous ACEs and any untrusted mutation/run permissions."""
    trusted = {expected_sid, "S-1-5-18", "S-1-5-32-544"}
    require(owner_sid in (trusted if folder else {expected_sid}), "HP_SCHEDULER_ACL_OWNER_MISMATCH")
    require(type(aces) is list and aces, "HP_SCHEDULER_NULL_OR_EMPTY_DACL")
    # Only ordinary file/task read permissions are accepted for other SIDs.
    # Generic execute/run, write, all, delete, ownership, DACL, child-create and
    # delete-child permissions can change or activate this engineering task.
    read_only = 0x00120089 | 0x80000000
    for ace in aces:
        fields(ace, "type flags mask sid")
        require(type(ace["type"]) is int and ace["type"] in (0, 1)
                and type(ace["flags"]) is int and 0 <= ace["flags"] <= 31
                and type(ace["mask"]) is int and 0 <= ace["mask"] < 2**32
                and type(ace["sid"]) is str, "HP_SCHEDULER_ACL_SEMANTICS_UNSUPPORTED")
        require(not (ace["type"] == 0 and ace["sid"] not in trusted and ace["mask"] & ~read_only),
                "HP_SCHEDULER_ACL_SHARED_MUTATION_OR_RUN")


def check_scheduler_sddl(sddl, expected_sid, *, folder=False):
    """Native read-only SDDL decode. No Get/Set privilege or ACL mutation."""
    import ctypes as c
    from ctypes import wintypes as w
    from .development_zenbook_windows_observer_v1 import _api
    require(os.name == "nt" and type(sddl) is str and 0 < len(sddl) <= 64000,
            "HP_SCHEDULER_ACL_UNAVAILABLE")
    a, k = c.WinDLL("advapi32", use_last_error=True), c.WinDLL("kernel32", use_last_error=True)
    sd, owner, dacl = c.c_void_p(), c.c_void_p(), c.c_void_p()
    present, defaulted = w.BOOL(), w.BOOL()
    require(_api(a, "ConvertStringSecurityDescriptorToSecurityDescriptorW", w.BOOL, w.LPCWSTR, w.DWORD,
                 c.POINTER(c.c_void_p), c.c_void_p)(sddl, 1, c.byref(sd), None), "HP_SCHEDULER_ACL_DECODE_FAILED")
    def sid_string(pointer):
        text = w.LPWSTR()
        require(_api(a, "ConvertSidToStringSidW", w.BOOL, c.c_void_p, c.POINTER(w.LPWSTR))(
            pointer, c.byref(text)), "HP_SCHEDULER_ACL_SID_UNAVAILABLE")
        try:
            return text.value
        finally:
            _api(k, "LocalFree", c.c_void_p, c.c_void_p)(c.cast(text, c.c_void_p))
    try:
        require(_api(a, "GetSecurityDescriptorOwner", w.BOOL, c.c_void_p, c.POINTER(c.c_void_p), c.POINTER(w.BOOL))(
            sd, c.byref(owner), c.byref(defaulted)) and owner, "HP_SCHEDULER_ACL_OWNER_UNAVAILABLE")
        owner_sid = sid_string(owner)
        require(_api(a, "GetSecurityDescriptorDacl", w.BOOL, c.c_void_p, c.POINTER(w.BOOL), c.POINTER(c.c_void_p), c.POINTER(w.BOOL))(
            sd, c.byref(present), c.byref(dacl), c.byref(defaulted)) and present.value and dacl,
            "HP_SCHEDULER_NULL_OR_EMPTY_DACL")
        import struct
        header = c.string_at(dacl, 8)
        size, count = struct.unpack_from("<HH", header, 2)
        require(8 <= size <= 65535 and 0 < count <= 4096, "HP_SCHEDULER_ACL_SIZE_INVALID")
        aces = []
        for index in range(count):
            pointer = c.c_void_p()
            require(_api(a, "GetAce", w.BOOL, c.c_void_p, w.DWORD, c.POINTER(c.c_void_p))(
                dacl, index, c.byref(pointer)), "HP_SCHEDULER_ACL_ACE_UNAVAILABLE")
            kind, flags, length, mask = struct.unpack("<BBHI", c.string_at(pointer, 8))
            require(kind in (0, 1) and 16 <= length <= size, "HP_SCHEDULER_ACL_SEMANTICS_UNSUPPORTED")
            aces.append({"type": kind, "flags": flags, "mask": mask, "sid": sid_string(pointer.value + 8)})
        validate_scheduler_acl(owner_sid, aces, expected_sid, folder=folder)
        return {"owner": owner_sid, "aces": aces, "sddl_sha256": digest(sddl.encode("utf8"))}
    finally:
        _api(k, "LocalFree", c.c_void_p, c.c_void_p)(sd)


def make_plan(context, original, disabled_xml, *, created, deadline, nonce):
    check_context(context, created)
    original = inventory(original)
    require(original["absent"], "HP_SCHEDULER_CREATE_ONLY_REQUIRES_ABSENCE")
    require(type(deadline) is int and created < deadline <= min(context["expires_100ns"], created + 600 * SECOND),
            "HP_SCHEDULER_BOUNDED_DEADLINE_REQUIRED")
    action = action_for(context, nonce)
    compiler = (compile_recurring_xml(context["owner"]["sid"], action, created)
                if "windowless_sha256" in context["source"] else compile_xml(context["owner"]["sid"], action))
    require(xml_shape(disabled_xml) == xml_shape(compiler), "HP_SCHEDULER_PREVIEW_POLICY_DRIFT")
    return copy.deepcopy({"schema": 1, "task_name": TASK_NAME, "task_path": TASK_PATH,
        "owner": context["owner"], "source": context["source"], "enrollment_sha256": context["enrollment_sha256"],
        "created_100ns": created, "deadline_100ns": deadline, "nonce": nonce, "action": action,
        "original_inventory": original, "disabled_xml": disabled_xml,
        "disabled_xml_sha256": digest(disabled_xml.encode("utf8"))})


def check_plan(plan, context, current):
    check_context(context, current)
    fields(plan, "schema task_name task_path owner source enrollment_sha256 created_100ns deadline_100ns nonce action original_inventory disabled_xml disabled_xml_sha256")
    expected = make_plan({**context, "verified_100ns": plan["created_100ns"]}, plan["original_inventory"], plan["disabled_xml"],
                         created=plan["created_100ns"], deadline=plan["deadline_100ns"], nonce=plan["nonce"])
    require(plan == expected and plan["owner"] == context["owner"] and plan["source"] == context["source"]
            and plan["enrollment_sha256"] == context["enrollment_sha256"]
            and plan["created_100ns"] <= current < plan["deadline_100ns"], "HP_SCHEDULER_PLAN_STALE_OR_DRIFTED")


class Journal:
    """Existing independently ACL-locked directory; write-once crash residues."""
    def __init__(self, directory):
        self.root = Path(directory)
        require(self.root.is_dir() and not self.root.is_symlink(), "HP_SCHEDULER_JOURNAL_UNAVAILABLE")

    def path(self, name):
        require(re.fullmatch(r"(?:plan|register_disabled|enable|start|stop)(?:\.(?:intent|approved|error|verified))?", name),
                "HP_SCHEDULER_JOURNAL_NAME_INVALID")
        return self.root / (name + ".json")

    def read(self, name):
        path = self.path(name)
        if not path.exists() and not path.is_symlink():
            return None
        require(path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1, "HP_SCHEDULER_JOURNAL_REDIRECTED")
        raw = path.read_bytes()
        value = strict_record(raw)
        require(record(value) == raw, "HP_SCHEDULER_JOURNAL_PARTIAL_OR_CHANGED")
        return value

    def write(self, name, value):
        raw, path = record(value), self.path(name)
        with path.open("xb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        require(self.read(name) == value, "HP_SCHEDULER_JOURNAL_WRITE_UNCERTAIN")
        return value


class Activation:
    """Verified ports: held locks + live readback, ACL check, native console,
    source-bound witness. JSON receipts alone must never implement these ports.
    Tests supply provider-free ports. Live composition is deliberately absent.
    """
    def __init__(self, plan, scheduler, journal, ports, clock=now):
        require(lookup_mechanism(KIND, SIGNATURE) == MECHANISM, "HP_SCHEDULER_RECOVERY_NOT_REGISTERED")
        self.plan, self.scheduler, self.journal, self.ports, self.clock = copy.deepcopy(plan), scheduler, journal, ports, clock
        self.sha = digest(record(plan))
        require(journal.read("plan") == plan, "HP_SCHEDULER_ORIGINAL_PLAN_REQUIRED")

    def checked_inventory(self):
        snap = inventory(self.scheduler.inventory())
        require(snap["folder_sddl"] == self.plan["original_inventory"]["folder_sddl"], "HP_SCHEDULER_FOLDER_ACL_DRIFT")
        self.ports.check_acl(snap, self.plan["owner"])
        if not snap["absent"]:
            require(xml_shape(snap["xml"], ignore_enabled=True) == xml_shape(self.plan["disabled_xml"], ignore_enabled=True),
                    "HP_SCHEDULER_FULL_XML_DRIFT")
            root = ET.fromstring(snap["xml"])
            require(root.find(NS + "Settings/" + NS + "Enabled").text == str(snap["enabled"]).lower()
                    and (snap["state"] != 1 or not snap["enabled"]), "HP_SCHEDULER_ENABLED_READBACK_DRIFT")
            original = self.journal.read("register_disabled.verified")
            if original is not None:
                original = self.verified("register_disabled")
                require(original["snapshot"]["sddl"] == snap["sddl"], "HP_SCHEDULER_TASK_ACL_DRIFT")
        return snap

    def verified(self, operation):
        row = self.journal.read(operation + ".verified")
        require(row is not None, "HP_SCHEDULER_PRECEDING_EFFECT_UNVERIFIED")
        fields(row, "plan_sha256 operation intent_sha256 snapshot process observed_100ns")
        intent, approved = self.journal.read(operation + ".intent"), self.journal.read(operation + ".approved")
        require(intent is not None and row["plan_sha256"] == self.sha and row["operation"] == operation
                and row["intent_sha256"] == digest(record(intent))
                and approved == {"operation": operation, "plan_sha256": self.sha, "intent_sha256": row["intent_sha256"]}
                and intent["operation"] == operation and intent["plan_sha256"] == self.sha,
                "HP_SCHEDULER_ORIGINAL_VERIFICATION_CHANGED")
        inventory(row["snapshot"])
        return row

    def reconcile(self, operation):
        """Query and independently witness the ORIGINAL effect; never replay it."""
        require(operation in OPERATIONS, "HP_SCHEDULER_OPERATION_INVALID")
        with self.ports.locked_context() as context:
            check_plan(self.plan, context, self.clock())
            intent = self.journal.read(operation + ".intent")
            approved = self.journal.read(operation + ".approved")
            require(intent is not None and approved is not None and intent["plan_sha256"] == self.sha
                    and approved == {"intent_sha256": digest(record(intent)), "operation": operation, "plan_sha256": self.sha},
                    "HP_SCHEDULER_ORIGINAL_APPROVAL_REQUIRED_NO_REPLAY")
            snap = self.checked_inventory()
            prior = self.journal.read(operation + ".verified")
            if prior is not None:
                return self.verified(operation)
            require(not snap["absent"], "HP_SCHEDULER_ORIGINAL_EFFECT_UNOBSERVED_NO_REPLAY")
            evidence = None
            if operation == "register_disabled":
                require(intent["before"]["absent"] and not snap["enabled"] and snap["state"] == 1
                        and not snap["instances"], "HP_SCHEDULER_DISABLED_REGISTRATION_UNPROVEN")
            elif operation == "enable":
                self.verified("register_disabled")
                require(not intent["before"]["enabled"] and snap["enabled"] and snap["state"] == 3
                        and not snap["instances"], "HP_SCHEDULER_ENABLE_UNPROVEN")
            elif operation == "start":
                self.verified("enable")
                require(snap["enabled"] and snap["state"] == 4 and len(snap["instances"]) == 1,
                        "HP_SCHEDULER_START_UNOBSERVED_NO_PID_INFERENCE")
                evidence = self.ports.witness_start(self.plan, intent, snap)
                check_start(evidence, self.plan, intent, snap)
            else:
                start = self.verified("start")["process"]
                evidence = self.ports.witness_terminal(start)
                check_terminal(evidence, start)
                require(snap["enabled"] and snap["state"] == 3 and not snap["instances"], "HP_SCHEDULER_STOP_UNPROVEN")
            return self.journal.write(operation + ".verified", {"plan_sha256": self.sha, "operation": operation,
                "intent_sha256": digest(record(intent)), "snapshot": snap, "process": evidence, "observed_100ns": self.clock()})

    def execute(self, operation):
        require(operation in OPERATIONS, "HP_SCHEDULER_OPERATION_INVALID")
        with self.ports.locked_context() as context:
            check_plan(self.plan, context, self.clock())
            for name in OPERATIONS:
                require(self.journal.read(name + ".intent") is None or self.journal.read(name + ".verified") is not None,
                        "HP_SCHEDULER_UNCERTAIN_INTENT_RECONCILE_NO_REPLAY")
                if self.journal.read(name + ".verified") is not None:
                    self.verified(name)
            require(self.journal.read(operation + ".intent") is None, "HP_SCHEDULER_OPERATION_ALREADY_ATTEMPTED_NO_REPLAY")
            before = self.checked_inventory()
            if operation == "register_disabled":
                require(before == self.plan["original_inventory"] and before["absent"], "HP_SCHEDULER_CREATE_ONLY_INVENTORY_DRIFT")
            elif operation == "enable":
                self.verified("register_disabled")
                require(not before["absent"] and not before["enabled"] and before["state"] == 1 and not before["instances"],
                        "HP_SCHEDULER_ENABLE_REQUIRES_DISABLED")
            elif operation == "start":
                self.verified("enable")
                require(not before["absent"] and before["enabled"] and before["state"] == 3 and not before["instances"],
                        "HP_SCHEDULER_START_REQUIRES_READY")
            else:
                start = self.verified("start")["process"]
                require(before["state"] == 4 and before["instances"] == [start["instance"]], "HP_SCHEDULER_STOP_INSTANCE_CHANGED")
                self.ports.require_retained(start)
            intent = {"operation": operation, "plan_sha256": self.sha, "before": before, "created_100ns": self.clock()}
            self.journal.write(operation + ".intent", intent)
            # No approval JSON, CLI flag, pipe or enrollment scope authorizes this.
            self.ports.console(operation, self.sha)
            with self.ports.locked_context() as fresh:
                check_plan(self.plan, fresh, self.clock())
                require(self.checked_inventory() == before, "HP_SCHEDULER_CHANGED_DURING_APPROVAL")
                if operation == "stop":
                    self.ports.require_retained(start)
                self.journal.write(operation + ".approved", {"operation": operation, "plan_sha256": self.sha,
                                                           "intent_sha256": digest(record(intent))})
                try:
                    self.scheduler.effect(operation, self.plan, before)
                except (OSError, ValueError, subprocess.SubprocessError) as exc:
                    self.journal.write(operation + ".error", {"status": "UNCERTAIN_NO_REPLAY", "error": type(exc).__name__,
                                                             "reason": str(exc), "plan_sha256": self.sha})
                    raise ContinuityHold("HP_SCHEDULER_UNCERTAIN_EFFECT_RECONCILE_NO_REPLAY") from exc
        return self.reconcile(operation)


def check_start(value, plan, intent, snap):
    fields(value, "instance native loaded")
    native, loaded, owner = value["native"], value["loaded"], plan["owner"]
    require(value["instance"] == snap["instances"][0] and type(native) is dict
            and set(native) == {"pid", "creation_100ns", "image", "owner", "boot", "engine_link"}
            and type(native["pid"]) is int and native["pid"] > 0
            and type(native["creation_100ns"]) is int
            and intent["created_100ns"] <= native["creation_100ns"] < plan["deadline_100ns"]
            and native["image"] == plan["action"]["execute"] and native["owner"] == owner
            and native["boot"] == owner["boot"] and native["engine_link"] == value["instance"]["engine"],
            "HP_SCHEDULER_NATIVE_START_MISMATCH")
    require(loaded == {"plan_sha256": digest(record(plan)), "nonce": plan["nonce"], "source": plan["source"],
                       "action": plan["action"], "pid": native["pid"], "creation_100ns": native["creation_100ns"]},
            "HP_SCHEDULER_LOADED_SOURCE_OR_ACTION_UNPROVEN")


def check_terminal(value, start):
    fields(value, "status start terminal")
    terminal = value["terminal"]
    require(value["status"] == "RETAINED_HANDLE_EXITED" and value["start"] == start
            and type(terminal) is dict and set(terminal) == {"pid", "creation_100ns", "exit_100ns", "exit_code"}
            and terminal["pid"] == start["native"]["pid"]
            and terminal["creation_100ns"] == start["native"]["creation_100ns"]
            and type(terminal["exit_100ns"]) is int and terminal["exit_100ns"] >= terminal["creation_100ns"] > EPOCH
            and type(terminal["exit_code"]) is int, "HP_SCHEDULER_RETAINED_TERMINAL_UNPROVEN")


def native_parent_pid(pid):
    """Query-only Toolhelp snapshot, used only while the action handle is live."""
    import ctypes as c
    from ctypes import wintypes as w
    from .development_zenbook_windows_observer_v1 import _api
    require(os.name == "nt" and type(pid) is int and pid > 0, "HP_SCHEDULER_NATIVE_PARENT_REQUIRED")
    class Entry(c.Structure):
        _fields_ = [("size", w.DWORD), ("usage", w.DWORD), ("pid", w.DWORD), ("heap", c.c_size_t),
                    ("module", w.DWORD), ("threads", w.DWORD), ("parent", w.DWORD),
                    ("priority", w.LONG), ("flags", w.DWORD), ("image", w.WCHAR * 260)]
    k = c.WinDLL("kernel32", use_last_error=True)
    handle = _api(k, "CreateToolhelp32Snapshot", w.HANDLE, w.DWORD, w.DWORD)(2, 0)
    require(handle not in (None, c.c_void_p(-1).value), "HP_SCHEDULER_PARENT_SNAPSHOT_UNAVAILABLE")
    try:
        entry = Entry()
        entry.size = c.sizeof(entry)
        ok = _api(k, "Process32FirstW", w.BOOL, w.HANDLE, c.POINTER(Entry))(handle, c.byref(entry))
        count = 0
        while ok:
            count += 1
            require(count <= 100000, "HP_SCHEDULER_PARENT_SNAPSHOT_UNBOUNDED")
            if entry.pid == pid:
                return int(entry.parent)
            ok = _api(k, "Process32NextW", w.BOOL, w.HANDLE, c.POINTER(Entry))(handle, c.byref(entry))
        raise ContinuityHold("HP_SCHEDULER_PARENT_NOT_OBSERVED")
    finally:
        _api(k, "CloseHandle", w.BOOL, w.HANDLE)(handle)


class RetainedWitness:
    """Actual kernel-handle adapter to the PR773 native interface.

    Dependency is imported lazily, never copied from its unmerged candidate.
    A live installed composition supplies ACL-locked loaded receipt reads.
    Handles stay in this observer process until terminal evidence is retained.
    Crash recovery with a reopened PID is intentionally unsupported.
    """
    def __init__(self, loaded_reader, native=None, parent_reader=native_parent_pid):
        if native is None:
            try:
                from . import development_windows_owner_evidence_v1 as native
            except ImportError as exc:
                raise ContinuityHold("HP_SCHEDULER_PR773_NATIVE_DEPENDENCY_UNMERGED") from exc
        from contextlib import ExitStack
        self.native, self.loaded_reader, self.parent_reader = native, loaded_reader, parent_reader
        self.stack, self.retained = ExitStack(), None

    def witness_start(self, plan, intent, snap):
        require(self.retained is None and len(snap["instances"]) == 1, "HP_SCHEDULER_ORIGINAL_HANDLE_OR_INSTANCE_AMBIGUOUS")
        loaded = self.loaded_reader(plan)
        require(type(loaded) is dict and type(loaded.get("pid")) is int, "HP_SCHEDULER_LOADED_RECEIPT_REQUIRED")
        process = self.stack.enter_context(self.native.kernel.open_process(loaded["pid"]))
        start = self.native.bind_start(process, plan["owner"], plan["owner"]["boot"])
        instance = snap["instances"][0]
        require(instance["action"] == plan["action"]["execute"]
                and (start["pid"] == instance["engine"] or self.parent_reader(start["pid"]) == instance["engine"]),
                "HP_SCHEDULER_NATIVE_ENGINE_LINK_UNPROVEN")
        value = {"instance": instance, "loaded": loaded, "native": {"pid": start["pid"], "creation_100ns": start["creation_100ns"],
            "image": start["image"], "owner": plan["owner"], "boot": start["boot"], "engine_link": instance["engine"]}}
        check_start(value, plan, intent, snap)
        self.retained = (process, copy.deepcopy(start), copy.deepcopy(value), process.handle)
        self.require_retained(value)
        return value

    def require_retained(self, value):
        require(self.retained is not None, "HP_SCHEDULER_ORIGINAL_RETAINED_HANDLE_LOST")
        process, start, original, handle = self.retained
        require(original == value and process.handle == handle, "HP_SCHEDULER_ORIGINAL_RETAINED_HANDLE_CHANGED")
        require(self.native.bind_terminal(process, start)["status"] == "RUNNING_HANDLE_OBSERVED",
                "HP_SCHEDULER_ORIGINAL_PROCESS_NOT_RUNNING")

    def witness_terminal(self, value):
        require(self.retained is not None, "HP_SCHEDULER_ORIGINAL_RETAINED_HANDLE_LOST")
        process, start, original, handle = self.retained
        require(original == value and process.handle == handle, "HP_SCHEDULER_ORIGINAL_RETAINED_HANDLE_CHANGED")
        terminal = self.native.bind_terminal(process, start)
        require(terminal["status"] == "EXITED_HANDLE_OBSERVED", "HP_SCHEDULER_ORIGINAL_TERMINAL_UNOBSERVED")
        result = {"status": "RETAINED_HANDLE_EXITED", "start": original, "terminal": terminal["terminal"]}
        check_terminal(result, original)
        return result

    def close(self):
        self.stack.close()
        self.retained = None


class ComScheduler:
    """Native COM bridge. Default construction is inventory/preview only.

    A live factory is intentionally not provided before PR773 composition.
    Supplying a live effect capability requires separately reviewed integration.
    """
    def __init__(self, source, effect_guard=None, audit=None):
        raw = (Path(source) / BRIDGE).read_bytes()
        script = raw.decode("utf8")
        self.bridge_sha256 = digest(raw)
        self.command = [POWERSHELL, "-NoLogo", "-NoProfile", "-NonInteractive", "-EncodedCommand",
                        base64.b64encode(script.encode("utf-16-le")).decode("ascii")]
        self.original_command = tuple(self.command)
        self.effect_guard = effect_guard
        self.audit = audit
        self._inside_effect = False

    def call(self, operation, **kwargs):
        require(operation in ("inventory", "preview"), "HP_SCHEDULER_COMPOSITION_REQUIRED_NO_LIVE_EFFECTS")
        return self._call(operation, **kwargs)

    def _call(self, operation, **kwargs):
        require(operation in ("inventory", "preview") or (operation in OPERATIONS and self._inside_effect),
                "HP_SCHEDULER_COMPOSITION_REQUIRED_NO_LIVE_EFFECTS")
        try:
            result = subprocess.run(self.command, input=record({"operation": operation, **kwargs}), capture_output=True,
                                    timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
        except (OSError, subprocess.SubprocessError) as exc:
            if self.audit is not None:
                self.audit({"operation": operation, "request": record({"operation": operation, **kwargs}),
                    "exit_code": None, "stdout": getattr(exc, "stdout", None) or b"",
                    "stderr": getattr(exc, "stderr", None) or b"", "error": type(exc).__name__})
            raise ContinuityHold("HP_SCHEDULER_BRIDGE_OUTCOME_UNCERTAIN") from exc
        if self.audit is not None:
            # The installed port must preserve these raw bytes immutably before
            # parsing. Failure to persist after an effect remains an uncertainty.
            self.audit({"operation": operation, "request": record({"operation": operation, **kwargs}),
                        "exit_code": result.returncode, "stdout": result.stdout, "stderr": result.stderr})
        require(result.returncode == 0 and not result.stderr, "HP_SCHEDULER_BRIDGE_EXIT_OR_STDERR_UNCERTAIN")
        return strict_record(result.stdout)

    def inventory(self):
        return inventory(self.call("inventory"))

    def preview(self, xml):
        value = self.call("preview", xml=xml)
        fields(value, "xml")
        require(xml_shape(value["xml"]) == xml_shape(xml), "HP_SCHEDULER_NATIVE_PREVIEW_DRIFT")
        return value["xml"]

    def effect(self, operation, plan, before):
        require(operation in OPERATIONS and self.effect_guard is not None and self.audit is not None,
                "HP_SCHEDULER_PR773_COMPOSITION_AND_EXACT_OWNER_APPROVAL_REQUIRED")
        # Supplied ONLY by the future installed composition. It must hold the
        # native locks and verify this operation's original approval journal.
        with self.effect_guard(plan, operation, before):
            require(plan["source"]["files"][BRIDGE] == self.bridge_sha256
                    and tuple(self.command) == self.original_command, "HP_SCHEDULER_LOADED_BRIDGE_SOURCE_DRIFT")
            require(not self._inside_effect, "HP_SCHEDULER_EFFECT_REENTRY_FORBIDDEN")
            self._inside_effect = True
            try:
                value = self._call(operation, plan=plan, before=before)
            finally:
                self._inside_effect = False
            require(value == {"response": "returned"}, "HP_SCHEDULER_EFFECT_ACK_UNCERTAIN")


def console_approval(operation, plan_sha):
    """Exact genuine local Windows console; no stdin JSON or approval flag."""
    import ctypes as c
    from ctypes import wintypes as w
    require(operation in OPERATIONS and pinned(plan_sha) and os.name == "nt", "HP_SCHEDULER_NATIVE_CONSOLE_REQUIRED")
    k = c.WinDLL("kernel32", use_last_error=True)
    def api(name, result, *args):
        function = getattr(k, name)
        function.restype, function.argtypes = result, args
        return function
    get = api("GetStdHandle", w.HANDLE, w.DWORD)
    input_, output, mode = get(-10), get(-11), w.DWORD()
    for handle in (input_, output):
        require(api("GetConsoleMode", w.BOOL, w.HANDLE, c.POINTER(w.DWORD))(handle, c.byref(mode)),
                "HP_SCHEDULER_NATIVE_CONSOLE_REQUIRED")
    expected = "APPROVE HP SCHEDULER " + operation + " " + plan_sha
    text = "Review the exact plan and original inventory.\r\n" + expected + "\r\n> "
    count = w.DWORD()
    require(api("WriteConsoleW", w.BOOL, w.HANDLE, w.LPCWSTR, w.DWORD, c.POINTER(w.DWORD), c.c_void_p)(
        output, text, len(text), c.byref(count), None), "HP_SCHEDULER_CONSOLE_WRITE_FAILED")
    buffer = c.create_unicode_buffer(256)
    require(api("ReadConsoleW", w.BOOL, w.HANDLE, w.LPWSTR, w.DWORD, c.POINTER(w.DWORD), c.c_void_p)(
        input_, buffer, 255, c.byref(count), None) and buffer.value.rstrip("\r\n") == expected,
        "HP_SCHEDULER_EXACT_OPERATION_APPROVAL_REQUIRED")


def scheduled_readback(plan, journal, ports, *, clock=now):
    """Called by the future independently installed guard, before any work.

    The port publishes the actual loaded source and waits for an independent
    observer to retain this kernel object. It cannot dispatch an arbitrary job.
    The initial one-shot is an engineering readback and has no provider work.
    """
    with ports.locked_context() as context:
        check_plan(plan, context, clock())
        require(journal.read("plan") == plan, "HP_SCHEDULER_ORIGINAL_PLAN_REQUIRED")
        intent, approval = journal.read("start.intent"), journal.read("start.approved")
        require(intent is not None and approval == {"operation": "start", "plan_sha256": digest(record(plan)),
                "intent_sha256": digest(record(intent))}, "HP_SCHEDULER_SCHEDULED_START_UNAPPROVED")
        current = ports.current_process()
        require(current["owner"] == plan["owner"] and current["image"] == plan["action"]["execute"]
                and current["argv"] == [plan["action"]["execute"], "-I", "-B", "-S",
                    str(layout.home(plan["owner"]) / "owner-guard/Enter-PortableEngineeringSupervisor.py"),
                    "--ticket", plan["nonce"]]
                and intent["created_100ns"] <= current["creation_100ns"] < plan["deadline_100ns"],
                "HP_SCHEDULER_LOADED_NATIVE_IDENTITY_MISMATCH")
        loaded = {"plan_sha256": digest(record(plan)), "nonce": plan["nonce"], "source": plan["source"],
                  "action": plan["action"], "pid": current["pid"], "creation_100ns": current["creation_100ns"]}
        ports.publish_loaded_and_wait_for_retained_observer(loaded, plan["deadline_100ns"])
        return {"status": "PORTABLE_ENGINEERING_ONESHOT_READBACK", "loaded": loaded,
                "worker_dispatched": False, "academic_progress": False, "student_publication_authorized": False}


def recover(activation, operation):
    require(lookup_mechanism(KIND, SIGNATURE) == MECHANISM, "HP_SCHEDULER_RECOVERY_NOT_REGISTERED")
    return activation.reconcile(operation)


def main():
    import argparse
    parser = argparse.ArgumentParser(description="HP query-only COM inventory; never registers a task")
    parser.add_argument("--inventory", action="store_true", required=True)
    parser.parse_args()
    try:
        print(json.dumps(ComScheduler(Path(__file__).resolve().parents[1]).inventory(), sort_keys=True))
    except (ValueError, OSError) as exc:
        print(json.dumps({"status": "HELD", "reason": str(exc), "scheduler_mutated": False}))
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
