"""Read and validate an external bounded MAW maintenance grant.

Source authors never issue a grant or attest to review. All service reads must
come from the protected native adapter. No local approval file is accepted.
"""
import ast
from datetime import datetime, timezone
from difflib import SequenceMatcher
import json
import re

from .development_five_gates_v1 import require
from .development_hp_qa_process_v1 import encode, sha
from . import development_hp_protected_integration_v1 as l1

ISSUE = 775
MARKER = "MAW_STANDING_MAINTENANCE_V1"
OWNER = 42529757
POLICY = "e595a7d3691595a016e3f7f4ab2945d2262b6b42750b66410b554059a2579f22"
MACHINE_POLICY = "8ac7017ce13606453709e9b60fabb529379a709365a8bbbf082c36131b5cb5c4"
KIND = "maw_authorization_lifecycle"
SIGNATURE = "MAW_STANDING_MAINTENANCE_NOT_PROVISIONED"
MECHANISM = "EXTERNAL_BOUNDED_MAINTENANCE_GRANT_AND_INDEPENDENT_READBACK"
OPERATIONS = ("SOURCE_ACCEPT_AND_PUBLISH", "PROTECTED_MERGE")
EXCLUDED = ("auth", "owner", "guard", "review", "contract", "policy", "credential",
            "secret", "sign", "provider", "codex", "academic", "paid", "workflow",
            "permission", "pin", "enrollment", "publication", "scheduler",
            "integration", "registry", "native", "bootstrap", "verif", "security",
            "process", "quota", "token", "claim", "admission", "controller")


def allowed_path(path):
    return (type(path) is str and re.fullmatch(r"tests/test_[A-Za-z0-9_]+\.py", path)
            and not any(word in path.casefold() for word in EXCLUDED))


def delta(*, entries, original, paths, old_bytes, new_bytes):
    """Compute real line count and path inventory from pinned raw blobs."""
    actual = sorted(n for n in set(original) | set(entries) if original.get(n) !=
                    (None if n not in entries else (entries[n]["mode"], entries[n]["blob"])))
    require(actual == paths and 1 <= len(actual) <= 8, "MAW_STANDING_DIFF_INVENTORY")
    require(all(allowed_path(n) for n in actual), "MAW_STANDING_SENSITIVE_OR_NON_TEST_PATH")
    count = 0
    for n in actual:
        require(n in original and n in entries and original[n][0] == entries[n]["mode"] == "100644",
                "MAW_STANDING_NO_ADD_DELETE_MODE_OR_RENAME")
        before, after = old_bytes(n), new_bytes(n)
        require(len(before) <= 1000000 and len(after) <= 1000000 and b"\0" not in before + after,
                "MAW_STANDING_TEXT_LIMIT")
        require(l1.git_oid("blob", before) == original[n][1] and
                l1.git_oid("blob", after) == entries[n]["blob"] and sha(after) == entries[n]["sha256"],
                "MAW_STANDING_RAW_BLOB_MISMATCH")
        first, second = before.decode("utf8").splitlines(keepends=True), after.decode("utf8").splitlines(keepends=True)
        for tag, i, j, k, m in SequenceMatcher(None, first, second, autojunk=True).get_opcodes():
            if tag != "equal":
                count += j-i + m-k
        require(count <= 400, "MAW_STANDING_CHANGED_LINE_LIMIT")
    require(count > 0, "MAW_STANDING_EMPTY_DELTA")
    return actual, count


