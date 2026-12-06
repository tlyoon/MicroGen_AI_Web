"""Fail-closed AST review for the three SHA-pinned G3 test-only Codex successors.

Never execute generated code during review. No new model sends, academic acceptance
or student publication can be authorized here. Runtime pytest comes *after* review.
"""
from __future__ import annotations

import ast
import hashlib
import re

from .development_five_gates_v1 import ContinuityHold, require

PROFILES = {
    "codex-b05350335fcec159d32e9997c050ed5717f26c98d1784157": (
        "selenium_pipeline/g3_caption_latex_inventory_v1.py",
        "tests/test_g3_caption_latex_inventory_v1.py",
        "tests/test_g3_caption_latex_case_drift_v1.py",
        "compare_g3_caption_latex_inventory",
        "97527c07fa1de1f0d55126fbbd5c565f5284829f6fbc05770774e93bdb405316",
        "fdfd401c4a53db564cd12a3893792b62390cfc1d372546b0c2acc42888dda6d9",
        frozenset(("technical_caption_latex_match", "missing_ids", "unexpected_ids", "invalid_input",
                   "independent_scientific_acceptance", "independent_visual_semantic_acceptance",
                   "student_publication_authorized")),
    ),
    "codex-53393a3bd6ed5fba6bdb39457ec86fd18c5770df99d4b777": (
        "selenium_pipeline/g3_wav_slide_alignment_v1.py",
        "tests/test_g3_wav_slide_alignment_v1.py",
        "tests/test_g3_wav_slide_tail_regression_v1.py",
        "compare_g3_wav_slide_alignment",
        "41aebc60075688d1e45fb7a3f7ae9bccb7795ac9b4534026d665cde07974951e",
        "4970f8472478ba423a8152580c10bf2da3b7ca9556e4d3784d3a146c910cbf39",
        frozenset(("technical_wav_slide_match", "mismatched_positions", "invalid_input",
                   "independent_acoustic_acceptance", "independent_scientific_acceptance",
                   "student_publication_authorized")),
    ),
    "codex-25c28c4dd9949fd41e45c00cc1abe163b726372f8a992444": (
        "selenium_pipeline/g3_mp4_page_alignment_v1.py",
        "tests/test_g3_mp4_page_alignment_v1.py",
        "tests/test_g3_mp4_page_order_regression_v1.py",
        "compare_g3_mp4_page_alignment",
        "c3ee938054fd33d893d948fda63952a18e2e6e8c1ab12d7b67d39095429489ff",
        "32945975128c161842746c115b8dd55cdc802409b337ea7c394a4dfa7c2fad16",
        frozenset(("technical_mp4_page_match", "mismatched_positions", "invalid_input",
                   "independent_video_acceptance", "independent_scientific_acceptance",
                   "student_publication_authorized")),
    ),
}
PROTECTED_FLAGS = frozenset(("student_publication_authorized", "independent_scientific_acceptance",
                            "independent_visual_semantic_acceptance", "independent_video_acceptance",
                            "independent_acoustic_acceptance"))
SAFE_ID = re.compile(r"[A-Za-z0-9]+(?:[._-][A-Za-z0-9]+)*\Z")


def approved_profile(task):
    """Exact job identity and source/test pins, not just a suggestive filename."""
    p = PROFILES.get(task.get("id")) if type(task) is dict else None
    if p is None:
        return None
    source, baseline, target, _, source_sha, baseline_sha, _ = p
    require(task.get("source") == source and task.get("test") == baseline
            and task.get("target") == target
            and task.get("source_sha256") == source_sha
            and task.get("test_sha256") == baseline_sha,
            "POSTWORKER_REVIEWED_PROFILE_PIN_MISMATCH")
    return p


def _literal(node):
    """Allow only finite JSON-like values; no Python evaluation or calls."""
    try:
        value = ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError) as exc:
        raise ContinuityHold("POSTWORKER_NONLITERAL_G3_TEST_VALUE") from exc

    def safe(x, depth=0):
        if depth > 4:
            return False
        if type(x) is str:
            return len(x) <= 100 and bool(SAFE_ID.fullmatch(x))
        if type(x) is int:
            return -10000 <= x <= 10000
        if type(x) is bool:
            return True
        if type(x) in (list, tuple, set):
            return len(x) <= 35 and all(safe(v, depth + 1) for v in x)
        return False

    require(safe(value), "POSTWORKER_G3_TEST_LITERAL_UNSAFE")
    return value


def _call_path(node, names):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _call_path(node.value, names)
        require(base in names and node.attr in {"mark", "parametrize", "param"},
                "POSTWORKER_G3_UNTRUSTED_ATTRIBUTE")
        return base + "." + node.attr
    raise ContinuityHold("POSTWORKER_G3_UNTRUSTED_CALLABLE")


