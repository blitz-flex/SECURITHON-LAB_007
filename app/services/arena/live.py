import re

import yaml

from app.services.arena.appsec import _python_check
from app.services.arena.types import VerificationResult, result
from app.services.challenge_metadata_service import ChallengeMetadata, find_lab


class LiveValidator:
    def supports(self, challenge_id: str, metadata: ChallengeMetadata | None) -> bool:
        return challenge_id.startswith("LIVE_")

    def verify(self, code: str, metadata: ChallengeMetadata | None) -> VerificationResult:
        challenge_id = metadata.id if metadata else ""
        lowered = code.lower()
        if not code.strip():
            return result(False, "Submit a patch.")

        if challenge_id == "LIVE_0":
            if "unsafe=True" in code:
                return result(False, "Attack Success! AI model context remains vulnerable to injection.")
            return result(True, "Defense Active. Neural stream sanitized.")

        if challenge_id == "LIVE_1":
            if "2025.1" in code:
                return result(False, "Attack Success! Vulnerable PQC algorithm version detected.")
            return result(True, "Defense Active. Quantum-safe integrity verified.")

        if challenge_id == "LIVE_2":
            if "NODE_STATE.update" in code and "lock" not in lowered:
                return result(False, "Attack Success! Race condition in mesh node sync still exploitable.")
            return result(True, "Defense Active. Atomic mesh synchronization enforced.")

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
            passed = _check_scenario(file, code)
        except (ValueError, SyntaxError, RecursionError, TypeError, AttributeError, yaml.YAMLError):
            passed = False
        return result(True, "Static checks passed.") if passed else result(False, lab["task"])


def _check_scenario(file: str, code: str) -> bool:
    if file == "FlaskSqliHandler.py":
        return _python_check(1, code)
    if file == "SubprocessExecutor.py":
        return _python_check(3, code)
    if file == "SsrfMetadataFetcher.py":
        return _python_check(7, code)

    text = re.sub(r"(?m)^\s*//.*$|\s+#.*$|^#.*$|\s+//.*$", "", code).lower()
    compact = re.sub(r"\s+", "", text)
    if file == "TeamCityAuthDeserializer.java":
        return ("setobjectinputfilter(" in compact or ("readobject(" not in compact and "readvalue(" in compact))
    if file == "TomcatFileUploadServlet.java":
        return ("tolowercase(" in compact and all(ext in text for ext in (".jsp", ".jspx", ".jspf"))
                and ("senderror(" in compact or "throw " in text))
    if file == "Log4jLookupHandler.java":
        return ".lookup(" in compact and ('startswith("java:")' in compact or '.lookup("java:' in compact)
    if file == "SpringDataQueryController.java":
        return "select" in text and ":name" in text and "setparameter(" in compact and "+name" not in compact
    if file == "ExpressPathSanitizer.js":
        return "path.basename(" in compact and ("path.join(" in compact or "path.resolve(" in compact)
    if file == "IamLeastPrivilege.tf":
        return all(k in compact and k + '"*"' not in compact for k in ("principal=", "action="))
    if file in {"K8sHardenedPod.yaml", "config_check.yml", "zero_trust_segments.yaml"}:
        config = yaml.safe_load(code)
        if not isinstance(config, dict):
            return False
        if file == "config_check.yml":
            return config.get("status") == "secured" and config.get("security_check") == "passed"
        if file == "zero_trust_segments.yaml":
            return (config.get("identity_required") is True and "0.0.0.0/0" not in text
                    and any(config.get(k) for k in ("allowed_identities", "service_account", "private_cidrs", "allowed_cidrs")))
        spec = config.get("spec", config)
        containers = spec.get("containers", [spec])
        contexts = [c.get("securityContext", {}) for c in containers]
        return bool(contexts) and all(ctx.get("privileged") is False and ctx.get("runAsNonRoot") is True
                                      and ctx.get("allowPrivilegeEscalation", False) is False for ctx in contexts)
    if file == "cloud_native_config.tf":
        return "cidr_blocks" in text and "0.0.0.0/0" not in text and 'public_control_plane="true"' not in compact
    if file == "iam_secret_policy.tf":
        return ("iam" in text and "hardcoded_secret" not in text and '="*"' not in compact
                and any(t in text for t in ("secretsmanager", "vault", "kms", "ssm_parameter")))
    if file == "terraform_state_backend.tf":
        return "encrypt=true" in compact and ("dynamodb_table=" in compact or "use_lockfile=true" in compact)
    return False
