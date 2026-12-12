"""Static checks for the curated exercises. Never run a student's submission."""
from __future__ import annotations

import ast
import json
import re
from xml.etree import ElementTree

import yaml

from app.services.arena.types import VerificationResult, result
from app.services.challenge_metadata_service import ChallengeMetadata, find_lab


def _python_check(number: int, code: str) -> bool:
    tree = ast.parse(code)
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
    names = {ast.unparse(c.func) for c in calls}
    source = ast.unparse(tree)
    if number == 1:
        queries = {ast.unparse(n.targets[0]): n.value for n in ast.walk(tree) if isinstance(n, ast.Assign)}
        executions = [c for c in calls if ast.unparse(c.func).endswith(".execute")]
        for c in executions:
            if len(c.args) < 2 or isinstance(c.args[1], ast.Constant):
                return False
            if isinstance(c.args[1], (ast.Tuple, ast.List)) and not c.args[1].elts:
                return False
            sql = queries.get(ast.unparse(c.args[0]), c.args[0])
            if not isinstance(sql, ast.Constant) or not re.search(r"(?is)\bselect\b.*(\?|%s|:\w+)", str(sql.value)):
                return False
        return bool(executions)
    if number == 3:
        runs = [c for c in calls if ast.unparse(c.func) in ("subprocess.run", "subprocess.Popen")]
        return (bool(runs) and not names.intersection({"os.system", "eval", "exec"})
                and all(c.args and not isinstance(c.args[0], (ast.JoinedStr, ast.Constant))
                        and all(k.arg != "shell" or ast.unparse(k.value) == "False" for k in c.keywords)
                        for c in runs)
                and bool(re.search(r"allow|validat|fullmatch|re\.match|ip_address", source, re.I)))
    if number == 4:
        return ".resolve" in source and bool(re.search(r"is_relative_to|relative_to|commonpath|\.parents\b", source))
    if number == 5:
        return (not names.intersection({"pickle.loads", "pickle.load", "yaml.load"})
                and bool(re.search(r"json\.loads|model_validate_json", source))
                and bool(re.search(r"schema|validate|pydantic|verify|signature", source, re.I)))
    if number == 6:
        required = {"STRIPE_SECRET_KEY", "DATABASE_URL"}
        found = set()
        for assignment in ast.walk(tree):
            if not isinstance(assignment, ast.Assign):
                continue
            key = ast.unparse(assignment.targets[0])
            if key not in required:
                continue
            value = assignment.value
            if isinstance(value, ast.Subscript) and ast.unparse(value.value) == "os.environ":
                name = value.slice
            elif (isinstance(value, ast.Call) and ast.unparse(value.func) in {"os.getenv", "os.environ.get"}
                  and len(value.args) == 1 and not value.keywords):
                name = value.args[0]
            else:
                return False
            if not isinstance(name, ast.Constant) or not name.value:
                return False
            found.add(key)
        return found == required
    if number == 7:
        return (bool(re.search(r"getaddrinfo|gethostbyname|resolve", source))
                and "ip_address" in source and (".is_private" in source or ".is_global" in source)
                and bool(re.search(r"\b(raise|abort|return)\b", source)))
    if number == 8:
        decoders = [c for c in calls if ast.unparse(c.func) == "jwt.decode"]
        for c in decoders:
            options = {k.arg: k.value for k in c.keywords}
            algorithms = options.get("algorithms")
            if not isinstance(algorithms, (ast.List, ast.Tuple)) or not algorithms.elts:
                return False
            if any(not isinstance(a, ast.Constant) or a.value not in ("HS256", "HS384", "HS512") for a in algorithms.elts):
                return False
            key = c.args[1] if len(c.args) >= 2 else options.get("key")
            if key is None or (isinstance(key, ast.Constant) and not key.value):
                return False
            if "options" in options and ast.literal_eval(options["options"]).get("verify_signature", True) is not True:
                return False
        return bool(decoders)
    return False


def _version(value: str, minimum: tuple[int, ...]) -> bool:
    match = re.fullmatch(r"(?:[~^]|>=|==)?\s*(\d{1,8}\.\d{1,8}\.\d{1,8})", value.strip())
    return bool(match and tuple(map(int, match[1].split("."))) >= minimum)