def _params(decorator):
    require(isinstance(decorator, ast.Call)
            and _call_path(decorator.func, {"pytest", "pytest.mark"}) == "pytest.mark.parametrize"
            and len(decorator.args) == 2 and not decorator.keywords,
            "POSTWORKER_G3_UNTRUSTED_DECORATOR")
    args = _literal(decorator.args[0])
    if type(args) is str:
        args = (args,)
    require(type(args) in (list, tuple) and 1 <= len(args) <= 3
            and all(type(x) is str and x.isidentifier() and not x.startswith("_") for x in args)
            and len(set(args)) == len(args), "POSTWORKER_G3_PARAM_NAMES_INVALID")
    rows = decorator.args[1]
    require(isinstance(rows, (ast.List, ast.Tuple)) and 1 <= len(rows.elts) <= 10,
            "POSTWORKER_G3_PARAM_VALUES_INVALID")
    for item in rows.elts:
        if isinstance(item, ast.Call):
            require(_call_path(item.func, {"pytest"}) == "pytest.param"
                    and len(item.args) == len(args)
                    and len(item.keywords) <= 1
                    and all(k.arg == "id" for k in item.keywords),
                    "POSTWORKER_G3_UNTRUSTED_PARAM")
            for arg in item.args:
                _literal(arg)
            for kw in item.keywords:
                require(type(_literal(kw.value)) is str, "POSTWORKER_G3_PARAM_ID_INVALID")
        else:
            values = _literal(item)
            require((len(args) == 1 or (type(values) in (list, tuple)
                     and len(values) == len(args))), "POSTWORKER_G3_PARAM_ROW_SHAPE")
    return tuple(args)


def _assertion(node, fields):
    require(isinstance(node, ast.Assert) and node.msg is None
            and isinstance(node.test, ast.Compare) and len(node.test.ops) == 1
            and type(node.test.ops[0]) in (ast.Is, ast.Eq)
            and len(node.test.comparators) == 1,
            "POSTWORKER_G3_TEST_ASSERTION_SHAPE")
    left = node.test.left
    right = node.test.comparators[0]
    if isinstance(left, ast.Call):
        require(isinstance(left.func, ast.Name) and len(left.args) == 1
                and not left.keywords and isinstance(left.args[0], ast.Name)
                and left.args[0].id == "result", "POSTWORKER_G3_UNTRUSTED_BUILTIN")
        if left.func.id == "type":
            require(isinstance(right, ast.Name) and right.id == "dict"
                    and isinstance(node.test.ops[0], ast.Is),
                    "POSTWORKER_G3_RESULT_TYPE_ASSERT_INVALID")
            return None
        if left.func.id == "set":
            require(type(_literal(right)) is set and _literal(right) == fields,
                    "POSTWORKER_G3_RESULT_SCHEMA_ASSERT_INVALID")
            return "schema"
        raise ContinuityHold("POSTWORKER_G3_UNTRUSTED_BUILTIN")
    require(isinstance(left, ast.Subscript) and isinstance(left.value, ast.Name)
            and left.value.id == "result" and isinstance(left.slice, ast.Constant)
            and type(left.slice.value) is str and left.slice.value in fields,
            "POSTWORKER_G3_UNTRUSTED_ASSERTION_SUBJECT")
    field = left.slice.value
    value = _literal(right)
    require(type(value) in (bool, list) and (type(value) is bool
            or all(type(v) is int or type(v) is str for v in value)),
            "POSTWORKER_G3_ASSERTION_VALUE_UNSAFE")
    if field in PROTECTED_FLAGS:
        require(value is False, "POSTWORKER_G3_PROTECTED_FLAG_NOT_FALSE")
    return field if (field not in PROTECTED_FLAGS or value is False) else None


