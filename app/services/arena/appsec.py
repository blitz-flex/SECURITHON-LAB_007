"""Static checks for the curated exercises. Never run a student's submission."""
from __future__ import annotations

import json
import re
from xml.etree import ElementTree

import yaml

from app.services.arena.documents import load_documents
from app.services.arena.python_checks import python_check
from app.services.arena.types import INDENT, VerificationResult, result
from app.services.challenge_metadata_service import ChallengeMetadata, find_lab


def _version(value: str, minimum: tuple[int, ...]) -> bool:
    match = re.fullmatch(r"(?:[~^]|>=|==)?\s*(\d{1,8}\.\d{1,8}\.\d{1,8})", value.strip())
    return bool(match and tuple(map(int, match[1].split("."))) >= minimum)


def _requirement_names(text: str) -> set[str]:
    return {name.lower() for name in re.findall(rf"(?m)^{INDENT}([A-Za-z][\w.-]*)\s*(?:[=<>~!]=?)", text)}


def _instructions(dockerfile: str) -> set[str]:
    return {line.strip() for line in dockerfile.splitlines()
            if line.strip() and not line.strip().lower().startswith(("#", "from "))}


def _supply_check(number: int, code: str, original: str) -> bool:
    """A fixed manifest is still the same project, not a one-line stub."""
    if number == 2:
        values = re.findall(rf"(?im)^{INDENT}pyyaml\s*([^#\n]+)", code)
        return (_requirement_names(original) <= _requirement_names(code)
                and bool(values) and all(_version(v, (6, 0, 1)) for v in values))
    if number == 3:
        xml = ElementTree.fromstring(code)
        deps = [entry for entry in xml.iter() if entry.findtext("{*}artifactId") == "log4j-core"]
        return bool(deps) and all(
            d.findtext("{*}groupId") == "org.apache.logging.log4j"
            and _version(d.findtext("{*}version", ""), (2, 17, 2)) for d in deps)
    if number == 5:
        values = re.findall(rf"(?im)^{INDENT}ignore-scripts\s*=\s*(\S+)", code)
        return bool(re.search(rf"(?im)^{INDENT}engine-strict\s*=", code)) and bool(values) and values[-1].lower() == "true"
    if number == 6:
        images = re.findall(rf"(?im)^{INDENT}from\s+(\S+)", code)
        return (_instructions(original) <= _instructions(code) and bool(images)
                and all(re.fullmatch(r"node:[\w.-]+@sha256:[\da-fA-F]{64}", image) for image in images))
    deps = json.loads(code)["dependencies"]
    if not set(json.loads(original)["dependencies"]) - {"reqeust"} <= set(deps):
        return False
    if number == 4:
        return "reqeust" not in deps and bool(deps.get("axios") or deps.get("request"))
    package, minimum = {1: ("lodash", (4, 17, 21)), 7: ("body-parser", (1, 20, 2)), 8: ("axios", (1, 6, 0))}[number]
    return _version(deps[package], minimum)


def manifest_identity(text: str) -> set[tuple[str, str]]:
    """Kinds, images and container names that a fixed manifest must still describe."""
    found: set[tuple[str, str]] = set()

    def walk(node):
        if isinstance(node, dict):
            for key in ("kind", "image"):
                if isinstance(node.get(key), str):
                    found.add((key, node[key]))
            for container in node.get("containers") or []:
                if isinstance(container, dict) and "name" in container:
                    found.add(("container", str(container["name"])))
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    for document in load_documents(text):
        walk(document)
    return found


def _kubernetes_check(number: int, code: str, original: str) -> bool:
    if not manifest_identity(original) <= manifest_identity(code):
        return False
    docs = load_documents(code)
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
        return bool(secrets) and all(s["secretName"] and s["defaultMode"] == 0o400
                                     and all(i["key"] and i["path"] for i in s.get("items", [])) for s in secrets)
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


def _without_comments(html: str) -> str:
    """Drop HTML and Jinja comments in one pass; an unclosed one hides the rest of the file."""
    kept, position = [], 0
    for opening in re.finditer(r"<!--|{#", html):
        if opening.start() < position:
            continue
        kept.append(html[position:opening.start()])
        closing = "-->" if opening[0] == "<!--" else "#}"
        end = html.find(closing, opening.end())
        if end < 0:
            return "".join(kept)
        position = end + len(closing)
    return "".join(kept) + html[position:]


def _template_check(code: str, original: str) -> bool:
    html = _without_comments(code)
    used = r"{{\s*(user\.\w+)"
    return (set(re.findall(used, original)) <= set(re.findall(used, html))
            and not re.search(r"\|\s*safe\b|autoescape\s+false|Markup\(", html, re.I))


class AppSecValidator:
    def supports(self, challenge_id: str, metadata: ChallengeMetadata | None) -> bool:
        return bool(re.fullmatch(r"APPSEC_(NVD|GHSA|CNCF)_00[1-8]", challenge_id))

    def verify(self, code: str, metadata: ChallengeMetadata | None) -> VerificationResult:
        if not metadata or not self.supports(metadata.id, metadata):
            return result(False, "Unknown AppSec challenge.")
        lab = find_lab(metadata.id)
        if not lab:
            return result(False, "Unknown AppSec challenge.")
        original = "\n".join(line["t"] for line in lab["vulnCode"])
        _, group, index = metadata.id.split("_")
        try:
            if metadata.id == "APPSEC_NVD_002":
                passed = _template_check(code, original)
            else:
                check = {"NVD": python_check, "GHSA": _supply_check, "CNCF": _kubernetes_check}[group]
                passed = check(int(index), code, original)
        except (SyntaxError, ValueError, TypeError, KeyError, IndexError, AttributeError,
                RecursionError, MemoryError, ElementTree.ParseError, yaml.YAMLError):
            passed = False
        if passed:
            return result(True, "Static checks passed.")
        return result(False, "Check the file syntax and requirements, and keep the rest of the file. " + lab.get("hint", ""))
