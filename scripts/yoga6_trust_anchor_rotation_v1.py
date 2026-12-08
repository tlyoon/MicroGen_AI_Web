"""Owner-invoked, protected-release-bound Yoga6 bootstrap trust rotation."""
from __future__ import annotations

import argparse
import base64
from contextlib import closing, contextmanager
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import xml.etree.ElementTree as ET


ENGINE = "scripts/yoga6_native_reconcile_v1.py"
POLICY = "scripts/Refresh-MicroGenRegistryIntegrityPins.py"
SOURCE = "scripts/yoga6_trust_anchor_rotation_v1.py"
ANCHORS = (ENGINE, POLICY)
BOOTSTRAP = "MicroGen_AI_Web_Yoga6_Protected_Native_Bootstrap_v1"
PYTHON = Path(r"C:\Users\User\miniforge3\python.exe")
PR762_BASE = "aaef313f0698a72e67dcedbc887ce2e479052a02"
DB = "release.sqlite3"
DB_FILES = (DB, DB + "-journal", DB + "-wal", DB + "-shm")
LEDGER = "automatic_continuation_v1.json"
PROMPT = "CODEX_V7_CONTINUE_PROMPT.txt"
HEX = re.compile(r"[a-f0-9]{64}\Z")
NS = "{http://schemas.microsoft.com/windows/2004/02/mit/task}"
ARGUMENTS = "-NoProfile -NonInteractive -WindowStyle Hidden -EncodedCommand "
RECOVERY = ("Preserve the plan, backups and release journal. Reconcile the exact task, "
            "owner checkout and installed files before another operation.")


class Hold(RuntimeError):
    pass


ERRORS = (Hold, OSError, ValueError, TypeError, KeyError, sqlite3.Error,
          ET.ParseError, subprocess.SubprocessError)


def require(condition, reason):
    if not condition:
        raise Hold(reason)


def digest(body):
    return hashlib.sha256(body).hexdigest()


def encode(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")


def hashes(files):
    return {name: digest(body) for name, body in files.items()}


def ordinary_file(path):
    try:
        info = path.lstat()
    except FileNotFoundError as error:
        raise Hold(f"REQUIRED_ROTATION_FILE_MISSING {path.name}") from error
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1
            and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            and path.resolve(strict=True) == path, "UNSAFE_ROTATION_FILE")
    return path


def read(path):
    return ordinary_file(path).read_bytes()


def present(path):
    return os.path.lexists(path)


def persist(path, body):
    """Flush and publish immutable evidence using Windows no-clobber rename."""
    if not present(path):
        fd, name = tempfile.mkstemp(dir=path.parent, prefix=".rotation-stage-")
        temp = Path(name)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(body)
                stream.flush()
                os.fsync(stream.fileno())
            import ctypes

            move = ctypes.WinDLL("kernel32", use_last_error=True).MoveFileExW
            move.argtypes = (ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint)
            if not move(str(temp), str(path), 0x8) and not present(path):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            temp.unlink(missing_ok=True)
    require(read(path) == body, "IMMUTABLE_ROTATION_EVIDENCE_DIFFERS")


@contextmanager
def lock(path, *, create=False):
    import msvcrt

    if present(path):
        ordinary_file(path)
    with path.open("a+b" if create else "r+b") as stream:
        stream.seek(0)
        try:
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as error:
            raise Hold("NATIVE_OR_ROTATION_LEASE_BUSY") from error
        try:
            yield
        finally:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def verified_engine(path, expected):
    body = read(path)
    require(digest(body) == expected, "REVIEWED_VERIFIER_SHA_MISMATCH")
    namespace = {"__name__": "reviewed_yoga6_reconciler", "__file__": str(path)}
    exec(compile(body, str(path), "exec"), namespace)
    return SimpleNamespace(**namespace)


def ps_literal(value):
    return "'" + str(value).replace("'", "''") + "'"


def wrapper(entry, python, engine_sha, policy_sha):
    return (
        f"if ((Get-FileHash -LiteralPath '{entry}' -Algorithm SHA256 -ErrorAction Stop).Hash "
        f"-cne '{engine_sha.upper()}') {{ exit 2 }}\n"
        f"& '{python}' -B -I '{entry}' --scheduled --policy-sha '{policy_sha}'\n"
        "exit $LASTEXITCODE"
    )


def enrolled_lowercase_wrapper(entry, python, engine_sha, policy_sha):
    # Original owner enrollment used lowercase SHA256 and ToLowerInvariant().
    # Keep this exact known historical format instead of trusting arbitrary PS.
    return (
        f"if ((Get-FileHash -LiteralPath '{entry}' -Algorithm SHA256 -ErrorAction Stop).Hash.ToLowerInvariant() "
        f"-cne '{engine_sha}') {{ exit 2 }}\n"
        f"& '{python}' -B -I '{entry}' --scheduled --policy-sha '{policy_sha}'\n"
        "exit $LASTEXITCODE"
    )