def review(task, evidence, body):
    profile = approved_profile(task)
    require(profile is not None, "POSTWORKER_G3_UNREVIEWED_TASK")
    source, baseline, target, comparator, _, _, fields = profile
    require(type(body) is bytes and 0 < len(body) < 16000
            and evidence.get("exit") == 0
            and evidence.get("result_sha256") == hashlib.sha256(body).hexdigest(),
            "POSTWORKER_OUTPUT_NOT_PINNED_TEST_ONLY")
    try:
        root = ast.parse(body.decode("utf-8"))
    except (UnicodeError, SyntaxError) as exc:
        raise ContinuityHold("POSTWORKER_G3_TEST_SOURCE_UNREADABLE") from exc
    require(len(list(ast.walk(root))) < 900 and len(root.body) <= 30,
            "POSTWORKER_G3_UNBOUNDED_SOURCE")
    items = list(root.body)
    if items and isinstance(items[0], ast.Expr) and isinstance(items[0].value, ast.Constant):
        require(type(items[0].value.value) is str
                and len(items[0].value.value) < 300, "POSTWORKER_G3_DOCSTRING_UNSAFE")
        items.pop(0)
    seen_import = False
    seen_pytest = False
    helper = None
    tests = []
    observed_flags = set()
    has_schema_assert = False
    observed_comparator = False
    for item in items:
        if isinstance(item, ast.Import):
            require(len(item.names) == 1 and item.names[0].name == "pytest"
                    and item.names[0].asname is None and not seen_pytest,
                    "POSTWORKER_G3_UNTRUSTED_IMPORT")
            seen_pytest = True
        elif isinstance(item, ast.ImportFrom):
            require(item.module == source[:-3].replace("/", ".")
                    and item.level == 0 and len(item.names) == 1
                    and item.names[0].name == comparator and item.names[0].asname is None
                    and not seen_import, "POSTWORKER_G3_UNTRUSTED_IMPORT")
            seen_import = True
        elif isinstance(item, ast.FunctionDef):
            require(not item.returns and not item.type_params
                    and not item.args.posonlyargs and not item.args.vararg
                    and not item.args.kwonlyargs and not item.args.kwarg
                    and not item.args.defaults and not item.args.kw_defaults
                    and all(a.annotation is None for a in item.args.args),
                    "POSTWORKER_G3_UNTRUSTED_FUNCTION_SIGNATURE")
            args = tuple(a.arg for a in item.args.args)
            if item.name == "_assert_technical_result":
                require(helper is None and not item.decorator_list and args == ("result",),
                        "POSTWORKER_G3_UNTRUSTED_HELPER")
                helper = item
            else:
                require(item.name.startswith("test_") and item.name.isidentifier()
                        and not any(t.name == item.name for t in tests)
                        and len(item.decorator_list) <= 1,
                        "POSTWORKER_G3_UNTRUSTED_TEST")
                expected_args = _params(item.decorator_list[0]) if item.decorator_list else ()
                require(args == expected_args, "POSTWORKER_G3_TEST_ARGUMENTS_UNTRUSTED")
                tests.append(item)
        else:
            raise ContinuityHold("POSTWORKER_G3_UNTRUSTED_TOPLEVEL")
    require(seen_import and 2 <= len(tests) <= 12, "POSTWORKER_G3_TEST_COVERAGE_INCOMPLETE")
    if helper is not None:
        require(len(helper.body) <= 15, "POSTWORKER_G3_HELPER_TOO_COMPLEX")
        for stmt in helper.body:
            result = _assertion(stmt, fields)
            if result == "schema":
                has_schema_assert = True
            if result in PROTECTED_FLAGS:
                observed_flags.add(result)
    for test in tests:
        require(3 <= len(test.body) <= 30, "POSTWORKER_G3_TEST_SHAPE_INCOMPLETE")
        assignments, checks, helper_used = 0, 0, False
        for stmt in test.body:
            if isinstance(stmt, ast.Assign):
                require(assignments == 0 and len(stmt.targets) == 1
                        and isinstance(stmt.targets[0], ast.Name)
                        and stmt.targets[0].id == "result"
                        and isinstance(stmt.value, ast.Call)
                        and isinstance(stmt.value.func, ast.Name)
                        and stmt.value.func.id == comparator and not stmt.value.keywords
                        and len(stmt.value.args) == 2,
                        "POSTWORKER_G3_UNTRUSTED_RESULT_ASSIGNMENT")
                for arg in stmt.value.args:
                    if isinstance(arg, ast.Name):
                        require(arg.id in {a.arg for a in test.args.args},
                                "POSTWORKER_G3_UNBOUND_TEST_PARAMETER")
                    else:
                        require(type(_literal(arg)) is list, "POSTWORKER_G3_UNTRUSTED_INPUT")
                assignments += 1
                observed_comparator = True
            elif isinstance(stmt, ast.Expr):
                call = stmt.value
                require(helper is not None and isinstance(call, ast.Call)
                        and isinstance(call.func, ast.Name)
                        and call.func.id == "_assert_technical_result"
                        and len(call.args) == 1 and isinstance(call.args[0], ast.Name)
                        and call.args[0].id == "result" and not call.keywords,
                        "POSTWORKER_G3_UNTRUSTED_TEST_EXPRESSION")
                helper_used = True
            elif isinstance(stmt, ast.Assert):
                checked = _assertion(stmt, fields)
                if checked == "schema":
                    has_schema_assert = True
                if checked in PROTECTED_FLAGS:
                    observed_flags.add(checked)
                checks += 1
            else:
                raise ContinuityHold("POSTWORKER_G3_UNTRUSTED_TEST_STATEMENT")
        require(assignments == 1 and checks >= 2
                and (helper_used or len(observed_flags) > 0),
                "POSTWORKER_G3_TEST_ASSERTIONS_INCOMPLETE")
    required = PROTECTED_FLAGS & fields
    require(observed_comparator and observed_flags >= required and has_schema_assert,
            "POSTWORKER_G3_SAFETY_OR_SCHEMA_ASSERTIONS_MISSING")
    return {
        "review_kind": "DETERMINISTIC_G3_REVIEWED_PROFILE_AST_REVIEW",
        "tests": len(tests),
        "result_sha256": hashlib.sha256(body).hexdigest(),
        "profile_task": task["id"],
        "scientific_acceptance": False,
        "student_publication": False,
    }