def append_only_test_review(paths, old_bytes, new_bytes):
    """Conservative machine reviewer: original AST is an unchanged prefix."""
    checked = []
    for name in paths:
        before, after = old_bytes(name), new_bytes(name)
        a, b = ast.parse(before), ast.parse(after)
        dump = lambda node: ast.dump(node, include_attributes=False)
        require(len(b.body) > len(a.body) and
                [dump(n) for n in a.body] == [dump(n) for n in b.body[:len(a.body)]],
                "MAW_MACHINE_REVIEW_EXISTING_TEST_CHANGED")
        existing = {n.name for n in a.body if isinstance(n, (ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef))}
        for node in b.body[len(a.body):]:
            require(isinstance(node, ast.FunctionDef) and node.name.startswith("test_")
                    and node.name not in existing and not node.decorator_list
                    and not node.args.defaults and not any(node.args.kw_defaults)
                    and node.returns is None and all(x.annotation is None for x in
                          node.args.posonlyargs + node.args.args + node.args.kwonlyargs)
                    and node.args.vararg is None and node.args.kwarg is None
                    and any(isinstance(n, ast.Assert) for n in ast.walk(node)),
                    "MAW_MACHINE_REVIEW_NEW_TEST_SCHEMA")
            existing.add(node.name)
            for item in ast.walk(node):
                require(not isinstance(item, (ast.Import, ast.ImportFrom, ast.Global, ast.Nonlocal,
                    ast.Delete, ast.With, ast.AsyncWith, ast.Lambda, ast.ClassDef)) and
                    not (isinstance(item, ast.Name) and item.id in
                         {"eval", "exec", "compile", "open", "__import__", "globals", "locals", "getattr",
                          "setattr", "delattr", "os", "sys", "subprocess", "socket", "requests", "ctypes",
                          "builtins", "monkeypatch"}) and
                    not (isinstance(item, ast.Attribute) and
                         (item.attr.startswith("_") or item.attr in {"skip", "xfail", "write", "write_text",
                            "write_bytes", "unlink", "rmdir", "mkdir", "remove", "run", "Popen", "system", "patch"})),
                    "MAW_MACHINE_REVIEW_UNSAFE_TEST_ADDITION")
        checked.append(dict(path=name, old_sha256=sha(before), new_sha256=sha(after)))
    return checked


def seconds(value):
    require(type(value) is str and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", value),
            "MAW_STANDING_UTC")
    return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())


def parse(body):
    def unique(pairs):
        out = {}
        for k, v in pairs:
            require(k not in out, "MAW_STANDING_DUPLICATE_FIELD")
            out[k] = v
        return out
    return json.loads(body, object_pairs_hook=unique,
                      parse_constant=lambda _: require(False, "MAW_STANDING_NONFINITE"))