def _exact_action_variants(value):
    return (value, value + "\n", value.replace("\n", "\r\n"),
            (value + "\n").replace("\n", "\r\n"))


def protected_anchor_generation_chain(old, generations, final):
    # Every intermediate PR is independently proven by native.chain() with
    # exact-head Windows CI. No repeated or retired anchor generation is valid.
    changes = [current for prior, current in zip([old] + generations, generations)
               if prior != current]
    require(1 <= len(changes) <= 8 and changes[-1] == final and final != old
            and all(row != old and row not in changes[:i]
                    for i, row in enumerate(changes)),
            "ROTATION_PROTECTED_GENERATION_CHAIN_UNVERIFIED")
    return changes


def repin(action, entry, python, old, new):
    require(action.startswith(ARGUMENTS), "BOOTSTRAP_ENCODED_ACTION_PREFIX_CHANGED")
    encoded = action[len(ARGUMENTS):]
    try:
        raw = base64.b64decode(encoded, validate=True)
        original = raw.decode("utf-16-le")
    except (ValueError, UnicodeError) as error:
        raise Hold("BOOTSTRAP_ENCODED_ACTION_MALFORMED") from error
    require(base64.b64encode(raw).decode("ascii") == encoded,
            "BOOTSTRAP_ENCODED_ACTION_NOT_CANONICAL")
    modern = wrapper(entry, python, old[ENGINE], old[POLICY])
    enrolled = enrolled_lowercase_wrapper(entry, python, old[ENGINE], old[POLICY])
    if original in _exact_action_variants(modern):
        old_engine, new_engine = old[ENGINE].upper(), new[ENGINE].upper()
    elif original in _exact_action_variants(enrolled):
        old_engine, new_engine = old[ENGINE], new[ENGINE]
    else:
        raise Hold("BOOTSTRAP_ACTION_OR_OLD_PINS_CHANGED")
    require(original.count(old_engine) == 1 and original.count(old[POLICY]) == 1,
            "BOOTSTRAP_PIN_OPERAND_NOT_UNIQUE")
    updated = original.replace(old_engine, new_engine, 1)
    updated = updated.replace(old[POLICY], new[POLICY], 1)
    return ARGUMENTS + base64.b64encode(updated.encode("utf-16-le")).decode("ascii")


def element(parent, name):
    matches = parent.findall(NS + name)
    require(len(matches) == 1, "BOOTSTRAP_TASK_XML_STRUCTURE_CHANGED")
    return matches[0]


@dataclass(frozen=True)
class Task:
    xml: str
    security: str
    enabled: bool
    running: int
    sid: str

    def inspect(self, native):
        require("<!" not in self.xml and self.security and self.sid == native.SID
                and type(self.enabled) is bool and type(self.running) is int and self.running >= 0,
                "BOOTSTRAP_TASK_SECURITY_OR_PRINCIPAL_CHANGED")
        root = ET.fromstring(self.xml)
        require(root.tag == NS + "Task", "BOOTSTRAP_TASK_XML_STRUCTURE_CHANGED")
        principals = element(root, "Principals")
        principal = element(principals, "Principal")
        actions = element(root, "Actions")
        action = element(actions, "Exec")
        require(len(principals) == len(actions) == 1 and principal.get("id")
                and actions.get("Context", principal.get("id")) == principal.get("id")
                and element(principal, "LogonType").text == "InteractiveToken"
                and (element(action, "Command").text or "").casefold() == native.PS.casefold(),
                "BOOTSTRAP_TASK_ACTION_OR_PRINCIPAL_CHANGED")
        arguments = element(action, "Arguments")
        require(bool(arguments.text), "BOOTSTRAP_TASK_ARGUMENTS_MISSING")
        settings = element(root, "Settings")
        require(element(settings, "MultipleInstancesPolicy").text == "IgnoreNew",
                "BOOTSTRAP_TASK_INSTANCE_POLICY_CHANGED")
        enabled = settings.findall(NS + "Enabled")
        require(len(enabled) <= 1 and (enabled[0].text if enabled else "true") ==
                str(self.enabled).lower(), "BOOTSTRAP_TASK_ENABLED_STATE_UNVERIFIED")
        if enabled:
            settings.remove(enabled[0])
        text = arguments.text
        arguments.text = None
        for node in root.iter():
            if len(node) and not (node.text or "").strip():
                node.text = None
            if not (node.tail or "").strip():
                node.tail = None
        identity = digest(encode([ET.tostring(root, encoding="unicode"), self.security, self.sid]))
        return identity, text


