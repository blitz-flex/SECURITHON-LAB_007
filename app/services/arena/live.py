import re

import yaml

from app.services.arena.appsec import manifest_identity
from app.services.arena.documents import load_documents
from app.services.arena.python_checks import python_check
from app.services.arena.types import VerificationResult, result
from app.services.challenge_metadata_service import ChallengeMetadata, find_lab


class LiveValidator:
    def supports(self, challenge_id: str, metadata: ChallengeMetadata | None) -> bool:
        return challenge_id.startswith("LIVE_")

    def verify(self, code: str, metadata: ChallengeMetadata | None) -> VerificationResult:
        challenge_id = metadata.id if metadata else ""
        if not code.strip():
            return result(False, "Submit a patch.")

        if challenge_id.startswith("LIVE_REAL_"):
            return self._verify_live_real(code, challenge_id)

        return result(False, "Unknown live challenge. Verification failed closed.")

    def _verify_live_real(self, code: str, challenge_id: str) -> VerificationResult:
        lab = find_lab(challenge_id)
        if not lab or not lab.get("is_live"):
            return result(False, "Unknown live challenge. Verification failed closed.")
        file = lab["file_context"]
        original = "\n".join(line["t"] for line in lab["vulnCode"])
        if code.strip() == original.strip():
            return result(False, lab["task"])
        try:
            passed = _check_scenario(file, code, original)
        except (ValueError, SyntaxError, KeyError, IndexError, RecursionError, MemoryError, TypeError, AttributeError, yaml.YAMLError):
            passed = False
        return result(True, "Static checks passed.") if passed else result(False, lab["task"])


_PYTHON_FILES = {"FlaskSqliHandler.py": 1, "SubprocessExecutor.py": 3, "SsrfMetadataFetcher.py": 7}
# An unclosed quote or comment hides the rest, so no text is scanned twice.
_TOKENS = (r"""(?P<comment>//[^\n]*|/\*.*?(?:\*/|\Z))"""
           r"""|(?P<string>"(?:\\.|[^"\\\n])*+(?:"|\\?)|'(?:\\.|[^'\\\n])*+(?:'|\\?)|`(?:\\.|[^`\\])*+(?:`|\\?))""")
_C_TOKENS = re.compile(_TOKENS, re.S)
_HCL_TOKENS = re.compile(_TOKENS.replace("(?P<comment>", "(?P<comment>#[^\\n]*|"), re.S)
_JAVA_NAMES = re.compile(r"\bclass\s+(\w+)|\b(?:public|private|protected)\s++[\w<>\[\]?,.\s]{1,200}?\b(\w{1,100})\s*\(")
_TF_BLOCKS = re.compile(r'\b(resource\s+"[^"]+"\s+"[^"]+"|backend\s+"[^"]+")')


def _strip(file: str, code: str) -> tuple[str, str]:
    """Return the source without comments, and additionally without string contents."""
    tokens = _HCL_TOKENS if file.endswith(".tf") else _C_TOKENS
    readable = tokens.sub(lambda m: " " if m["comment"] else m[0], code)
    bare = tokens.sub(lambda m: " " if m["comment"] else '""', code)
    return readable, bare


def _keeps_structure(file: str, readable: str, bare: str, original: str) -> bool:
    before, bare_before = _strip(file, original)
    if file.endswith(".java"):
        return ({a or b for a, b in _JAVA_NAMES.findall(bare_before)}
                <= {a or b for a, b in _JAVA_NAMES.findall(bare)})
    if file.endswith(".js"):
        return bool(re.search(r"""app\.get\(\s*['"]/download['"]""", readable))
    return set(_TF_BLOCKS.findall(before)) <= set(_TF_BLOCKS.findall(readable))


def _check_yaml(file: str, code: str, original: str) -> bool:
    config, *others = load_documents(code)
    if others or not isinstance(config, dict) or not manifest_identity(original) <= manifest_identity(code):
        return False
    if file == "config_check.yml":
        return config.get("status") == "secured" and config.get("security_check") == "passed"
    if file == "zero_trust_segments.yaml":
        allowed = [config.get(k) for k in ("allowed_identities", "service_account", "private_cidrs", "allowed_cidrs")]
        return (config.get("segment") == yaml.safe_load(original)["segment"] and config.get("identity_required") is True
                and "0.0.0.0/0" not in str(allowed) and any(allowed))
    spec = config.get("spec", config)
    containers = spec.get("containers", [spec])
    contexts = [c.get("securityContext", {}) for c in containers]
    return bool(contexts) and all(ctx.get("privileged") is False and ctx.get("runAsNonRoot") is True
                                  and ctx.get("allowPrivilegeEscalation", False) is False for ctx in contexts)


def _check_scenario(file: str, code: str, original: str) -> bool:
    if file in _PYTHON_FILES:
        return python_check(_PYTHON_FILES[file], code, original)
    if file in {"K8sHardenedPod.yaml", "config_check.yml", "zero_trust_segments.yaml"}:
        return _check_yaml(file, code, original)

    readable, bare = _strip(file, code)
    if re.search(r"\b(if|while)\s*\(\s*false\b", bare) or not _keeps_structure(file, readable, bare, original):
        return False
    text = readable.lower()
    compact = re.sub(r"\s+", "", text)
    calls = re.sub(r"\s+", "", bare.lower())
    if file == "TeamCityAuthDeserializer.java":
        return "setobjectinputfilter(" in calls or ("readobject(" not in calls and "readvalue(" in calls)
    if file == "TomcatFileUploadServlet.java":
        return ("tolowercase(" in calls and all(f'"{ext}"' in text for ext in (".jsp", ".jspx", ".jspf"))
                and ("senderror(" in calls or "throw" in calls))
    if file == "Log4jLookupHandler.java":
        return ".lookup(" in calls and ('startswith("java:")' in compact or '.lookup("java:' in compact)
    if file == "SpringDataQueryController.java":
        return "select" in text and ":name" in text and "setparameter(" in calls and "+name" not in calls
    if file == "ExpressPathSanitizer.js":
        return "path.basename(" in calls and ("path.join(" in calls or "path.resolve(" in calls)
    if file == "IamLeastPrivilege.tf":
        return all(k in calls and k + '"*"' not in compact for k in ("principal=", "action="))
    if file == "cloud_native_config.tf":
        return "cidr_blocks" in calls and "0.0.0.0/0" not in text and 'public_control_plane="true"' not in compact
    if file == "iam_secret_policy.tf":
        return ("iam" in text and "hardcoded_secret" not in text and '="*"' not in compact
                and any(t in text for t in ("secretsmanager", "vault", "kms", "ssm_parameter")))
    if file == "terraform_state_backend.tf":
        return "encrypt=true" in calls and ("dynamodb_table=" in calls or "use_lockfile=true" in calls)
    return False
