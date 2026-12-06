"""Relax formatting-sensitive pytest review without executing generated code.

Only reviewed SHA-pinned source-only G3 tests may use this bounded AST grammar.
"""
from __future__ import annotations

import ast
import hashlib
import re
from .development_five_gates_v1 import ContinuityHold, require

SAFE_NAME = re.compile(r"[a-z][a-z0-9_]{0,90}\Z")
HELPER_NAME = re.compile(r"_assert_[a-z][a-z0-9_]{0,80}\Z")
FLAGS = frozenset(("student_publication_authorized", "independent_scientific_acceptance",
                   "independent_acoustic_acceptance", "independent_video_acceptance",
                   "independent_visual_semantic_acceptance"))
BUILTINS = frozenset(("type", "set", "all", "len"))
NODES = (ast.Module, ast.Expr, ast.Import, ast.ImportFrom, ast.alias, ast.FunctionDef,
         ast.arguments, ast.arg, ast.Assign, ast.Assert, ast.Name, ast.Load,
         ast.Store, ast.Call, ast.keyword, ast.Attribute, ast.Constant, ast.Tuple,
         ast.List, ast.Set, ast.Subscript, ast.IfExp, ast.Compare, ast.Eq, ast.Is,
         ast.IsNot, ast.NotEq, ast.GeneratorExp, ast.comprehension, ast.UnaryOp,
         ast.USub)


def _name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return _name(node.value) + "." + node.attr
    raise ContinuityHold("G3_RELAXED_DYNAMIC_CALL_FORBIDDEN")


def _finite(value, level=0):
    if level > 4:
        return False
    if value is None or type(value) is bool:
        return True
    if type(value) is int:
        return -100000 <= value <= 100000
    if type(value) is str:
        return len(value) <= 120 and bool(re.fullmatch(r"[A-Za-z0-9_.-]+", value))
    if type(value) in (list, tuple):
        return len(value) <= 40 and all(_finite(x, level + 1) for x in value)
    return False


def _literal(node):
    try:
        result = ast.literal_eval(node)
    except (SyntaxError, ValueError, TypeError, RecursionError) as exc:
        raise ContinuityHold("G3_RELAXED_PARAM_NOT_LITERAL") from exc
    require(_finite(result), "G3_RELAXED_LITERAL_NOT_BOUNDED")
    return result


def _params(deco):
    require(isinstance(deco, ast.Call)
            and _name(deco.func) == "pytest.mark.parametrize"
            and len(deco.args) == 2 and not deco.keywords,
            "G3_RELAXED_DECORATOR_FORBIDDEN")
    names = _literal(deco.args[0])
    if type(names) is str:
        names = (names,)
    require(type(names) in (list, tuple) and 1 <= len(names) <= 4
            and len(set(names)) == len(names)
            and all(type(x) is str and SAFE_NAME.fullmatch(x) for x in names),
            "G3_RELAXED_PARAM_NAMES_INVALID")
    rows = deco.args[1]
    require(isinstance(rows, (ast.Tuple, ast.List)) and 1 <= len(rows.elts) <= 15,
            "G3_RELAXED_PARAM_ROWS_INVALID")
    for row in rows.elts:
        if isinstance(row, ast.Call):
            require(_name(row.func) == "pytest.param" and len(row.args) == len(names)
                    and len(row.keywords) <= 1
                    and all(k.arg == "id" for k in row.keywords),
                    "G3_RELAXED_PARAM_CALL_UNTRUSTED")
            for value in [*row.args, *(k.value for k in row.keywords)]:
                _literal(value)
        elif len(names) == 1:
            _literal(row)
        else:
            values = _literal(row)
            require(type(values) in (tuple, list) and len(values) == len(names),
                    "G3_RELAXED_PARAM_ROW_UNMATCHED")
    return set(names)


def _target(node):
    if isinstance(node, ast.Name):
        return bool(SAFE_NAME.fullmatch(node.id)) and node.id not in BUILTINS
    if isinstance(node, ast.Tuple):
        return 1 <= len(node.elts) <= 4 and all(_target(x) for x in node.elts)
    return False