class Windows:
    """Access the one enrolled root task and run the verified native entrypoint."""

    def __init__(self, native):
        self.native = native

    def _ps(self, operation):
        prefix = (
            "$ErrorActionPreference='Stop';"
            "$service=New-Object -ComObject Schedule.Service;$service.Connect();"
            "$folder=$service.GetFolder('\\');"
            f"$task=$folder.GetTask('{BOOTSTRAP}');"
            f"if($task.Path -cne '\\{BOOTSTRAP}'){{throw 'unexpected task'}};"
        )
        return self.native.run_ps(prefix + operation)

    def snapshot(self):
        data = self._ps(
            "$p=$task.Definition.Principal.UserId;"
            "$sid=if($p -match '^S-1-'){$p}else{"
            "([Security.Principal.NTAccount]::new($p)).Translate("
            "[Security.Principal.SecurityIdentifier]).Value};"
            "$v=@{xml=$task.Xml;security=$task.GetSecurityDescriptor(7);enabled=$task.Enabled;"
            "running=$task.GetInstances(0).Count;sid=$sid}|ConvertTo-Json -Compress;"
            "[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($v))"
        )
        return Task(**json.loads(base64.b64decode(data, validate=True)))

    def _guard(self, task):
        # Compare the immediate COM read before issuing each scheduler write.
        encoded = base64.b64encode(task.xml.encode("utf-16-le")).decode("ascii")
        security = ps_literal(task.security)
        return (
            f"if([Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($task.Xml)) -cne '{encoded}'"
            f" -or $task.GetSecurityDescriptor(7) -cne {security}){{throw 'task changed'}};"
        )

    def enabled(self, task, enabled):
        self._ps(self._guard(task) + ("$task.Enabled=$true" if enabled else "$task.Enabled=$false"))

    def action(self, task, arguments):
        # TASK_UPDATE | TASK_DISABLE | TASK_DONT_ADD_PRINCIPAL_ACE |
        # TASK_IGNORE_REGISTRATION_TRIGGERS. Preserve the existing DACL.
        self._ps(self._guard(task) + (
            "if($task.Enabled -or $task.GetInstances(0).Count -ne 0){throw 'task busy'};"
            "$d=$task.Definition;"
            f"$d.Actions.Item(1).Arguments={ps_literal(arguments)};"
            f"$null=$folder.RegisterTaskDefinition('{BOOTSTRAP}',$d,60,"
            "$d.Principal.UserId,$null,3,$null)"
        ))

    def idle(self):
        self.native.require_idle()
        legacy = self.native.run_ps(
            "$ErrorActionPreference='Stop';"
            "$s=New-Object -ComObject Schedule.Service;$s.Connect();"
            f"$t=$s.GetFolder('\\').GetTask('{self.native.LEGACY_TASK}');"
            "if(!$t.Enabled -and $t.GetInstances(0).Count -eq 0){'IDLE'}"
        )
        require(legacy == "IDLE", "LEGACY_V12_RUNNING_OR_ENABLED")

    def converge(self, target, engine_sha, policy_sha, proof):
        entry = self.native.STABLE / Path(ENGINE).name
        command = convergence_command(entry, target, engine_sha, policy_sha, proof)
        result = self.native.invoke(command, timeout=3600)
        try:
            receipt = json.loads(result.stdout)
        except ValueError:
            receipt = {}
        if isinstance(receipt, dict) and receipt.get("status") == "HELD":
            reason = receipt.get("reason")
            if isinstance(reason, str) and re.fullmatch(r"[A-Z0-9_]{1,150}", reason):
                raise Hold(f"PINNED_NATIVE_CONVERGENCE_HELD {reason}")
        require(result.returncode == 0 and
                receipt == self.native.report("NATIVE_AND_OWNER_SOURCE_CONVERGED", main_sha=target),
                "PINNED_NATIVE_CONVERGENCE_HELD")
        return receipt


