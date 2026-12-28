"""Static grading for the labs administrators create (ID_, IAC_, NET_ and the other prefixes).

Each rule names one weakness and what its repair looks like. A lab is graded on the
rules its own starter code violates: every one of those has to be repaired, no new
weakness may appear and the rest of the file has to survive. The submission is never run.
"""
from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from typing import Callable

import yaml

from app.services.arena.documents import load_documents
from app.services.arena.python_checks import python_check
from app.services.arena.types import INDENT, VerificationResult, result
from app.services.challenge_metadata_service import ChallengeMetadata, find_lab

_STRINGS = r""""(?:\\.|[^"\\\n])*+"|'(?:\\.|[^'\\\n])*+'"""
# An unclosed quote runs to the end of its line, so no text is scanned twice.
_QUOTED = r""""(?:\\.|[^"\\\n])*+(?:"|\\?)|'(?:\\.|[^'\\\n])*+(?:'|\\?)"""
_HASH_COMMENTS = re.compile(rf"(?P<keep>{_QUOTED})|\#[^\n]*")
_ALL_COMMENTS = re.compile(rf"(?P<keep>{_QUOTED})|\#[^\n]*|(?<![:\\])//[^\n]*|/\*.*?(?:\*/|\Z)", re.S)
_OPEN_CIDR = re.compile(r"0\.0\.0\.0/0|::/0")


@dataclass(frozen=True)
class Rule:
    name: str
    vulnerable: Callable[[str], bool]
    repaired: Callable[[str, str], bool]  # (submission, starter)


def _removed(_code: str, _starter: str) -> bool:
    """The repair is deleting the weakness; the structure check stops deleting everything."""
    return True


def _pattern(regex: str, flags: int = re.M) -> Callable[[str], bool]:
    compiled = re.compile(regex, flags)
    return lambda code: bool(compiled.search(code))


def strip_comments(prefix: str, code: str) -> str:
    """`//` starts a comment in application and IaC code, but not in YAML or Dockerfiles."""
    pattern = _ALL_COMMENTS if prefix in {"ID", "IAC", "NET", "ARCH", "SLS"} else _HASH_COMMENTS
    return pattern.sub(lambda m: m["keep"] or " ", code)


# ── Terraform-like settings ──────────────────────────────────────────────────

def _setting(key: str, bad: str, good: str, name: str) -> Rule:
    values = re.compile(rf"""(?:^|[{{,;]){INDENT}{key}\s*=\s*["']?([\w-]+)["']?""", re.M | re.I)

    def found(code: str) -> list[str]:
        return [value.lower() for value in values.findall(code)]

    return Rule(
        name,
        lambda code: any(re.fullmatch(bad, value) for value in found(code)),
        lambda code, _: bool(found(code)) and all(re.fullmatch(good, value) for value in found(code)),
    )


_IAC = (
    _setting("storage_encrypted", "false", "true", "storage encryption"),
    _setting("encrypted", "false", "true", "encryption"),
    _setting("enabled", "false", "true", "disabled protection"),
    _setting("include_global_service_events", "false", "true", "audit coverage"),
    _setting("acl", "public-read(-write)?", "private", "public ACL"),
)

_NET = (
    Rule(
        "open ingress",
        lambda code: bool(_OPEN_CIDR.search(code)),
        lambda code, _: bool(re.search(r"\b\d{1,3}(\.\d{1,3}){3}/([89]|[12]\d|3[0-2])\b", code)
                             or re.search(r"\bsecurity_groups\s*=\s*\[\s*[\w\"]", code)),
    ),
)


# ── Secrets ──────────────────────────────────────────────────────────────────

_SECRET = re.compile(
    r"""(?i)(?<![\w.])\.*+([\w.]*(?:secret|password|passwd|token|api_?key)\w{0,100}+)["']?\s*[:=]\s*(["'])([^"'\n]{4,})\2"""
)
_REFERENCE = r"(os\.environ|os\.getenv|process\.env|var\.|data\.|\$\{|vault|secrets?_?manager|getSecret|await\s+\w*[Ss]ecret)"


def _literal_secrets(code: str) -> list[tuple[str, str]]:
    return [(name, value) for name, _, value in _SECRET.findall(code)
            if not re.match(_REFERENCE, value, re.I) and not value.startswith(("/", "arn:"))]


def _secrets_externalised(code: str, starter: str) -> bool:
    return all(
        value not in code
        and re.search(rf"""\b{re.escape(name)}["']?\s*[:=]\s*["']?{_REFERENCE}""", code, re.I)
        for name, value in _literal_secrets(starter)
    )


_ID = (Rule("hard-coded secret", lambda code: bool(_literal_secrets(code)), _secrets_externalised),)


# ── Dockerfiles ──────────────────────────────────────────────────────────────

def _users(code: str) -> list[str]:
    return re.findall(rf"(?im)^{INDENT}USER\s+(\S+)", code)


def _root_user(code: str) -> bool:
    users = _users(code)
    return bool(users) and users[-1].split(":")[0].lower() in {"root", "0"}