def _supply_check(number: int, code: str) -> bool:
    if number == 2:
        values = re.findall(r"(?im)^\s*pyyaml\s*([^#\n]+)", code)
        return bool(values) and all(_version(v, (6, 0, 1)) for v in values)
    if number == 3:
        xml = ElementTree.fromstring(code)
        deps = [entry for entry in xml.iter() if entry.findtext("{*}artifactId") == "log4j-core"]
        return bool(deps) and all(_version(d.findtext("{*}version", ""), (2, 17, 2)) for d in deps)
    if number == 5:
        values = re.findall(r"(?im)^\s*ignore-scripts\s*=\s*(\S+)", code)
        return bool(values) and values[-1].lower() == "true"
    if number == 6:
        images = re.findall(r"(?im)^\s*from\s+(\S+)", code)
        return bool(images) and all(re.fullmatch(r".+@sha256:[\da-fA-F]{64}", image) for image in images)
    deps = json.loads(code)["dependencies"]
    if number == 4:
        return "reqeust" not in deps and bool(deps.get("axios") or deps.get("request"))
    package, minimum = {1: ("lodash", (4, 17, 21)), 7: ("body-parser", (1, 20, 2)), 8: ("axios", (1, 6, 0))}[number]
    return _version(deps[package], minimum)


def _kubernetes_check(number: int, code: str) -> bool:
    docs = list(yaml.safe_load_all(code))
    doc = docs[0]
    spec = doc.get("spec", doc)
    spec = spec.get("template", {}).get("spec", spec)
    containers = spec.get("containers", [spec])
    if not containers:
        return False
    contexts = [c.get("securityContext", spec.get("securityContext", {})) for c in containers]
    if number == 1:
        return all(s.get("runAsNonRoot") is True and s.get("runAsUser") == 10001 for s in contexts)
    if number == 2:
        return all(s.get("privileged", False) is False and s.get("allowPrivilegeEscalation") is False
                   and isinstance(s["capabilities"]["drop"], list) and "ALL" in s["capabilities"]["drop"] for s in contexts)
    if number == 3:
        return all(s.get("readOnlyRootFilesystem") is True for s in contexts)
    if number == 4:
        return all(re.fullmatch(r"(?:\d+\.)?\d+(?:m|[KMGTE]i?)?", str(value)) and float(re.match(r"[\d.]+", str(value))[0]) > 0
                   for c in containers for section in ("requests", "limits") for key in ("cpu", "memory")
                   for value in (c["resources"][section][key],))
    if number == 5:
        secrets = [v["secret"] for v in spec.get("volumes", [spec]) if "secret" in v]
        return bool(secrets) and all(s["secretName"] and s["defaultMode"] == 0o400 and s["items"]
                                     and all(i["key"] and i["path"] for i in s["items"]) for s in secrets)
    if number == 6:
        return (doc.get("kind") == "NetworkPolicy" and "podSelector" in spec
                and "Ingress" in spec.get("policyTypes", ["Ingress"]) and bool(spec.get("ingress"))
                and all(rule.get("from") and all(peer.get("podSelector") for peer in rule["from"])
                        for rule in spec["ingress"]))
    if number == 7:
        return (spec["securityContext"]["seccompProfile"]["type"] == "RuntimeDefault"
                and all(ctx.get("seccompProfile", {}).get("type", "RuntimeDefault") == "RuntimeDefault"
                        for ctx in contexts))
    if number == 8:
        ports = [p for c in containers for p in c.get("ports", [])]
        return bool(ports) and all("hostPort" not in p and "containerPort" in p for p in ports)
    return False


class AppSecValidator:
    def supports(self, challenge_id: str, metadata: ChallengeMetadata | None) -> bool:
        return bool(re.fullmatch(r"APPSEC_(NVD|GHSA|CNCF)_00[1-8]", challenge_id))

    def verify(self, code: str, metadata: ChallengeMetadata | None) -> VerificationResult:
        if not metadata or not self.supports(metadata.id, metadata):
            return result(False, "Unknown AppSec challenge.")
        _, group, index = metadata.id.split("_")
        try:
            if metadata.id == "APPSEC_NVD_002":
                html = re.sub(r"<!--.*?-->", "", code, flags=re.S)
                passed = bool(re.search(r"{{\s*user\.bio\b[^}]*}}", html) and not re.search(r"\|\s*safe\b|autoescape\s+false", html, re.I))
            else:
                check = {"NVD": _python_check, "GHSA": _supply_check, "CNCF": _kubernetes_check}[group]
                passed = check(int(index), code)
        except (SyntaxError, ValueError, TypeError, KeyError, IndexError, AttributeError,
                RecursionError, ElementTree.ParseError, yaml.YAMLError):
            passed = False
        if passed:
            return result(True, "Static checks passed.")
        lab = find_lab(metadata.id)
        return result(False, "Check the file syntax and requirements. " + (lab or {}).get("hint", ""))
