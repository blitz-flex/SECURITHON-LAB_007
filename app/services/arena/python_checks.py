"""AST checks for the Python exercises. The submission is parsed, never executed.

A defence only counts when it is connected to the dangerous operation it protects,
so mentioning the right names in a string, a comment or a dead branch is not enough.
"""
from __future__ import annotations

import ast
import re

from app.services.arena.types import INDENT

_SQL_SINKS = {"execute", "executemany"}
_PROCESS_CALLS = {"subprocess." + name for name in ("run", "Popen", "call", "check_call", "check_output")}
_SHELL_CALLS = {"os.system", "os.popen", "eval", "exec", "subprocess.getoutput", "subprocess.getstatusoutput"}
_HTTP_CALL = re.compile(r"(requests|httpx|session|client)\.(get|post|put|patch|delete|head|request)|(urllib\.request\.)?urlopen")
_UNSAFE_LOADERS = {"pickle.loads", "pickle.load", "yaml.load", "yaml.unsafe_load", "marshal.loads", "eval", "exec"}
_SECRET_LITERAL = re.compile(r"sk_(live|test)_|://[^/\s:]{1,300}:[^@\s]{1,300}@")


class _PruneDeadBranches(ast.NodeTransformer):
    """`if False:` must not count as a defence."""

    def visit_If(self, node):
        self.generic_visit(node)
        if isinstance(node.test, ast.Constant):
            return (node.body if node.test.value else node.orelse) or ast.Pass()
        return node

    def visit_While(self, node):
        self.generic_visit(node)
        if isinstance(node.test, ast.Constant) and not node.test.value:
            return ast.Pass()
        return node


def defined_names(source: str) -> set[str]:
    """Function and class names, read textually so a broken original still works."""
    return set(re.findall(rf"(?m)^{INDENT}(?:async\s+)?(?:def|class)\s+(\w+)", source))


def _calls(tree) -> list[ast.Call]:
    return [node for node in ast.walk(tree) if isinstance(node, ast.Call)]


def _name(node) -> str:
    return ast.unparse(node)


def _names(node) -> set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def _assignments(tree) -> dict[str, list[ast.expr]]:
    values: dict[str, list[ast.expr]] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                values.setdefault(_name(target), []).append(node.value)
    return values


def _stops(body: list[ast.stmt]) -> bool:
    last = body[-1] if body else None
    if isinstance(last, (ast.Raise, ast.Return)):
        return True
    return isinstance(last, ast.Expr) and isinstance(last.value, ast.Call) and _name(last.value.func).endswith("abort")


def _within(node, body: list[ast.stmt]) -> bool:
    return any(node is child for statement in body for child in ast.walk(statement))


def _sql(tree) -> bool:
    assigned = _assignments(tree)
    calls = _calls(tree)
    if any(_name(c.func).endswith(".executescript") for c in calls):
        return False
    executions = [c for c in calls if isinstance(c.func, ast.Attribute) and c.func.attr in _SQL_SINKS]
    for call in executions:
        if len(call.args) < 2:
            return False
        query, params = call.args[0], call.args[1]
        if isinstance(query, ast.Call) and _name(query.func).endswith("text") and len(query.args) == 1:
            query = query.args[0]
        queries = assigned.get(_name(query), [query])
        for sql in queries:
            if not (isinstance(sql, ast.Constant) and isinstance(sql.value, str)):
                return False
            placeholders = re.findall(r"\?|%s|:\w+", sql.value)
            if not placeholders:
                return False
            if isinstance(params, (ast.Tuple, ast.List)) and len(params.elts) != len(placeholders):
                return False
        if isinstance(params, ast.Constant) or not _names(params):
            return False
    return bool(executions)