def _mutable_image(code: str) -> bool:
    images = re.findall(rf"(?im)^{INDENT}FROM\s+(?:--\S+\s+)?(\S+)", code)
    return any("@sha256:" not in image and image.lower() != "scratch"
               and (":" not in image.split("/")[-1] or image.endswith(":latest")) for image in images)


_CONT = (
    Rule("root user", _root_user, lambda code, _: bool(_users(code)) and not _root_user(code)),
    Rule("mutable base image", _mutable_image,
         lambda code, _: bool(re.search(rf"(?im)^{INDENT}FROM\s+\S+", code))),
    Rule("privileged runtime", _pattern(r"--privileged|--net(work)?=host|--cap-add[= ]ALL|docker\.sock"), _removed),
    Rule("baked-in secret", _pattern(rf"(?im)^{INDENT}(ENV|ARG)\s+\w{{0,100}}(SECRET|PASSWORD|TOKEN|API_?KEY)\w{{0,100}}[= ]\S+|supersecret"), _removed),
    Rule("remote shell port", _pattern(rf"(?im)^{INDENT}EXPOSE\b.*\b22\b"), _removed),
)


# ── Kubernetes ───────────────────────────────────────────────────────────────

def _fields(code: str, key: str) -> list:
    found = []

    def walk(node):
        if isinstance(node, dict):
            if key in node:
                found.append(node[key])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    for document in load_documents(code):
        walk(document)
    return found


def _flag(key: str, bad: bool, *, may_be_absent: bool) -> Rule:
    def repaired(code: str, _: str) -> bool:
        values = _fields(code, key)
        return all(value is (not bad) for value in values) and (may_be_absent or bool(values))

    return Rule(key, lambda code: any(value is bad for value in _fields(code, key)), repaired)


_K8S = (
    _flag("privileged", True, may_be_absent=False),
    _flag("allowPrivilegeEscalation", True, may_be_absent=False),
    _flag("automountServiceAccountToken", True, may_be_absent=False),
    _flag("runAsNonRoot", False, may_be_absent=False),
    _flag("hostPID", True, may_be_absent=True),
    _flag("hostIPC", True, may_be_absent=True),
    _flag("hostNetwork", True, may_be_absent=True),
    Rule(
        "root UID",
        lambda code: 0 in _fields(code, "runAsUser"),
        lambda code, _: 0 not in _fields(code, "runAsUser")
        and bool(_fields(code, "runAsUser") or True in _fields(code, "runAsNonRoot")),
    ),
)


# ── IAM policies ─────────────────────────────────────────────────────────────

def _grants(code: str, key: str) -> list[str]:
    """The quoted values given to Action/Resource/Principal, as a string or a list."""
    blocks = re.findall(rf"""["']?\b{key}["']?\s*[:=]\s*(\[[^\]]{{0,2000}}\]|\{{[^}}]{{0,2000}}\}}|{_STRINGS})""", code, re.I)
    values: list[str] = []
    for block in blocks:
        quoted = re.findall(_STRINGS, block)
        # In `{"AWS": "arn"}` the keys are not grants.
        if block.startswith("{"):
            quoted = quoted[1::2]
        values += [value[1:-1] for value in quoted]
    return values


def _wildcard(key: str) -> Rule:
    def is_open(value: str) -> bool:
        return value == "*" or value.endswith(":*") and not value.startswith("arn:")

    return Rule(
        f"wildcard {key}",
        lambda code: any(is_open(value) for value in _grants(code, key)),
        lambda code, _: bool(_grants(code, key)) and not any(is_open(v) for v in _grants(code, key)),
    )


_ARCH = tuple(_wildcard(key) for key in ("Action", "Resource", "Principal"))


# ── Serverless handlers ──────────────────────────────────────────────────────

def _python(number: int) -> Callable[[str, str], bool]:
    """Reuse the AST check that proves a defence is wired to its sink."""
    return lambda code, starter: python_check(number, code, starter)


def _keeps_functions(code: str, starter: str) -> bool:
    try:
        kept = {node.name for node in ast.walk(ast.parse(code)) if isinstance(node, ast.FunctionDef)}
    except SyntaxError:
        return False
    return set(re.findall(rf"(?m)^{INDENT}def\s+(\w+)", starter)) <= kept


_SLS = (
    Rule("code evaluation", _pattern(r"(?<![\w.])(eval|exec)\s*\("), _removed),
    Rule("unsafe deserialization", _pattern(r"pickle\.loads?\s*\(|yaml\.(unsafe_)?load\s*\("),
         lambda code, _: bool(re.search(r"json\.loads\s*\(|yaml\.safe_load\s*\(", code))),
    Rule("shell execution", _pattern(r"os\.(system|popen)\s*\(|shell\s*=\s*True|child_process\.exec\s*\("), _python(3)),
    Rule("unchecked command", _pattern(r"subprocess\.\w+\([^\n]{0,500}\bevent\b"), _python(3)),
    Rule("string-built query", _pattern(r"""\.(execute|query)\s*\(\s*(f["']|[^)\n]{0,500}["']\s*(\+|%\s|\.format))"""),
         _python(1)),
    Rule("unchecked outbound request", _pattern(r"requests\.\w+\(\s*(event\b|\w*url\b)"), _python(7)),
)