def verify(*, comments, direct, permission, repository, actor, anchor, now,
           operation, operand_sha256, paths, changed_lines, protected_sha256, machine_review=None):
    """Validate fresh service evidence; return stable proof for intent rechecks."""
    require(operation in OPERATIONS and type(now) is int and
            re.fullmatch(r"[a-f0-9]{64}", operand_sha256) and
            re.fullmatch(r"[a-f0-9]{64}", protected_sha256), "MAW_STANDING_OPERAND")
    require(repository["full_name"] == l1.REPO and repository["owner"]["id"] == OWNER
            and repository["owner"]["login"] == "tlyoon" and repository["owner"]["type"] == "User"
            and actor["id"] == OWNER and actor["login"] == "tlyoon" and actor["type"] == "User",
            "MAW_STANDING_AUTHENTIC_OWNER_REQUIRED")
    url = f"https://api.github.com/repos/{l1.REPO}/issues/{ISSUE}"
    require(anchor["number"] == ISSUE and anchor["url"] == url and anchor["node_id"],
            "MAW_STANDING_ORIGINAL_ANCHOR")
    require(type(comments) is list and len(comments) <= 1000 and
            len({v["id"] for v in comments}) == len(comments), "MAW_STANDING_DISCUSSION_INCOMPLETE")
    records = []
    for c in comments:
        body = c["body"].replace("\r\n", "\n")
        if not body.startswith(MARKER + "\n"): continue
        require(type(c["id"]) is int and c["id"] > 0 and c["issue_url"] == url
                and c["html_url"] == f"https://github.com/{l1.REPO}/issues/{ISSUE}#issuecomment-{c['id']}"
                and len(body.encode()) <= 8192 and direct(c["id"]) == c,
                "MAW_STANDING_ORIGINAL_COMMENT_CHANGED")
        require(c["created_at"] == c["updated_at"] and seconds(c["created_at"]) <= now,
                "MAW_STANDING_EDITED_OR_FUTURE")
        item = parse(body.split("\n", 1)[1])
        require(type(item) is dict and item.get("repository") == l1.REPO and
                re.fullmatch(r"[a-f0-9]{64}", item.get("grant_id", "")), "MAW_STANDING_RECORD_SCHEMA")
        records.append((c, item))
    grants = []
    for c, v in records:
        if c["user"]["id"] != OWNER or v.get("decision") != "GRANT": continue
        require(c["user"]["login"] == "tlyoon" and c["user"]["type"] == "User"
                and set(v) == set("decision repository grant_id policy_sha256 protected_sha256 allowed_paths max_files max_changed_lines expires".split()),
                "MAW_STANDING_GRANT_SCHEMA")
        issued, expires = seconds(c["created_at"]), seconds(v["expires"])
        require(issued < expires <= issued + 30*86400, "MAW_STANDING_GRANT_LIFETIME")
        if now >= expires: continue
        if any(r["user"]["id"] == OWNER and x.get("decision") == "REVOKE" and x["grant_id"] == v["grant_id"] for r, x in records):
            continue
        require(v["policy_sha256"] in (POLICY, MACHINE_POLICY) and v["protected_sha256"] == protected_sha256,
                "MAW_STANDING_POLICY_OR_EXECUTOR_CHANGED")
        allowed = v["allowed_paths"]
        require(type(allowed) is list and 1 <= len(allowed) <= 128 and len(allowed) == len(set(allowed))
                and all(allowed_path(n) for n in allowed) and type(v["max_files"]) is int
                and type(v["max_changed_lines"]) is int and 1 <= v["max_files"] <= 8
                and 1 <= v["max_changed_lines"] <= 400, "MAW_STANDING_SCOPE_LIMIT")
        grants.append((c, v, expires))
    require(len(grants) == 1, SIGNATURE if not grants else "MAW_STANDING_AMBIGUOUS_GRANT")
    c, v, expires = grants[0]
    require(1 <= len(paths) == len(set(paths)) <= v["max_files"] and set(paths) <= set(v["allowed_paths"])
            and 0 < changed_lines <= v["max_changed_lines"], "MAW_STANDING_SCOPE_MISMATCH")
    pin = sha(encode(c))
    if v["policy_sha256"] == MACHINE_POLICY:
        require(type(machine_review) is dict and machine_review.get("status") == "VERIFIED_NATIVE_TECHNICAL_REVIEW"
                and machine_review.get("checked_paths") == paths and
                re.fullmatch(r"[a-f0-9]{64}", machine_review.get("qa_sha256", "")) and
                re.fullmatch(r"[a-f0-9]{64}", machine_review.get("diff_review_sha256", "")) and
                (operation != "PROTECTED_MERGE" or re.fullmatch(r"[a-f0-9]{64}", machine_review.get("ci_sha256", ""))),
                "MAW_MACHINE_REVIEW_ORIGINAL_EVIDENCE_REQUIRED")
        return dict(state="VERIFIED", reason="OWNER_DELEGATED_INDEPENDENT_MACHINE_REVIEW",
                    route="OWNER_BOUNDED_MACHINE_REVIEW", operation=operation, operand_sha256=operand_sha256,
                    owner_comment_id=c["id"], original_sha256=pin, grant_id=v["grant_id"], expires=expires,
                    independent_peer_review=False, machine_review=machine_review,
                    changed_paths=paths, changed_lines=changed_lines)
    endorsements = []
    for r, x in records:
        if x["grant_id"] != v["grant_id"] or x.get("decision") != "REVIEW": continue
        require(set(x) == set("decision repository grant_id owner_comment_sha256".split()),
                "MAW_STANDING_REVIEW_SCHEMA")
        u = r["user"]
        if (u["id"] != OWNER and u["type"] == "User" and x["owner_comment_sha256"] == pin
                and seconds(r["created_at"]) >= seconds(c["created_at"])
                and permission(u["login"]) in ("write", "maintain", "admin")):
            endorsements.append(r)
    require(len(endorsements) == 1, "MAW_STANDING_INDEPENDENT_GRANT_REVIEW_REQUIRED")
    review = endorsements[0]
    return dict(state="VERIFIED", reason="ORIGINAL_EXTERNAL_BOUNDED_MAINTENANCE_GRANT",
                route="OWNER_BOUNDED_MAINTENANCE", operation=operation,
                operand_sha256=operand_sha256, owner_comment_id=c["id"], original_sha256=pin,
                review_comment_id=review["id"], review_sha256=sha(encode(review)),
                grant_id=v["grant_id"], expires=expires, independent_peer_review=False,
                changed_paths=paths, changed_lines=changed_lines)
