"""Explicit test observations; never owner approval, enrollment or live effects.

Only tests import this handler. Production machine, token, source and runtime
guards are unchanged. There is no autouse fixture or process-wide host rewrite.
"""
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import base64
import re
import hashlib

from selenium_pipeline.recovery_registry import lookup_mechanism

KIND = "hosted_windows_test_fixture"
SIGNATURE = "HP_HOSTED_WINDOWS_FIXTURE_REJECTED_BY_AMBIENT_MACHINE_OR_TOKEN"
MECHANISM = "TEST_ONLY_SCOPED_OBSERVATIONS_AND_SEPARATE_REAL_GUARD_REJECTION"


def registered():
    assert lookup_mechanism(KIND, SIGNATURE) == MECHANISM


def hosted_qa_basetemp(source_root, runner_temp):
    """Create a unique disposable pytest base outside the actual checkout."""
    import tempfile
    registered()
    assert lookup_mechanism(KIND, "HOSTED_PYTEST_BASETEMP_INSIDE_PROTECTED_SOURCE") == "ISOLATED_RUNNER_TEMP_BASE_WITH_SOURCE_MUTATION_GUARD"
    source = Path(source_root).resolve(strict=True)
    parent = Path(runner_temp).resolve(strict=True)
    if not source.is_dir() or not parent.is_dir():
        raise ValueError("HOSTED_QA_EXISTING_DIRECTORY_REQUIRED")
    if parent == source or source in parent.parents or parent in source.parents:
        raise ValueError("HOSTED_QA_SCRATCH_SOURCE_OVERLAP")
    scratch = Path(tempfile.mkdtemp(prefix="maw-pytest-", dir=parent)).resolve(strict=True)
    if scratch.parent != parent or scratch == source or source in scratch.parents:
        raise ValueError("HOSTED_QA_SCRATCH_SOURCE_OVERLAP")
    # Pytest can remove its basetemp; pass only a nonexistent child of a
    # newly created dedicated directory, never an existing shared directory.
    return scratch / "pytest"


@contextmanager
def hp_machine(monkeypatch):
    """One test scope only. Does not supply any owner/claim/launch capability."""
    from selenium_pipeline import development_windows_owner_evidence_v1 as native
    registered()
    with monkeypatch.context() as scope:
        scope.setattr(native, "machine_name", lambda: "HP")
        yield


def scheduler_observations(script, owner, *, elevated=False):
    """Inject only after the test has replaced the entire live COM service.

    Run the real PowerShell checks and effects against fixed fixture objects.
    A rejected observation still encounters the unmodified production checks.
    """
    registered()
    assert "$s = $global:service" in script
    assert "New-Object -ComObject" not in script, "Live COM is not a fixture port"
    def quote(value):
        return "'" + value.replace("'", "''") + "'"
    expressions = {
        "[Security.Principal.WindowsIdentity]::GetCurrent()":
            "([pscustomobject]@{User=[pscustomobject]@{Value=" + quote(owner["sid"]) + "}})",
        "[Environment]::GetFolderPath('UserProfile')": quote(owner["profile"]),
        "[Diagnostics.Process]::GetCurrentProcess().SessionId": str(owner["session_id"]),
        "[Environment]::MachineName": quote(owner["machine"]),
        "([Security.Principal.WindowsPrincipal]::new($identity)).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)":
            "$true" if elevated else "$false",
    }
    for expression, value in expressions.items():
        assert script.count(expression) == 1, expression
        script = script.replace(expression, value)
    return script