# The child takes the native lease itself. This literal and the parent script
# name contain no controller, integrator or cutover signatures in require_idle.
CHILD = """
import argparse, hashlib, json, sys
from pathlib import Path
entry, target, expected, witnesses, mode, option, policy = sys.argv[1:]
if (mode, option) != ("--converge-only", "--policy-sha"):
    raise SystemExit(2)
path = Path(entry)
body = path.read_bytes()
if hashlib.sha256(body).hexdigest() != expected:
    raise SystemExit(2)
scope = {"__name__": "rotation_convergence", "__file__": entry}
exec(compile(body, entry, "exec"), scope)
class TargetGitHub(scope["GitHub"]):
    def main(self):
        current = super().main()
        scope["need"](current == target, "ROTATION_TARGET_NO_LONGER_LIVE_MAIN")
        return current
    def merge(self, git, commit, parent):
        result = super().merge(git, commit, parent)
        body = json.dumps(result, sort_keys=True, separators=(",", ":")).encode("utf-8")
        scope["need"](hashlib.sha256(body).hexdigest() == json.loads(witnesses).get(commit),
                      "ROTATION_CHILD_PROTECTED_PR_PROOF_CHANGED")
        return result
args = argparse.Namespace(enroll=None, converge_only=True, policy_sha=policy)
try:
    raise SystemExit(scope["owner_cycle"](args, TargetGitHub()))
except scope["Held"] as error:
    print(json.dumps({"status": "HELD", "reason": str(error)}), flush=True)
    raise SystemExit(2)
"""


def convergence_command(entry, target, engine_sha, policy_sha, proof):
    witnesses = encode({row["merge"]: digest(encode(row)) for row in proof}).decode("ascii")
    return [str(PYTHON), "-B", "-I", "-c", CHILD, str(entry), target, engine_sha,
            witnesses, "--converge-only", "--policy-sha", policy_sha]


def journal_files(state):
    return {name: read(state / name) for name in DB_FILES
            if name == DB or present(state / name)}