def _command(tree) -> bool:
    calls = _calls(tree)
    if any(_name(c.func) in _SHELL_CALLS for c in calls):
        return False
    assigned = _assignments(tree)
    validated: set[str] = set()
    for call in calls:
        if _name(call.func).endswith("ip_address") and call.args:
            validated |= _names(call.args[0])
    for target, values in assigned.items():
        if any(isinstance(v, ast.AST) and any(_name(c.func).endswith("ip_address") for c in _calls(v)) for v in values):
            validated.add(target)
    # Regex and membership tests count only when they actually gate execution.
    for node in ast.walk(tree):
        if not isinstance(node, ast.If):
            continue
        gates = _stops(node.body) or _stops(node.orelse) or any(
            _name(c.func) in _PROCESS_CALLS and _within(c, node.body) for c in calls
        )
        if not gates:
            continue
        for test in ast.walk(node.test):
            if isinstance(test, ast.Call) and _name(test.func).split(".")[-1] in {"match", "fullmatch"}:
                validated |= {n for arg in test.args for n in _names(arg)}
            if isinstance(test, ast.Compare) and isinstance(test.ops[0], (ast.In, ast.NotIn)):
                validated |= _names(test.left)

    runs = [c for c in calls if _name(c.func) in _PROCESS_CALLS]
    for call in runs:
        if not call.args or any(k.arg == "shell" and _name(k.value) != "False" for k in call.keywords):
            return False
        command = call.args[0]
        if isinstance(command, ast.Name):
            options = assigned.get(command.id, [])
            command = options[0] if len(options) == 1 else command
        if isinstance(command, ast.Subscript):
            # A lookup in a literal table is an allowlist.
            table = assigned.get(_name(command.value), [])
            if len(table) != 1 or not isinstance(table[0], ast.Dict):
                return False
            continue
        if not isinstance(command, (ast.List, ast.Tuple)) or not command.elts:
            return False
        if not isinstance(command.elts[0], ast.Constant):
            return False
        dynamic = [e for e in command.elts if not isinstance(e, ast.Constant)]
        if not dynamic:
            return False
        for element in dynamic:
            inline = any(_name(c.func).endswith("ip_address") for c in _calls(element))
            if not inline and not _names(element) & validated:
                return False
    return bool(runs)


def _path(tree) -> bool:
    assigned = _assignments(tree)
    resolved = {
        target for target, values in assigned.items()
        if all(any(_name(c.func).endswith((".resolve", ".realpath")) for c in _calls(v)) for v in values)
    }
    calls = _calls(tree)
    sinks = []  # (call, name of the path being opened)
    for call in calls:
        if _name(call.func) in {"open", "io.open", "send_file", "FileResponse"} and call.args:
            sinks.append((call, _name(call.args[0])))
        elif isinstance(call.func, ast.Attribute) and call.func.attr in {"open", "read_bytes", "read_text"}:
            sinks.append((call, _name(call.func.value)))
    if not sinks:
        return False

    def mentions_check(node, target: str) -> bool:
        for child in ast.walk(node):
            if isinstance(child, ast.Call):
                func = _name(child.func)
                if func in {f"{target}.is_relative_to", f"{target}.relative_to"}:
                    return True
                if func.endswith("commonpath") and target in _names(child):
                    return True
            if isinstance(child, ast.Compare) and _name(child.comparators[0]) == f"{target}.parents":
                return True
        return False

    def negated(test) -> bool:
        return (isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not)) or (
            isinstance(test, ast.Compare) and isinstance(test.ops[0], (ast.NotIn, ast.NotEq))
        ) or (isinstance(test, ast.BoolOp) and any(negated(v) for v in test.values))

    def guarded(sink, target: str) -> bool:
        for node in ast.walk(tree):
            if isinstance(node, ast.If) and mentions_check(node.test, target):
                if negated(node.test) and _stops(node.body) and node.lineno < sink.lineno:
                    return True
                if not negated(node.test) and _within(sink, node.body):
                    return True
            # relative_to() raises by itself when the path escapes.
            if isinstance(node, ast.Expr) and node.lineno < sink.lineno and isinstance(node.value, ast.Call):
                if _name(node.value.func) == f"{target}.relative_to":
                    return True
        return False

    return all(target in resolved and guarded(sink, target) for sink, target in sinks)