def powershell_invoked_operands(payload):
    """Small selected-fixture lexer: quoted regex pipes are not invocations.

    This deliberately does not claim to interpret arbitrary PowerShell. The
    selected fixture bodies and variable-bound ports are separately reviewed.
    """
    def quoted(start):
        quote, index, result = payload[start], start + 1, []
        while index < len(payload):
            char = payload[index]
            if char == '`' and quote == '"' and index + 1 < len(payload):
                result.append(payload[index+1]); index += 2; continue
            if char == quote:
                if quote == "'" and payload[index:index+2] == "''":
                    result.append("'"); index += 2; continue
                return ''.join(result), index + 1
            result.append(char); index += 1
        raise PermissionError("AUTHOR_SCOPE_FORBIDS_EXECUTABLE: ambiguous PowerShell quotation")
    index = 0
    while index < len(payload):
        if payload.startswith('<#', index):
            end = payload.find('#>', index+2)
            if end < 0: raise PermissionError("AUTHOR_SCOPE_FORBIDS_EXECUTABLE: incomplete comment")
            index = end + 2; continue
        if payload[index] == '#':
            end = payload.find('\n', index)
            index = len(payload) if end < 0 else end + 1; continue
        if payload[index] in ("'", '"'):
            _, index = quoted(index); continue
        if payload[index] in ('&', '|'):
            index += 1
            while index < len(payload) and (payload[index].isspace() or payload[index] == '&'): index += 1
            if index == len(payload): break
            if payload[index] in ("'", '"'):
                token, index = quoted(index)
            else:
                end = index
                while end < len(payload) and not payload[end].isspace() and payload[end] not in ';|{}': end += 1
                token, index = payload[index:end], max(end, index+1)
            yield token
            continue
        index += 1