# ── CI/CD workflows ──────────────────────────────────────────────────────────

def _run_scripts(code: str) -> str:
    return "\n".join(str(script) for script in _fields(code, "run"))


def _unverified_download(code: str) -> bool:
    scripts = _run_scripts(code)
    piped = re.search(r"\b(curl|wget)\b[^\n]{0,500}\|\s*(sudo\s+)?(ba|z)?sh\b", scripts)
    executed = re.search(r"\b(curl|wget)\b", scripts) and re.search(r"chmod\s+\+x|\b(ba|z)?sh\s+\S+\.sh", scripts)
    return bool(piped or executed and not re.search(r"sha(256|512)sum\s+(-c|--check)|gpg\s+--verify|cosign\s+verify", scripts))


def _triggers(code: str) -> str:
    # YAML 1.1 reads a bare `on` key as the boolean True.
    documents = [d for d in load_documents(code) if isinstance(d, dict)]
    return str([d.get("on", d.get(True)) for d in documents])


_MUTABLE_ACTION = r"uses:\s*[\w./-]+@(main|master|latest)\b"

_CICD = (
    Rule("privileged pull request trigger", lambda code: "pull_request_target" in _triggers(code),
         lambda code, _: "pull_request" in _triggers(code)),
    Rule("expression injected into a script",
         lambda code: bool(re.search(r"\$\{\{\s*github\.(event|head_ref)", _run_scripts(code))), _removed),
    Rule("unverified download", _unverified_download, _removed),
    Rule("write-all permissions", lambda code: "write-all" in _fields(code, "permissions"),
         lambda code, _: bool(_fields(code, "permissions"))),
    Rule("mutable action reference", _pattern(_MUTABLE_ACTION), _removed),
)

RULES: dict[str, tuple[Rule, ...]] = {
    "ID": _ID, "IAC": _IAC, "NET": _NET, "CONT": _CONT,
    "K8S": _K8S, "ARCH": _ARCH, "SLS": _SLS, "CICD": _CICD,
}
_PARSE_ERRORS = (SyntaxError, ValueError, TypeError, KeyError, IndexError, AttributeError,
                 RecursionError, MemoryError, yaml.YAMLError)


def _prefix(challenge_id: str) -> str:
    return challenge_id.split("_", 1)[0]


def gradeable(challenge_id: str, starter: str) -> list[str]:
    """Names of the weaknesses a starter contains. Empty means the lab cannot be graded."""
    prefix = _prefix(challenge_id)
    code = strip_comments(prefix, starter)
    try:
        return [rule.name for rule in RULES.get(prefix, ()) if rule.vulnerable(code)]
    except _PARSE_ERRORS:
        return []


def _lines(code: str) -> list[str]:
    return [re.sub(r"\s+", "", line) for line in code.splitlines() if re.search(r"\w", line)]


def _keeps_structure(code: str, starter: str) -> bool:
    """A fix edits a few lines; replacing the file with a stub is not a fix."""
    original = _lines(starter)
    remaining = _lines(code)
    missing = 0
    for line in original:
        if line in remaining:
            remaining.remove(line)
        else:
            missing += 1
    return bool(_lines(code)) and missing <= max(2, int(len(original) * 0.4))


def grade(challenge_id: str, code: str, starter: str) -> bool:
    prefix = _prefix(challenge_id)
    rules = RULES.get(prefix, ())
    fixed, before = strip_comments(prefix, code), strip_comments(prefix, starter)
    try:
        applicable = {rule.name for rule in rules if rule.vulnerable(before)}
        if not applicable or not _keeps_structure(fixed, before):
            return False
        if prefix == "SLS" and re.search(rf"(?m)^{INDENT}def\s", before) and not _keeps_functions(fixed, before):
            return False
        if re.search(r"\b(if|while)\s*(?:\(\s*)?(false|False|0)\b\s*(?:\)\s*)?[:{]", fixed):
            return False
        return all(
            not rule.vulnerable(fixed) and (rule.name not in applicable or rule.repaired(fixed, before))
            for rule in rules
        )
    except _PARSE_ERRORS:
        return False


class InfraValidator:
    def supports(self, challenge_id: str, metadata: ChallengeMetadata | None) -> bool:
        return "_" in challenge_id and _prefix(challenge_id) in RULES

    def verify(self, code: str, metadata: ChallengeMetadata | None) -> VerificationResult:
        lab = find_lab(metadata.id) if metadata else None
        if not lab:
            return result(False, "Unknown challenge. Verification failed closed.")
        starter = "\n".join(line["t"] for line in lab["vulnCode"])
        if grade(metadata.id, code, starter):
            return result(True, "Static checks passed.")
        return result(False, "Fix the weakness and keep the rest of the file. " + lab.get("hint", ""))