def _deserialization(tree) -> bool:
    calls = _calls(tree)
    names = {_name(c.func) for c in calls}
    if names & _UNSAFE_LOADERS:
        return False
    if any(n.endswith("model_validate_json") for n in names):
        return True
    if "json.loads" not in names:
        return False
    signature = any(
        isinstance(node, ast.If) and (_stops(node.body) or _stops(node.orelse)
                                      or any(_name(c.func) == "json.loads" and _within(c, node.body) for c in calls))
        and any(_name(c.func).endswith("compare_digest") for c in _calls(node.test))
        for node in ast.walk(tree)
    )
    schema = any(n.split(".")[-1] in {"validate", "model_validate", "parse_obj", "unsign", "verify"} for n in names)
    return signature or schema


def _environment_secrets(tree) -> bool:
    required = {"STRIPE_SECRET_KEY", "DATABASE_URL"}
    found = set()
    if any(isinstance(n, ast.Constant) and isinstance(n.value, str) and _SECRET_LITERAL.search(n.value)
           for n in ast.walk(tree)):
        return False
    for key, values in _assignments(tree).items():
        if key not in required:
            continue
        for value in values:
            if isinstance(value, ast.Subscript) and _name(value.value) == "os.environ":
                name = value.slice
            elif (isinstance(value, ast.Call) and _name(value.func) in {"os.getenv", "os.environ.get"}
                  and len(value.args) == 1 and not value.keywords):
                name = value.args[0]
            else:
                return False
            if not isinstance(name, ast.Constant) or not name.value:
                return False
            found.add(key)
    return found == required


def _address_polarity(test, inverted: bool = False) -> set[str]:
    """What a condition proves when true: 'reject' (address is internal) or 'allow' (it is public)."""
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        return _address_polarity(test.operand, not inverted)
    if isinstance(test, ast.BoolOp):
        return set().union(*(_address_polarity(v, inverted) for v in test.values))
    if isinstance(test, ast.Compare) and isinstance(test.comparators[0], ast.Constant) \
            and test.comparators[0].value is False:
        return _address_polarity(test.left, not inverted)
    if isinstance(test, ast.Attribute):
        if test.attr in {"is_private", "is_loopback", "is_link_local", "is_reserved"}:
            return {"allow" if inverted else "reject"}
        if test.attr == "is_global":
            return {"reject" if inverted else "allow"}
    return set()


def _ssrf(tree) -> bool:
    calls = _calls(tree)
    names = {_name(c.func) for c in calls}
    if not any(n.endswith(("getaddrinfo", "gethostbyname")) or n.endswith(".resolve") for n in names):
        return False
    if not any(n.endswith("ip_address") for n in names):
        return False
    sinks = [c for c in calls if _HTTP_CALL.fullmatch(_name(c.func))]

    def guarded(sink) -> bool:
        for node in ast.walk(tree):
            if not isinstance(node, ast.If):
                continue
            polarity = _address_polarity(node.test)
            if "reject" in polarity and _stops(node.body) and node.lineno < sink.lineno:
                return True
            if "allow" in polarity and _within(sink, node.body):
                return True
        return False

    return bool(sinks) and all(guarded(sink) for sink in sinks)


def _jwt(tree) -> bool:
    decoders = [c for c in _calls(tree) if _name(c.func) == "jwt.decode"]
    for call in decoders:
        options = {k.arg: k.value for k in call.keywords}
        algorithms = options.get("algorithms")
        if not isinstance(algorithms, (ast.List, ast.Tuple)) or not algorithms.elts:
            return False
        if any(not isinstance(a, ast.Constant) or a.value not in ("HS256", "HS384", "HS512") for a in algorithms.elts):
            return False
        key = call.args[1] if len(call.args) >= 2 else options.get("key")
        if key is None or (isinstance(key, ast.Constant) and not key.value):
            return False
        if "options" in options and ast.literal_eval(options["options"]).get("verify_signature", True) is not True:
            return False
    return bool(decoders)


_CHECKS = {1: _sql, 3: _command, 4: _path, 5: _deserialization, 6: _environment_secrets, 7: _ssrf, 8: _jwt}


def python_check(number: int, code: str, original: str) -> bool:
    tree = _PruneDeadBranches().visit(ast.parse(code))
    kept = {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
    # Deleting the vulnerable function is not a fix.
    return defined_names(original) <= kept and _CHECKS[number](tree)