def author_command(command, *, executable=None, cwd=None, source_root=None):
    """Check actual argv BEFORE Popen; Windows audit executable can be None."""
    if isinstance(command, str):
        from selenium_pipeline.development_zenbook_windows_observer_v1 import command_argv
        words = command_argv(command)
    elif isinstance(command, (list, tuple)):
        words = [os.fsdecode(word) for word in command]
    else:
        raise PermissionError("AUTHOR_TEST_ARGV_REQUIRED")
    if not words:
        raise PermissionError("AUTHOR_TEST_ARGV_REQUIRED")
    name = Path(os.fsdecode(executable) if executable is not None else words[0]).name.casefold()
    if any(word in name for word in ("codex", "gemini", "pdflatex", "chrome", "msedge", "curl")) or name in ("gh", "gh.exe"):
        raise PermissionError("AUTHOR_SCOPE_FORBIDS_EXECUTABLE: " + name)
    if name in ("node", "node.exe") and any("codex" in Path(word).name.casefold() for word in words[1:3]):
        raise PermissionError("AUTHOR_SCOPE_FORBIDS_EXECUTABLE: node Codex entrypoint")
    # Inspect the actual shell/code operand as well as the outer executable.
    # This is a selected-fixture guard, not a general sandbox for arbitrary code.
    if name in ("powershell", "powershell.exe", "pwsh", "pwsh.exe"):
        lower = [word.casefold() for word in words]
        if "-executionpolicy" in lower or "-ep" in lower:
            raise PermissionError("AUTHOR_SCOPE_FORBIDS_EXECUTABLE: execution policy override")
        payload = ""
        for flag in ("-command", "-encodedcommand", "-file"):
            if flag in lower:
                index = lower.index(flag) + 1
                if index >= len(words): raise PermissionError("AUTHOR_TEST_ARGV_REQUIRED")
                payload = words[index]
                if flag == "-encodedcommand":
                    payload = base64.b64decode(payload, validate=True).decode("utf-16-le")
                if flag == "-file": payload = Path(payload).read_text("utf8")
                break
        if payload.startswith("# MAW_TEST_ONLY_RETAINED_FIXTURE_BODY\n"):
            lines = payload.splitlines()
            match = re.fullmatch(r"\$fixturePath='((?:[^']|'')*)';", lines[1])
            if match is None: raise PermissionError("AUTHOR_SCOPE_FORBIDS_EXECUTABLE: fixture loader path")
            path = Path(match[1].replace("''", "'"))
            raw = fixture_script_bytes(path)
            if payload != fixture_loader(path, raw):
                raise PermissionError("AUTHOR_SCOPE_FORBIDS_EXECUTABLE: changed fixture loader")
            payload = raw.decode('utf8')
        elif "[scriptblock]::Create" in payload:
            raise PermissionError("AUTHOR_SCOPE_FORBIDS_EXECUTABLE: unreviewed dynamic PowerShell")
        if not payload or re.search(r"(?i)Start-Process|Invoke-Expression|Process\]::Start|cmd\.exe|powershell\.exe|pwsh\.exe", payload):
            raise PermissionError("AUTHOR_SCOPE_FORBIDS_EXECUTABLE: unchecked nested PowerShell process")
        for operand in powershell_invoked_operands(payload):
            if any(word in Path(operand).name.casefold() for word in ("codex", "gemini", "pdflatex")):
                raise PermissionError("AUTHOR_SCOPE_FORBIDS_EXECUTABLE: nested prohibited PowerShell command")
        if "& $runner" in payload:
            if not all(token in payload for token in ("$runner='Invoke-AuthoringProbe'", "function Invoke-AuthoringProbe", "$python='Invoke-IntegrationProbe'", "function Invoke-IntegrationProbe")):
                raise PermissionError("AUTHOR_SCOPE_FORBIDS_EXECUTABLE: unmocked native dispatch")
    if name in ("python", "python.exe", "pythonw.exe") and "-c" in words:
        payload = words[words.index("-c") + 1]
        if re.search(r"(?i)codex|gemini|pdflatex|chrome|msedge|curl|gh\.exe", payload) and re.search(r"(?i)subprocess|Popen|CreateProcess|os\.system|os\.exec", payload):
            raise PermissionError("AUTHOR_SCOPE_FORBIDS_EXECUTABLE: nested prohibited Python command")
    if name in ("cmd", "cmd.exe"):
        for index, word in enumerate(words[:-1]):
            if word.casefold() in ("/c", "/k"):
                tail = words[index + 1:]
                author_command(tail[0] if len(tail) == 1 else tail, cwd=cwd, source_root=source_root)
                break
    if name in ("git", "git.exe"):
        if any(word in ("push", "ls-remote", "fetch", "pull", "clone") for word in words):
            if any(word.startswith(("https:", "http:", "ssh:")) or "github.com" in word for word in words):
                raise PermissionError("AUTHOR_OFFLINE_REMOTE_GIT_FORBIDDEN")
        directory = Path(cwd or os.getcwd()).resolve()
        if "-C" in words:
            directory = (directory / words[words.index("-C") + 1]).resolve()
        if source_root is not None:
            source = Path(source_root).resolve()
            if directory == source or source in directory.parents:
                if any(word in ("add", "commit", "push", "merge", "checkout", "switch", "reset", "worktree", "update-ref", "rebase", "config") for word in words):
                    raise PermissionError("AUTHOR_SOURCE_GIT_MUTATION_FORBIDDEN")
    return words


def powershell_fixture_command(driver):
    """Execute the exact retained fixture body as a native command.

    -File is subject to ambient script-file policy. Commands remain subject to
    native PowerShell/OS permissions. Set only this block's automatic path
    variables so source functions see the same fixture paths and bytes.
    """
    registered()
    assert lookup_mechanism(KIND, "POWERSHELL_NATIVE_FIXTURE_FILE_POLICY_PREVENTS_ASSERTIONS") == "EXACT_RETAINED_FIXTURE_BODY_AS_NATIVE_COMMAND_WITH_SAME_PATH_CONTEXT"
    driver = Path(driver)
    command = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", fixture_loader(driver, fixture_script_bytes(driver))]
    author_command(command)
    return command