def journal_rows(bodies):
    # Only a private copy is opened as SQLite. A hot rollback needs native
    # recovery before rotation. Keep raw backups of every present sidecar.
    require(not bodies.get(DB + "-journal"), "RELEASE_JOURNAL_HOT_ROLLBACK_PRESENT")
    with tempfile.TemporaryDirectory(prefix="yoga6-rotation-db-") as folder:
        copy = Path(folder) / DB
        for name, body in bodies.items():
            (copy.parent / name).write_bytes(body)
        with closing(sqlite3.connect(copy.as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            require(db.execute("PRAGMA quick_check").fetchall() == [("ok",)],
                    "RELEASE_JOURNAL_INTEGRITY_FAILED")
            rows = db.execute("SELECT id,phase,evidence,recorded_utc,settled_utc "
                              "FROM checkpoints ORDER BY id").fetchall()
    require(rows and all(row[1] != "PREPARED" for row in rows),
            "UNENROLLED_OR_PENDING_NATIVE_RELEASE")
    return rows


def read_journal(state):
    bodies = journal_files(state)
    rows = journal_rows(bodies)
    require(bodies == journal_files(state), "RELEASE_JOURNAL_CHANGED_DURING_READ")
    return bodies, rows


def anchor_hashes(git, commit):
    return {name: digest(git.blob(commit, name)) for name in ANCHORS}


def protected_blob(github, git, target, name):
    fields = git.text("ls-tree", target, "--", name).split("\t", 1)[0].split()
    require(len(fields) == 3 and fields[:2] == ["100644", "blob"]
            and re.fullmatch(r"[a-f0-9]{40}", fields[2]), "PROTECTED_ANCHOR_TREE_ENTRY_INVALID")
    remote = github.get("git/blobs/" + fields[2])
    require(remote["sha"] == fields[2] and remote["encoding"] == "base64",
            "LIVE_PROTECTED_ANCHOR_BLOB_IDENTITY_CHANGED")
    body = base64.b64decode(remote["content"].replace("\n", ""), validate=True)
    require(remote["size"] == len(body) and body == git.blob(target, name),
            "LIVE_PROTECTED_ANCHOR_BYTES_DIFFER")
    return body


class Rotation:
    def __init__(self, native, github, source, owner, windows, script, verifier_sha):
        self.native, self.github, self.source, self.owner = native, github, source, owner
        self.windows, self.script, self.verifier_sha = windows, script, verifier_sha
        self.state = native.STABLE / "state"
        self.evidence = self.state / "trust-anchor-rotation-v1"
        self.entry = native.STABLE / Path(ENGINE).name
        self.ledger = native.ROOT / native.LONG / LEDGER
        self.prompt = native.ROOT / native.LONG / PROMPT
        self.errors = ERRORS + (native.Held,)

    def live(self, target):
        self.github.protection()
        require(self.github.main() == target, "ROTATION_TARGET_NO_LONGER_LIVE_MAIN")

    def source_proof(self, baseline, target):
        self.live(target)
        require(self.source.text("rev-parse", "HEAD") == target
                and read(self.script) == self.source.blob(target, SOURCE),
                "ROLLOVER_TOOL_MUST_BE_FROM_EXACT_PROTECTED_MAIN")
        verifier = self.source.blob(target, ENGINE)
        require(digest(verifier) == self.verifier_sha
                and read(self.script.with_name(Path(ENGINE).name)) == verifier,
                "ROLLOVER_VERIFIER_MUST_BE_FROM_EXACT_PROTECTED_MAIN")
        clear_workflow = getattr(self.native.GitHub.workflow, "cache_clear", None)
        if clear_workflow:
            clear_workflow()
        proof = self.native.chain(self.source, self.github, baseline, target)
        require(proof and (baseline != PR762_BASE or any(row["pr"] == 762 for row in proof)),
                "REQUIRED_PROTECTED_ROTATION_PR_MISSING")
        old = anchor_hashes(self.source, baseline)
        anchors = {name: protected_blob(self.github, self.source, target, name) for name in ANCHORS}
        new = hashes(anchors)
        generations = [anchor_hashes(self.source, row["merge"]) for row in proof]
        changes = protected_anchor_generation_chain(old, generations, new)
        # Intermediate transitions are not trusted merely because the local Git
        # checkout contains them: independently bind their exact GitHub blobs.
        for row, current in zip(proof, generations):
            if current != old and current != new:
                for name in ANCHORS:
                    require(digest(protected_blob(self.github, self.source, row["merge"], name))
                            == current[name],
                            "INTERMEDIATE_PROTECTED_ANCHOR_IDENTITY_UNVERIFIED")
        for name in ANCHORS:
            if old[name] != new[name]:
                history = self.source.text("rev-list", "--first-parent", baseline, "--", name).splitlines()
                require(all(digest(self.source.blob(commit, name)) != new[name] for commit in history),
                        "ROTATION_REUSES_RETIRED_ANCHOR_BYTES")
        self.live(target)
        return proof, old, anchors

    def package(self, target, check):
        files, prompt = self.native.package(self.source, target, check)
        require(digest(read(self.prompt)) == prompt, "OWNER_PROMPT_PIN_CHANGED")
        return files

    def exact_package(self, identities):
        require({name: digest(read(self.native.ROOT / name)) for name in identities} == identities,
                "INSTALLED_NATIVE_PACKAGE_BYTES_CHANGED")

    def anchor_paths(self):
        return {name: self.native.STABLE / Path(name).name for name in ANCHORS}

    def installed(self):
        return {name: read(path) for name, path in self.anchor_paths().items()}

    def task_state(self, plan, *, idle=True):
        task = self.windows.snapshot()
        identity, action = task.inspect(self.native)
        require(identity == plan["task_identity"] and action in (plan["old_action"], plan["new_action"]),
                "BOOTSTRAP_TASK_IDENTITY_CHANGED")
        require(not idle or task.running == 0, "BOOTSTRAP_TASK_HAS_RUNNING_INSTANCE")
        return task, action

    def preparation(self, target, xml_sha):
        self.windows.idle()
        task = self.windows.snapshot()
        identity, action = task.inspect(self.native)
        require(task.enabled and task.running == 0 and digest(task.xml.encode("utf-16-le")) == xml_sha,
                "ORIGINAL_ENABLED_BOOTSTRAP_TASK_XML_SHA_OR_STATE_CHANGED")
        journal, rows = read_journal(self.state)
        current = next((json.loads(row[2]) for row in reversed(rows) if row[1] == "COMPLETE"), None)
        require(current is not None, "OWNER_RELEASE_BASELINE_UNENROLLED")
        baseline = current["target"]
        require(self.owner.owner() == baseline, "OWNER_NOT_AT_LAST_COMPLETE_RELEASE")
        circuit = next((json.loads(row[2]) for row in reversed(rows)
                        if row[1] == "GITHUB_READ_CIRCUIT"), None)
        require(not circuit or time.time() >= circuit["retry_after_epoch"], "NATIVE_GITHUB_READ_COOLDOWN_ACTIVE")
        proof, old, anchors = self.source_proof(baseline, target)
        installed = self.installed()
        require(hashes(installed) == old, "INSTALLED_OLD_ANCHOR_SHA_DIFFERS_FROM_ENROLLED_BASELINE")
        policy = self.anchor_paths()[POLICY]
        previous = self.package(baseline, self.native.policy_checker(policy, old[POLICY]))
        require(hashes(previous) == current["after"], "ENROLLED_NATIVE_PACKAGE_HASHES_CHANGED")
        self.exact_package(current["after"])
        # Evaluate only the independently verified target policy, as an
        # in-memory checker. It must accept both sides of the native upgrade.
        trusted = {"__name__": "verified_target_pin_policy"}
        exec(compile(anchors[POLICY], POLICY, "exec"), trusted)
        self.package(baseline, trusted["check_blobs"])
        candidate = self.package(target, trusted["check_blobs"])
        self.native.registry_extension(previous, candidate)
        new = hashes(anchors)
        updated = repin(action, self.entry, PYTHON, old, new)
        backups = {
            **{Path(name).name: body for name, body in installed.items()},
            **journal, "task.xml": task.xml.encode("utf-16-le"),
            "task-security.txt": task.security.encode("utf-8"), LEDGER: read(self.ledger),
        }
        before, after = hashes(previous), hashes(candidate)
        plan = {
            "version": 1, "baseline": baseline, "target": target, "proof": proof,
            "old_anchors": old, "new_anchors": new, "old_action": action, "new_action": updated,
            "task_path": "\\" + BOOTSTRAP, "owner_sid": task.sid, "task_identity": identity,
            "backup_sha256": hashes(backups), "journal_rows_sha256": digest(encode(rows)),
            "package_before": before, "package_after": after,
            "package_changes": [name for name in before if before[name] != after[name]],
            "tool_sha256": digest(read(self.script)), "prompt_sha256": digest(read(self.prompt)),
        }
        self.live(target)
        self.windows.idle()
        require(self.windows.snapshot() == task and self.owner.owner() == baseline,
                "OWNER_OR_BOOTSTRAP_TASK_CHANGED_DURING_PLAN")
        return plan, backups, anchors

    def plan(self, target, xml_sha):
        self.evidence.mkdir(exist_ok=True)
        self.native.ordinary(self.evidence, directory=True)
        try:
            with lock(self.state / "cycle.lock"):
                plan, _, _ = self.preparation(target, xml_sha)
                body = encode(plan)
                pin = digest(body)
                persist(self.evidence / (pin + ".json"), body)
        except self.errors as error:
            self.record_hold(self.evidence, {"target": target, "task_xml_sha256": xml_sha}, error)
            raise
        return self.native.report("ROTATION_PLAN_VERIFIED", plan_sha256=pin, plan=plan)

    def phase_bytes(self, transaction, phase, pin):
        evidence = {"phase": phase, "plan_sha256": pin}
        if phase == "complete":
            evidence["receipt_sha256"] = digest(read(transaction / "completion.json"))
        return encode(evidence)

    def mark(self, transaction, phase, pin):
        persist(transaction / (phase + ".json"), self.phase_bytes(transaction, phase, pin))

    def marked(self, transaction, phase, pin):
        path = transaction / (phase + ".json")
        if not present(path):
            return False
        require(read(path) == self.phase_bytes(transaction, phase, pin),
                "ROTATION_PHASE_EVIDENCE_CHANGED")
        return True

    def record_hold(self, folder, operands, error):
        record = encode({"status": "HELD", "reason": error_reason(error),
                         "action": getattr(error, "action", RECOVERY), **operands})
        persist(folder / ("held-" + digest(record) + ".json"), record)

    def backup(self, transaction, plan, pin, originals=None):
        saved = {}
        for name, expected in plan["backup_sha256"].items():
            path = transaction / name
            require(path.parent == transaction and path.name == name, "UNSAFE_BACKUP_NAME")
            if originals is not None:
                persist(path, originals[name])
            require(present(path), "IMMUTABLE_ROTATION_BACKUP_MISSING")
            saved[name] = read(path)
            require(digest(saved[name]) == expected, "IMMUTABLE_ROTATION_BACKUP_CHANGED")
        require(read(transaction / "plan.json") == encode(plan)
                and digest(encode(plan)) == pin, "TRANSACTION_PLAN_BINDING_CHANGED")
        return saved

    def unchanged_owner_inputs(self, plan):
        require(digest(read(self.prompt)) == plan["prompt_sha256"]
                and digest(read(self.ledger)) == plan["backup_sha256"][LEDGER],
                "OWNER_PROMPT_OR_LAUNCH_LEDGER_CHANGED")

    def old_state(self, plan):
        self.windows.idle()
        self.exact_package(plan["package_before"])
        self.unchanged_owner_inputs(plan)
        require(hashes(journal_files(self.state)) == {
            name: sha for name, sha in plan["backup_sha256"].items() if name in DB_FILES
        } and self.owner.owner() == plan["baseline"], "BASELINE_JOURNAL_OR_OWNER_CHANGED")

    def converged(self, plan, saved):
        self.windows.idle()
        self.live(plan["target"])
        self.exact_package(plan["package_after"])
        self.unchanged_owner_inputs(plan)
        files, current = read_journal(self.state)
        old = journal_rows({name: saved[name] for name in DB_FILES if name in saved})
        require(digest(encode(old)) == plan["journal_rows_sha256"] and current[:len(old)] == old,
                "RELEASE_JOURNAL_HISTORY_CHANGED")
        wanted = {"baseline": plan["baseline"], "target": plan["target"],
                  "owner_before": plan["baseline"], "proof": plan["proof"],
                  "before": plan["package_before"], "after": plan["package_after"]}
        suffix = [(row[1], json.loads(row[2])) for row in current[len(old):]]
        require(suffix in ([("COMPLETE", wanted)], [("COMPLETE", wanted), ("GITHUB_READ_CIRCUIT", None)])
                and self.owner.owner() == plan["target"]
                and hashes(self.installed()) == plan["new_anchors"],
                "PINNED_CONVERGENCE_OUTCOME_UNVERIFIED")
        return hashes(files)


    def apply(self, pin):
        self.native.ordinary(self.evidence, directory=True)
        raw = read(self.evidence / (pin + ".json"))
        require(digest(raw) == pin, "PLAN_CONTENT_HASH_MISMATCH")
        plan = json.loads(raw)
        require(encode(plan) == raw and plan["version"] == 1, "PLAN_FORMAT_CHANGED")
        folder = self.evidence / ("txn-" + pin)
        with lock(self.evidence / "rotation.lock", create=True):
            for other in self.evidence.glob("txn-*"):
                self.native.ordinary(other, directory=True)
                if other != folder:
                    other_pin = other.name.removeprefix("txn-")
                    require(HEX.fullmatch(other_pin) and self.marked(other, "complete", other_pin),
                            "OTHER_ROTATION_DEPENDENCY_UNSETTLED")
            if present(folder):
                self.native.ordinary(folder, directory=True)
                if self.marked(folder, "complete", pin):
                    self.backup(folder, plan, pin)
                    receipt = json.loads(read(folder / "completion.json"))
                    require(receipt["plan_sha256"] == pin and receipt["main_sha"] == plan["target"],
                            "ROTATION_COMPLETION_RECEIPT_CHANGED")
                    return {**receipt, "status": "ROTATION_ALREADY_COMPLETE"}
            try:
                return self.cutover(folder, plan, pin)
            except self.errors as error:
                directory = folder if folder.is_dir() else self.evidence
                self.record_hold(directory, {"target": plan["target"], "plan_sha256": pin}, error)
                raise

    def cutover(self, folder, plan, pin):
        with lock(self.state / "cycle.lock"):
            pending = self.marked(folder, "intent", pin)
            if not pending:
                checked, originals, anchors = self.preparation(
                    plan["target"], plan["backup_sha256"]["task.xml"])
                require(checked == plan, "LIVE_PLAN_WITNESS_CHANGED")
                folder.mkdir(exist_ok=True)
                self.native.ordinary(folder, directory=True)
                persist(folder / "plan.json", encode(plan))
                self.backup(folder, plan, pin, originals)
                self.old_state(plan)
                self.live(plan["target"])
                self.mark(folder, "intent", pin)

            if self.marked(folder, "enable-intent", pin):
                self.disable_after_resume_failure(plan)
                raise Hold("TASK_ENABLE_OUTCOME_REQUIRES_OWNER_REVIEW")

            task, action = self.task_state(plan, idle=False)
            if task.enabled:
                if action == plan["new_action"]:
                    self.disable_after_resume_failure(plan)
                    raise Hold("BOOTSTRAP_EXTERNALLY_ENABLED_DURING_ROTATION")
                require(action == plan["old_action"] and
                        digest(task.xml.encode("utf-16-le")) == plan["backup_sha256"]["task.xml"],
                        "ENABLED_TASK_IS_NOT_ORIGINAL")
                self.windows.enabled(task, False)
                task, action = self.task_state(plan)
            require(not task.enabled and task.running == 0, "BOOTSTRAP_DISABLE_NOT_VERIFIED")

            saved = self.backup(folder, plan, pin)
            if pending:
                proof, old, anchors = self.source_proof(plan["baseline"], plan["target"])
                require(proof == plan["proof"] and old == plan["old_anchors"]
                        and hashes(anchors) == plan["new_anchors"]
                        and digest(read(self.script)) == plan["tool_sha256"], "LIVE_RELEASE_PROOF_CHANGED")
            invoked = self.marked(folder, "converge-intent", pin)
            if not invoked:
                self.old_state(plan)
                for name, path in self.anchor_paths().items():
                    require(read(path) in (saved[path.name], anchors[name]),
                            "INTERRUPTED_ROTATION_HAS_UNKNOWN_ANCHOR")
                for name, path in self.anchor_paths().items():
                    if read(path) != anchors[name]:
                        self.native.atomic(path, anchors[name])
                if action != plan["new_action"]:
                    self.windows.action(task, plan["new_action"])
                self.old_state(plan)
                self.check_installed(plan)
                self.live(plan["target"])
                self.mark(folder, "converge-intent", pin)

        if not invoked:
            # The task is disabled and the rollover lease stays held while
            # the pinned child acquires the native lease through owner_cycle.
            self.windows.converge(plan["target"], plan["new_anchors"][ENGINE],
                                  plan["new_anchors"][POLICY], plan["proof"])

        with lock(self.state / "cycle.lock"):
            journal = self.converged(plan, saved)
            task = self.check_installed(plan)
            self.live(plan["target"])
            self.mark(folder, "enable-intent", pin)
            try:
                self.windows.enabled(task, True)
                resumed, action = self.task_state(plan, idle=False)
                require(resumed.enabled and action == plan["new_action"], "BOOTSTRAP_RESUME_NOT_VERIFIED")
                receipt = self.native.report(
                    "ROTATION_COMPLETE", plan_sha256=pin, main_sha=plan["target"],
                    installed_anchor_sha256=plan["new_anchors"], release_journal_sha256=journal,
                    resumed_task_xml_sha256=digest(resumed.xml.encode("utf-16-le")),
                )
                persist(folder / "completion.json", encode(receipt))
                self.mark(folder, "complete", pin)
            except self.errors:
                self.disable_after_resume_failure(plan)
                raise
        return receipt

    def check_installed(self, plan):
        task, action = self.task_state(plan)
        require(not task.enabled and action == plan["new_action"]
                and hashes(self.installed()) == plan["new_anchors"], "NEW_DISABLED_BOOTSTRAP_BYTES_UNVERIFIED")
        return task

    def disable_after_resume_failure(self, plan):
        task, action = self.task_state(plan, idle=False)
        require(action == plan["new_action"], "RESUME_TASK_ACTION_IDENTITY_CHANGED")
        if task.enabled:
            self.windows.enabled(task, False)
        task, _ = self.task_state(plan, idle=False)
        require(not task.enabled, "BOOTSTRAP_RESUME_FAILURE_DISABLE_NOT_VERIFIED")


def error_reason(error):
    if isinstance(error, Hold) or hasattr(error, "action"):
        return str(error)
    return type(error).__name__.upper()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--plan", action="store_true")
    mode.add_argument("--apply", metavar="PLAN_SHA256")
    parser.add_argument("--target")
    parser.add_argument("--old-task-xml-sha")
    parser.add_argument("--verifier-sha", required=True)
    args = parser.parse_args(argv)
    try:
        require(os.name == "nt" and sys.flags.isolated and sys.dont_write_bytecode,
                "USE_REVIEWED_YOGA6_PYTHON_WITH_-B_-I")
        require(HEX.fullmatch(args.verifier_sha), "REVIEWED_VERIFIER_SHA_REQUIRED")
        script = Path(__file__).absolute()
        native = verified_engine(script.with_name(Path(ENGINE).name), args.verifier_sha)
        try:
            native.require_owner()
            for directory in (native.ROOT, native.STABLE, native.OWNER, native.STABLE / "state"):
                native.ordinary(directory, directory=True)
            require(Path(sys.executable) == PYTHON and PYTHON.is_file()
                    and PYTHON.resolve(strict=True) == PYTHON and not PYTHON.is_symlink(),
                    "ENROLLED_BOOTSTRAP_PYTHON_PATH_REQUIRED")
            source = native.Git(script.parents[1], read_only=True)
            rotation = Rotation(native, native.GitHub(), source, native.Git(native.OWNER),
                                Windows(native), script, args.verifier_sha)
            if args.plan:
                require(native.oid(args.target) and HEX.fullmatch(args.old_task_xml_sha or ""),
                        "EXACT_TARGET_AND_REVIEWED_OLD_TASK_XML_SHA_REQUIRED")
                result = rotation.plan(args.target, args.old_task_xml_sha)
            else:
                require(HEX.fullmatch(args.apply) and args.target is None and args.old_task_xml_sha is None,
                        "APPLY_REQUIRES_ONLY_REVIEWED_PLAN_SHA256")
                result = rotation.apply(args.apply)
        except native.Held as error:
            print(encode(native.outcome_for(error)).decode("utf-8"))
            return 2
        print(encode(result).decode("utf-8"))
        return 0
    except ERRORS as error:
        print(encode({"status": "HELD", "reason": error_reason(error), "action": RECOVERY,
                      "model_sends": 0, "github_writes": 0, "academic_progress": False,
                      "student_publication_authorized": False}).decode("utf-8"))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