def _coverage(stmt, fields):
    flags, schema = set(), False
    for n in ast.walk(stmt):
        if not isinstance(n, ast.Compare):
            continue
        lhs, rhs = n.left, n.comparators[0]
        if isinstance(lhs, ast.Subscript) and isinstance(lhs.value, ast.Name) \
           and lhs.value.id == "result" and isinstance(lhs.slice, ast.Constant) \
           and lhs.slice.value in FLAGS & fields:
            require(type(n.ops[0]) is ast.Is and isinstance(rhs, ast.Constant)
                    and rhs.value is False,
                    "G3_RELAXED_PROTECTED_FLAG_CHANGED")
            flags.add(lhs.slice.value)
        if isinstance(lhs, ast.Call) and _name(lhs.func) == "set" \
           and len(lhs.args) == 1 and isinstance(lhs.args[0], ast.Name) \
           and lhs.args[0].id == "result" and type(n.ops[0]) is ast.Eq \
           and isinstance(rhs, ast.Set) \
           and all(isinstance(x, ast.Constant) for x in rhs.elts) \
           and {x.value for x in rhs.elts} == fields:
            schema = True
    return flags, schema


def review(task, evidence, body, profile):
    source, _, _, comparator, _, _, fields = profile
    require(type(body) is bytes and 0 < len(body) < 20000 and evidence.get("exit") == 0
            and evidence.get("result_sha256") == hashlib.sha256(body).hexdigest(),
            "G3_RELAXED_ORIGINAL_WORKER_HASH_CHANGED")
    try:
        root = ast.parse(body.decode("utf-8"))
    except (UnicodeError, SyntaxError) as exc:
        raise ContinuityHold("G3_RELAXED_TEST_SYNTAX_INVALID") from exc
    require(len(list(ast.walk(root))) < 1800 and len(root.body) <= 30,
            "G3_RELAXED_COMPLEXITY_LIMIT")
    tests, helpers, source_import, pytest_import = [], {}, 0, False
    for item in root.body:
        if isinstance(item, ast.Expr):
            require(item is root.body[0] and isinstance(item.value, ast.Constant)
                    and type(item.value.value) is str and len(item.value.value) <= 300,
                    "G3_RELAXED_TOPLEVEL_EFFECT")
        elif isinstance(item, ast.Import):
            require(not pytest_import and len(item.names) == 1
                    and item.names[0].name == "pytest" and item.names[0].asname is None,
                    "G3_RELAXED_OTHER_IMPORT")
            pytest_import = True
        elif isinstance(item, ast.ImportFrom):
            require(not source_import and item.level == 0
                    and item.module == source[:-3].replace("/", ".")
                    and len(item.names) == 1 and item.names[0].name == comparator
                    and item.names[0].asname is None, "G3_RELAXED_OTHER_SOURCE")
            source_import += 1
        elif isinstance(item, ast.FunctionDef):
            args = item.args
            require(not item.returns and not item.type_params and not args.posonlyargs
                    and not args.vararg and not args.kwarg and not args.defaults
                    and all(d is None for d in args.kw_defaults)
                    and all(a.annotation is None for a in [*args.args, *args.kwonlyargs])
                    and 1 <= len(item.body) <= 25
                    and all(type(stmt) in (ast.Assign, ast.Assert, ast.Expr)
                            for stmt in item.body),
                    "G3_RELAXED_FUNCTION_SHAPE_UNTRUSTED")
            names = [a.arg for a in [*args.args, *args.kwonlyargs]]
            require(len(names) == len(set(names))
                    and all(SAFE_NAME.fullmatch(x) for x in names),
                    "G3_RELAXED_FUNCTION_ARGUMENTS_UNTRUSTED")
            if HELPER_NAME.fullmatch(item.name):
                require(item.name not in helpers and not item.decorator_list
                        and args.args and args.args[0].arg == "result",
                        "G3_RELAXED_HELPER_UNTRUSTED")
                helpers[item.name] = item
            else:
                require(item.name.startswith("test_") and SAFE_NAME.fullmatch(item.name[5:])
                        and not args.kwonlyargs and len(item.decorator_list) <= 3
                        and all(t.name != item.name for t in tests),
                        "G3_RELAXED_TEST_UNTRUSTED")
                bound = set()
                for deco in item.decorator_list:
                    nameset = _params(deco)
                    require(not (nameset & bound), "G3_RELAXED_PARAM_DUPLICATE")
                    bound |= nameset
                require(bound == set(names), "G3_RELAXED_TEST_PARAM_MISMATCH")
                tests.append(item)
        else:
            raise ContinuityHold("G3_RELAXED_TOPLEVEL_UNTRUSTED")
    require(source_import == 1 and 2 <= len(tests) <= 12 and len(helpers) <= 2,
            "G3_RELAXED_TEST_COVERAGE_INSUFFICIENT")
    allowed_calls = {*BUILTINS, comparator, *helpers,
                     "pytest.param", "pytest.mark.parametrize"}
    for node in ast.walk(root):
        require(isinstance(node, NODES), "G3_RELAXED_NODE_UNTRUSTED")
        if isinstance(node, ast.Name):
            require(not node.id.startswith("__") and node.id not in ("eval","exec","open"),
                    "G3_RELAXED_NAME_UNTRUSTED")
        if isinstance(node, ast.Constant):
            require(_finite(node.value) or (isinstance(root.body[0], ast.Expr)
                    and node is root.body[0].value and type(node.value) is str
                    and len(node.value) <= 300), "G3_RELAXED_UNBOUNDED_LITERAL")
        if isinstance(node, ast.Attribute):
            require(_name(node) in ("pytest.mark", "pytest.param",
                                    "pytest.mark.parametrize"),
                    "G3_RELAXED_ATTRIBUTE_UNTRUSTED")
        if isinstance(node, ast.Call):
            name = _name(node.func)
            require(name in allowed_calls and len(node.args) <= 4
                    and len(node.keywords) <= 5
                    and all(k.arg is not None and SAFE_NAME.fullmatch(k.arg)
                            for k in node.keywords), "G3_RELAXED_CALL_UNTRUSTED")
            if name == comparator:
                require(len(node.args) == 2 and not node.keywords,
                        "G3_RELAXED_COMPARATOR_UNTRUSTED")
            if name in BUILTINS:
                require(len(node.args) == 1 and not node.keywords,
                        "G3_RELAXED_BUILTIN_UNTRUSTED")
            if name in helpers:
                expected = {x.arg for x in helpers[name].args.kwonlyargs}
                require(len(node.args) == 1 and isinstance(node.args[0], ast.Name)
                        and node.args[0].id == "result"
                        and {x.arg for x in node.keywords} == expected,
                        "G3_RELAXED_HELPER_CALL_UNTRUSTED")
        if isinstance(node, ast.Assign):
            require(len(node.targets) == 1 and _target(node.targets[0]),
                    "G3_RELAXED_ASSIGNMENT_UNTRUSTED")
        if isinstance(node, ast.Subscript):
            require(isinstance(node.value, ast.Name) and node.value.id == "result"
                    and isinstance(node.slice, ast.Constant) and node.slice.value in fields,
                    "G3_RELAXED_SUBSCRIPT_UNTRUSTED")
        if isinstance(node, ast.comprehension):
            require(not node.ifs and not node.is_async
                    and isinstance(node.target, ast.Name)
                    and SAFE_NAME.fullmatch(node.target.id)
                    and isinstance(node.iter, ast.Name) and SAFE_NAME.fullmatch(node.iter.id),
                    "G3_RELAXED_COMPREHENSION_UNTRUSTED")
        if isinstance(node, ast.Compare):
            require(len(node.ops) == 1 and type(node.ops[0])
                    in (ast.Eq,ast.Is,ast.IsNot,ast.NotEq),
                    "G3_RELAXED_COMPARISON_UNTRUSTED")
    flags, schema = set(), False
    for helper in helpers.values():
        require(not any(isinstance(x,ast.Call) and _name(x.func) == comparator
                        for x in ast.walk(helper)),
                "G3_RELAXED_HELPER_COMPARATOR_UNTRUSTED")
        for stmt in helper.body:
            f,s = _coverage(stmt,fields)
            flags |= f
            schema |= s
    for test in tests:
        requires = [x for x in ast.walk(test)
                    if isinstance(x,ast.Call) and _name(x.func) == comparator]
        require(len(requires) == 1 and any(isinstance(x,ast.Assign) and
                any(isinstance(t,ast.Name) and t.id == "result" for t in x.targets)
                for x in test.body),
                "G3_RELAXED_TEST_COMPARATOR_MISSING")
        require(any(isinstance(x,ast.Assert) for x in test.body)
                or any(isinstance(x,ast.Call) and _name(x.func) in helpers
                       for x in ast.walk(test)), "G3_RELAXED_TEST_CHECKS_MISSING")
        for stmt in test.body:
            f,s = _coverage(stmt,fields)
            flags |= f
            schema |= s
    require(flags >= (fields & FLAGS) and schema,
            "G3_RELAXED_SAFETY_OR_SCHEMA_ASSERTION_MISSING")
    return {"review_kind": "REVIEWED_BOUNDED_PYTEST_AST_V2", "tests": len(tests),
            "result_sha256": hashlib.sha256(body).hexdigest(), "profile_task": task["id"],
            "scientific_acceptance": False, "student_publication": False}