def native_fixture_sha256_observation():
    """Read actual fixture bytes and path context without optional cmdlets."""
    registered()
    assert lookup_mechanism(
        KIND, "HOSTED_WINDOWS_POWERSHELL_GET_FILE_HASH_COMMAND_NOT_FOUND"
    ) == "TEST_ONLY_DOTNET_SHA256_LITERAL_PATH_WITHOUT_MODULE_AUTOLOAD"
    # Reuse the native .NET digest operation from the retained loader and
    # earlier hosted fixture repairs. Base64 paths avoid output codepage and
    # JSON cmdlet dependencies when module auto-loading is disabled.
    return (
        "$fixtureHasher=[Security.Cryptography.SHA256]::Create(); "
        "try {$fixtureDigest=[BitConverter]::ToString("
        "$fixtureHasher.ComputeHash([IO.File]::ReadAllBytes($PSCommandPath)))"
        ".Replace('-','')} finally {$fixtureHasher.Dispose()}; "
        "[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($PSScriptRoot)); "
        "[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($PSCommandPath)); "
        "$fixtureDigest"
    )


def fixture_script_bytes(driver):
    from selenium_pipeline.development_hp_qa_process_v1 import regular
    return regular(driver).read_bytes()


def fixture_loader(driver, raw):
    # Large retained fixture bodies exceed Windows' argv limit when base64
    # encoded. This fixed command checks bytes again in native PowerShell.
    quote = lambda value: "'" + str(value).replace("'", "''") + "'"
    prelude = "$PSScriptRoot=" + quote(driver.parent) + ";$PSCommandPath=" + quote(driver) + ";\n"
    return ("# MAW_TEST_ONLY_RETAINED_FIXTURE_BODY\n$fixturePath=" + quote(driver) + ";\n"
        "$fixtureHash='" + hashlib.sha256(raw).hexdigest() + "';\n"
        "$fixturePrelude='" + base64.b64encode(prelude.encode('utf8')).decode('ascii') + "';\n" + r'''
$ErrorActionPreference='Stop'
$fixtureRaw=[IO.File]::ReadAllBytes($fixturePath)
$fixtureSHA=[Security.Cryptography.SHA256]::Create()
try {$actual=[BitConverter]::ToString($fixtureSHA.ComputeHash($fixtureRaw)).Replace('-','').ToLowerInvariant()}
finally {$fixtureSHA.Dispose()}
if ($actual -cne $fixtureHash) {throw 'MAW fixture bytes changed before native execution'}
$fixtureText=[Text.Encoding]::UTF8.GetString($fixtureRaw)
$fixturePrefix=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($fixturePrelude))
& ([scriptblock]::Create($fixturePrefix+$fixtureText))
''')


@contextmanager
def author_process_scope(monkeypatch, *, source_root=None):
    """Author tests only; preserve genuine tests and report forbidden launches."""
    assert lookup_mechanism("windows_author_test_process_scope",
        "WINDOWS_AUDIT_NONE_EXECUTABLE_BYPASSED_AUTHOR_COMMAND_BLOCK") == "PRE_POPEN_ARGV_SCOPE_CHECK_BEFORE_NATIVE_CREATION"
    original = subprocess.Popen.__init__
    def guarded(instance, *args, **kwargs):
        command = args[0] if args else kwargs.get("args")
        author_command(command, executable=kwargs.get("executable"), cwd=kwargs.get("cwd"), source_root=source_root)
        kwargs["creationflags"] = kwargs.get("creationflags", 0) | subprocess.CREATE_NO_WINDOW
        return original(instance, *args, **kwargs)
    with monkeypatch.context() as scope:
        scope.setattr(subprocess.Popen, "__init__", guarded)
        yield


def contract_fixture_paths():
    """Complete current contract files for isolated tests; never grant authority."""
    from selenium_pipeline import development_universal_integration_contract_v1 as universal
    from selenium_pipeline.development_hp_protected_integration_v1 import POLICY_PATH
    assert lookup_mechanism(KIND, "LEGACY_CONTRACT_FIXTURE_MISSING_REQUIRED_L1_POLICY") == (
        "REGISTERED_SHARED_CONTRACT_FIXTURE_FILE_SET_WITH_REAL_POLICY_CHECK")
    return (universal.AGENT, universal.POLICY, universal.DOCUMENT, POLICY_PATH)
