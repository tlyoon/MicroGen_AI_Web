"""Reviewed Yoga6 DEV worker. The only outputs are local test evidence and patches."""

from __future__ import annotations

import ast
from datetime import datetime, timedelta, timezone
import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from zipfile import ZipFile

from .development_persistent_selenium_author_v1 import validate_source

MODEL = "gpt-6.2-sol"
EFFORT = "xhigh"
MODEL_PERIOD = 24 * 60 * 60
CODEX_VERSION = "codex-cli 0.172.0"
CODEX_PROVIDER = (
    'model_providers.yoga6_chatgpt={name="OpenAI", '
    'base_url="https://chatgpt.com/backend-api/codex", requires_openai_auth=true, '
    'request_max_retries=0, stream_max_retries=0, supports_websockets=false}'
)
ASSETS = Path("development_specs/yoga6_dev")
MAX_LOG = 2_000_000
ENV_KEYS = {
    "APPDATA", "COMSPEC", "HOMEDRIVE", "HOMEPATH", "LOCALAPPDATA",
    "NUMBER_OF_PROCESSORS", "PATH", "PATHEXT", "PROGRAMDATA", "PROGRAMFILES",
    "PROGRAMFILES(X86)", "SYSTEMDRIVE", "SYSTEMROOT", "TEMP", "TMP", "USERDOMAIN",
    "USERNAME", "USERPROFILE", "WINDIR",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def local_file(path, limit=MAX_LOG):
    require(path.is_file() and path.resolve() == path.absolute()
            and 0 < path.stat().st_size <= limit, f"Missing or unsafe file: {path.name}")
    return path.read_bytes()


def asset(root, spec):
    require(set(spec) == {"file", "sha256"}
            and re.fullmatch(r"[a-z0-9_.-]+", spec["file"])
            and spec["file"] not in {".", ".."}, "Unsafe DEV asset name")
    data = local_file(root / ASSETS / spec["file"])
    require(digest(data) == spec["sha256"], f"Changed DEV asset: {spec['file']}")
    return data


def clean_env():
    env = {k.upper(): v for k, v in os.environ.items() if k.upper() in ENV_KEYS}
    env.update(PYTHONUTF8="1", PYTHONNOUSERSITE="1", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
               GIT_TERMINAL_PROMPT="0", GIT_NO_REPLACE_OBJECTS="1",
               GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    return env


def windows_user_sid():
    system = Path(os.environ["SystemRoot"]) / "System32"
    output = subprocess.check_output(
        [str(system / "whoami.exe"), "/user", "/fo", "csv", "/nh"],
        env=clean_env(), stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=10)
    match = re.search(rb"\bS-1-(?:\d+-)+\d+\b", output)
    require(match, "Could not identify the current Windows process token")
    return match[0].decode("ascii")


def windows_profile(sid):
    import winreg

    key = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList" + "\\" + sid
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as profile:
            path, _ = winreg.QueryValueEx(profile, "ProfileImagePath")
    except FileNotFoundError as exc:
        raise ValueError("No registered Windows profile for this process SID") from exc
    return Path(os.path.expandvars(path))


def codex_profile(sid, *, pinned_home=None):
    profile = windows_profile(sid)
    require(profile.is_absolute() and profile.is_dir() and profile.resolve() == profile,
            "Windows token profile is missing, inaccessible or redirected")
    home = Path(pinned_home or os.environ.get("CODEX_HOME") or profile / ".codex")
    require(home.is_absolute() and profile in home.parents and home.is_dir()
            and home.resolve() == home, "Codex home must exist under the Windows token profile")
    return profile, home


def codex_env(identity):
    sid = windows_user_sid()
    require(sid == identity["owner_sid"], "Codex Windows process SID differs from the manifest owner")
    profile, home = codex_profile(sid, pinned_home=identity["home"])
    require(str(profile) == identity["profile"], "Windows token profile changed since prepare")
    env = clean_env()
    env.update(HOME=str(profile), USERPROFILE=str(profile), HOMEDRIVE=profile.drive,
               HOMEPATH=str(profile)[len(profile.drive):], CODEX_HOME=str(home),
               APPDATA=str(profile / "AppData" / "Roaming"),
               LOCALAPPDATA=str(profile / "AppData" / "Local"))
    return env


def git(root, *args, timeout=30):
    return subprocess.check_output(
        ["git", "-c", f"safe.directory={root.as_posix()}", "-C", str(root), *args],
        env=clean_env(), stderr=subprocess.PIPE, timeout=timeout)


def capture(command, where, output, stem, *, timeout, prompt=None, env=None):
    stdout, stderr = [output / (stem + ext) for ext in (".stdout", ".stderr")]
    with stdout.open("xb") as out, stderr.open("xb") as err:
        try:
            proc = subprocess.run(command, cwd=where, env=clean_env() if env is None else env,
                                  input=prompt, stdin=subprocess.DEVNULL if prompt is None else None,
                                  stdout=out, stderr=err, timeout=timeout)
            exit_code = proc.returncode
        except subprocess.TimeoutExpired:
            exit_code = None
        out.flush()
        err.flush()
        os.fsync(out.fileno())
        os.fsync(err.fileno())
    evidence = {"exit_code": exit_code, "timed_out": exit_code is None}
    outputs = []
    for path in (stdout, stderr):
        with path.open("rb") as stream:
            evidence[path.suffix[1:] + "_sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
            stream.seek(0)
            outputs.append(stream.read(MAX_LOG + 1).decode("utf8", errors="replace"))
    evidence["oversized_output"] = any(path.stat().st_size > MAX_LOG for path in (stdout, stderr))
    return evidence, *outputs


QUOTA_TEXT = re.compile(r"(?:usage limit|usage_limit_reached|rate limit|rate_limit_exceeded)", re.I)


def retry_epoch(messages, now):
    """Honor machine retry hints and dated, local-time provider retry messages."""
    malaysia = timezone(timedelta(hours=8))
    local = datetime.fromtimestamp(now, malaysia)
    candidates = []
    for message in messages:
        for raw in re.findall(r"\b20\d\d-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d)?(?:Z|[+-]\d\d:\d\d)?", message):
            try:
                stamp = datetime.fromisoformat(raw.replace("Z", "+00:00"))
                candidates.append((stamp if stamp.tzinfo else stamp.replace(tzinfo=malaysia)).timestamp())
            except ValueError:
                continue
        duration = re.search(r"(?:retry|try again) in\s+(\d{1,5})\s*(second|minute|hour|day)", message, re.I)
        if duration:
            units = {"second": 1, "minute": 60, "hour": 3600, "day": 86400}
            candidates.append(now + int(duration[1]) * units[duration[2].lower()])
        wall_time = re.search(r"try again at\s+(\d{1,2}:\d{2})\s*([AP]M)?", message, re.I)
        if wall_time:
            try:
                fmt = "%I:%M%p" if wall_time[2] else "%H:%M"
                hour = datetime.strptime(wall_time[1] + (wall_time[2] or ""), fmt)
                stamp = local.replace(hour=hour.hour, minute=hour.minute, second=0, microsecond=0)
                candidates.append((stamp if stamp >= local else stamp + timedelta(days=1)).timestamp())
            except ValueError:
                continue
    return int(max([now + 15 * 60, *candidates])) if candidates else now + MODEL_PERIOD


def model_result(stdout, stderr, exit_code, now):
    evidence = {"session_id": None, "reported_token_usage": [], "cost": None,
                "provider_request_count": None}
    messages, final = [], []
    retry_hints = []
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if type(event) is not dict:
            continue
        kind = event.get("type")
        if kind == "thread.started":
            evidence["session_id"] = event.get("thread_id")
        elif kind == "turn.completed" and type(event.get("usage")) is dict:
            evidence["reported_token_usage"].append(event["usage"])
        elif kind in {"error", "turn.failed"}:
            err = event if kind == "error" else event.get("error", {})
            if type(err) is dict:
                detail = str(err.get("message", "")) + " " + str(err.get("code", ""))
                if QUOTA_TEXT.search(detail):
                    messages.append(detail)
                    reset = err.get("resets_at")
                    after = err.get("retry_after")
                    if type(reset) is int and now < reset <= now + 31 * MODEL_PERIOD:
                        retry_hints.append(reset)
                    if type(after) is int and 0 <= after <= 31 * MODEL_PERIOD:
                        retry_hints.append(now + after)
        elif kind == "item.completed" and type(event.get("item")) is dict:
            if event["item"].get("type") == "agent_message":
                final.append(event["item"].get("text"))
    if exit_code not in (0, None):
        # Only consider explicit local CLI error lines, never model messages.
        messages += [line for line in stderr.splitlines()
                     if line.startswith("ERROR: ") and QUOTA_TEXT.search(line)]
        if messages:
            evidence["provider_retry_after"] = max([retry_epoch(messages, now), *retry_hints])
    return evidence, final[-1] if final else None


def codex_args(binary, *args):
    return [str(binary), "--no-daemon", *args]


def probe_codex(binary, room, env, auth_store):
    def run(*args):
        return subprocess.run(codex_args(binary, *args), cwd=room, env=env,
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=15)

    version = run("--version")
    require(version.returncode == 0 and version.stdout.strip() == CODEX_VERSION.encode("ascii")
            and not version.stderr.strip(), "Native Codex version or home bootstrap failed")
    login = run("-c", f'cli_auth_credentials_store="{auth_store}"', "login", "status")
    lines = set(login.stdout.splitlines() + login.stderr.splitlines())
    if login.returncode == 0 and b"Logged in using ChatGPT" in lines:
        status = "CHATGPT_AUTHENTICATED"
    elif login.returncode == 1 and b"Not logged in" in lines:
        status = "Not logged in"
    else:
        status = "Native login status failed or reported a different auth mode"
    return {"version": CODEX_VERSION, "status": status, "exit_code": login.returncode,
            "stdin_closed": True, "stdout_sha256": digest(login.stdout),
            "stderr_sha256": digest(login.stderr)}


def write_model_catalog(binary, room):
    # The bundled GPT-6.2 Sol entry enables model-specific tools. Keep its
    # request and reasoning metadata and remove the extra tool declarations.
    empty_home = room / "bundled-catalog-home"
    empty_home.mkdir()
    bundled = subprocess.check_output(codex_args(binary, "debug", "models", "--bundled"),
                                      cwd=room, env={**clean_env(), "CODEX_HOME": str(empty_home)},
                                      stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=15)
    require(len(bundled) <= MAX_LOG, "Bundled model catalog exceeds reviewed bound")
    matches = [model for model in json.loads(bundled)["models"] if model["slug"] == MODEL]
    require(len(matches) == 1 and matches[0]["tool_mode"] == "code_mode_only",
            "Bundled model entry differs from the reviewed Codex build")
    path = room / "model-catalog.json"
    model = dict(matches[0], tool_mode="direct", apply_patch_tool_type=None,
                 experimental_supported_tools=[])
    path.write_text(json.dumps({"models": [model]}), "utf8")
    return path


def model_command(binary, schema, auth_store, catalog_path):
    return codex_args(
        binary, "-a", "never", "exec", "--ignore-user-config", "--ignore-rules",
        "--strict-config", "--ephemeral", "--skip-git-repo-check", "--sandbox", "read-only",
        "--json", "--disable", "shell_tool", "--disable", "unified_exec", "--disable", "plugins",
        "--disable", "hooks", "--disable", "browser_use", "--disable", "computer_use",
        "--disable", "code_mode_host", "--disable", "sleep_tool",
        "--disable", "image_generation", "--disable", "view_image", "--disable", "goals",
        "--disable", "fast_mode",
        "-c", 'forced_login_method="chatgpt"', "-c", f'cli_auth_credentials_store="{auth_store}"',
        "-c", 'model_provider="yoga6_chatgpt"', "-c", CODEX_PROVIDER,
        "-c", 'chatgpt_base_url="https://chatgpt.com/backend-api/"',
        "-c", 'web_search="disabled"', "-c", 'mcp_servers={}', "-c", 'agents.enabled=false',
        "-c", 'tools.update_plan.enabled=false', "-c", 'tools.experimental_request_user_input.enabled=false',
        "-c", 'memories.use_memories=false',
        "-c", 'memories.generate_memories=false', "-c", 'model_post_turn_compact_threshold_percent=0',
        "-c", 'project_doc_max_bytes=0', "-c", f'model_reasoning_effort="{EFFORT}"',
        "-c", f"model_catalog_json={json.dumps(catalog_path.as_posix())}",
        "-m", MODEL, "--output-schema", str(schema), "-")


def author(identity, root, task, target, test_data, attempt, report, mark_launch):
    room = attempt / "codex"
    room.mkdir()
    binary = Path(identity["path"])
    env = codex_env(identity)
    auth_store = identity["auth_store"]
    report["login"] = probe_codex(binary, room, env, auth_store)
    if report["login"]["status"] != "CHATGPT_AUTHENTICATED":
        return "CHATGPT_AUTH_UNAVAILABLE"
    schema = room / "response.json"
    schema.write_text(json.dumps({"type": "object", "properties": {"source": {"type": "string"}},
                                  "required": ["source"], "additionalProperties": False}), "utf8")
    original = target.read_bytes()
    task_text = asset(root, task["input"]).decode("utf8")
    prompt = (
        f"Finite local DEV job {task['id']}. Reply with JSON containing the full Python module in source. "
        "Use the supplied code and acceptance test. Do not use tools, external files, browser, "
        "external APIs, publication or Git. An engineering change cannot approve academic evidence.\n\n"
        f"Reviewed task:\n{task_text}\nOriginal source:\n{original.decode('utf8')}"
        f"\nIndependent test:\n{test_data.decode('utf8')}"
    ).encode("utf8")
    require(len(prompt) <= 22000, "Codex prompt exceeds reviewed bound")
    catalog_path = write_model_catalog(binary, room)
    report["model_catalog_sha256"] = digest(local_file(catalog_path))
    mark_launch(digest(prompt))
    result, stdout, stderr = capture(model_command(binary, schema, auth_store, catalog_path), room,
                                     attempt, "codex", timeout=150, prompt=prompt, env=env)
    result.update(model_result(stdout, stderr, result["exit_code"],
                               int(datetime.now(timezone.utc).timestamp()))[0])
    report["codex"] = result
    if result["oversized_output"]:
        return "CODEX_OUTPUT_TOO_LARGE"
    if result["timed_out"]:
        return "CODEX_TIMEOUT_UNCERTAIN"
    if "provider_retry_after" in result:
        return "CODEX_USAGE_LIMIT"
    if result["exit_code"] != 0:
        return "CODEX_EXIT_UNCERTAIN"
    # Consume only the structured response. This worker never runs model shell
    # commands or applies an arbitrary patch extracted from a reply.
    _, final = model_result(stdout, stderr, 0, 0)
    require(final and result["session_id"], "Missing structured Codex source or session ID")
    value = json.loads(final)
    require(type(value) is dict and set(value) == {"source"}
            and type(value["source"]) is str, "Invalid Codex response schema")
    proposed = value["source"].replace("\r\n", "\n").rstrip("\n") + "\n"
    validate_source(proposed)
    old, new = ast.parse(original), ast.parse(proposed)
    require(len(old.body) == len(new.body) == 2 and isinstance(new.body[1], ast.FunctionDef)
            and ast.dump(old.body[0]) == ast.dump(new.body[0])
            and old.body[1].name == new.body[1].name
            and ast.dump(old.body[1].args) == ast.dump(new.body[1].args),
            "Codex changed module structure or existing function signature")
    if ast.dump(old) == ast.dump(new):
        return "NO_SOURCE_PROGRESS"
    target.write_bytes(proposed.encode("utf8"))
    return None


def extract_source(root, base, attempt):
    source = attempt / "source"
    source.mkdir()
    archive = attempt / "source.zip"
    archive.write_bytes(git(root, "archive", "--format=zip", base))
    with ZipFile(archive) as snapshot:
        require(len(snapshot.infolist()) < 3000 and
                sum(i.file_size for i in snapshot.infolist()) < 100_000_000,
                "DEV source snapshot exceeds reviewed bound")
        snapshot.extractall(source)
    return source


def apply_reviewed_patch(source, target_name, patch_path):
    stats = git(source, "apply", "--numstat", "-z", str(patch_path))
    require(stats.endswith(b"\t" + target_name.encode() + b"\0")
            and stats.count(b"\0") == 1, "Patch exceeds the reviewed target")
    git(source, "apply", "--check", str(patch_path))
    git(source, "apply", str(patch_path))


def evaluate(root, task, base, attempt, codex, report, mark_launch):
    source = extract_source(root, base, attempt)
    target_name = task["target"]
    target = source / target_name
    original = local_file(target)
    require(original == git(root, "show", f"{base}:{target_name}"),
            "Candidate source differs from pinned Git object")
    independent_test = asset(root, task["test"])
    test_path = source / "tests/test_yoga6_dev_contract.py"
    with test_path.open("xb") as out:
        out.write(independent_test)
    report.update(before_sha256=digest(original), test_sha256=digest(independent_test),
                  source_blob=git(root, "rev-parse", f"{base}:{target_name}").decode().strip())

    test_command = [sys.executable, "-m", "pytest", "-q", "-o", "addopts=",
                    "-p", "no:cacheprovider", "tests/test_yoga6_dev_contract.py"]
    baseline, output, _ = capture(
        [*test_command, "--basetemp", str(attempt / "red")],
        source, attempt, "baseline", timeout=45)
    report["baseline_test"] = baseline
    if (baseline["exit_code"] != 1
            or "FAILED tests/test_yoga6_dev_contract.py::" not in output
            or "AssertionError" not in output):
        return "BASELINE_DEFECT_NOT_REPRODUCED"

    if task["lane"] == "offline_patch":
        patch = asset(root, task["input"])
        patch_path = attempt / "reviewed.diff"
        patch_path.write_bytes(patch)
        apply_reviewed_patch(source, target_name, patch_path)
    else:
        failure = author(codex, root, task, target, independent_test, attempt, report,
                         mark_launch)
        if failure:
            return failure
    changed = local_file(target)
    if original == changed:
        return "NO_SOURCE_PROGRESS"
    delta = "".join(difflib.unified_diff(original.decode("utf8").splitlines(True),
                    changed.decode("utf8").splitlines(True),
                    "a/" + target_name, "b/" + target_name)).encode("utf8")
    (attempt / "candidate.diff").write_bytes(delta)
    report.update(after_sha256=digest(changed), diff_sha256=digest(delta))

    result, stdout, _ = capture(
        [*test_command, *task["regressions"], "--basetemp", str(attempt / "green")],
        source, attempt, "tests", timeout=65)
    counts = re.search(r"(?m)^(\d+) passed(?:, (\d+) skipped)? in ", stdout)
    result.update(passed=int(counts[1]) if counts else 0,
                  skipped=int(counts[2] or 0) if counts else 0)
    report["tests"] = result
    if result["exit_code"] != 0 or result["passed"] < 2:
        return "CANDIDATE_REGRESSION_FAILED"
    require(local_file(target) == changed and local_file(test_path) == independent_test,
            "Source or acceptance test mutated during verification")
    return None
