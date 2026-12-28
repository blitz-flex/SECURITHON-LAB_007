from app.services.arena.registry import get_validator, verify_patch
from app.services.challenge_metadata_service import ChallengeMetadata


def _verify(challenge_id, code):
    result = verify_patch(challenge_id, code)
    return result.success, result.message


def _check(challenge_id, code):
    """Run the validator an admin-created lab with this id would use."""
    metadata = ChallengeMetadata(challenge_id, "medium")
    result = get_validator(challenge_id, metadata).verify(code, metadata)
    return result.success, result.message


def test_iac_validator_pass_and_fail():
    assert _check("IAC_1", "resource \"x\" \"y\" { encrypted = true }")[0] is True
    assert _check("IAC_1", "resource \"x\" \"y\" { encrypted = false }")[0] is False


def test_network_validator_pass_and_fail():
    assert _check("NET_1", "cidr_blocks = [\"10.0.0.0/24\"]")[0] is True
    assert _check("NET_1", "cidr_blocks = [\"0.0.0.0/0\"]")[0] is False


def test_identity_validator_pass_and_fail():
    assert _check("ID_1", "secret = os.environ['SECRET']")[0] is True
    assert _check("ID_1", "secret = 'HARDCODED_SECRET_VALUE'")[0] is False


def test_container_validator_pass_and_fail():
    assert _check("CONT_1", "USER app\nCOPY . /app")[0] is True
    assert _check("CONT_1", "USER root\nCOPY . /app")[0] is False


def test_kubernetes_validator_pass_and_fail():
    assert _check("K8S_1", "securityContext:\n  runAsNonRoot: true")[0] is True
    assert _check("K8S_1", "securityContext:\n  runAsUser: 0")[0] is False


def test_cloud_architecture_validator_pass_and_fail():
    assert _check("ARCH_1", '{"Action": "s3:GetObject", "Resource": "arn"}')[0] is True
    assert _check("ARCH_1", '{"Action": "*", "Resource": "*"}')[0] is False


def test_serverless_validator_pass_and_fail():
    assert _check("SLS_1", "validate(event['name']); subprocess.run(cmd)")[0] is True
    assert _check("SLS_1", "subprocess.run(event['name'])")[0] is False


def test_cicd_validator_pass_and_fail():
    assert _check("CICD_1", "on: [pull_request]\npermissions: read-all")[0] is True
    assert _check("CICD_1", "on: pull_request_target\nrun: curl http://x | bash")[0] is False


def test_live_validator_pass_and_fail(live_sql):
    assert _verify(live_sql, 'cursor.execute("SELECT * FROM users WHERE id = ?", (user_id,))')[0] is True
    assert _verify(live_sql, "query = f\"SELECT * FROM users WHERE id = '{user_id}'\"")[0] is False


def test_unknown_challenge_fails_closed():
    success, message = _verify("UNKNOWN_1", "secure = true")
    assert success is False
    assert "failed closed" in message


def test_live_unknown_and_incomplete_submissions(live_sql):
    for invalid in ("", "fixed", "# SQLi query fixed", 'cursor.execute("SELECT * FROM logs")'):
        assert not _verify(live_sql, invalid)[0]
    for unknown in ("LIVE_REAL_100", "LIVE_REAL_abc", "LIVE_REAL_CVE-2026-9999"):
        assert not _verify(unknown, 'cursor.execute("SELECT * FROM logs WHERE id = ?", (id,))')[0]


def test_all_live_scenarios_match_static_checks():
    from app.api.v1.endpoints import infrasec
    from app.services.arena.live import _check_scenario

    fixes = {
        "FlaskSqliHandler.py": 'cursor.execute("SELECT id FROM users WHERE id = ?", (user_id,))',
        "SubprocessExecutor.py": 'if name in allowed:\n    subprocess.run(allowed[name], shell=False)',
        "SsrfMetadataFetcher.py": 'addr = socket.gethostbyname(host)\nif not ipaddress.ip_address(addr).is_global:\n    raise ValueError()',
        "TeamCityAuthDeserializer.java": "stream.setObjectInputFilter(filter);",
        "TomcatFileUploadServlet.java": 'String name = filename.toLowerCase();\nif (name.endsWith(".jsp") || name.endsWith(".jspx") || name.endsWith(".jspf")) throw new IOException();',
        "Log4jLookupHandler.java": 'if (key.startsWith("java:")) return ctx.lookup(key);',
        "SpringDataQueryController.java": 'em.createQuery("SELECT u FROM User u WHERE u.name = :name").setParameter("name", name);',
        "ExpressPathSanitizer.js": "const file = path.join(base, path.basename(requested));",
        "IamLeastPrivilege.tf": 'Principal = "arn:aws:iam::123456789012:role/Reader"\nAction = "s3:GetObject"',
        "K8sHardenedPod.yaml": "securityContext:\n  privileged: false\n  runAsNonRoot: true",
        "config_check.yml": "status: secured\nsecurity_check: passed",
        "cloud_native_config.tf": 'cidr_blocks = ["10.0.0.0/24"]\npublic_control_plane = "false"',
        "iam_secret_policy.tf": 'resource "aws_iam_policy" "app" { policy = jsonencode({ Action = "secretsmanager:GetSecretValue", Resource = var.secret_arn }) }',
        "zero_trust_segments.yaml": 'identity_required: true\nallowed_cidrs: ["10.0.0.0/24"]',
        "terraform_state_backend.tf": 'encrypt = true\nuse_lockfile = true',
    }
    scenarios = [*infrasec._KEYWORD_SCENARIOS, *infrasec._TRACK_SCENARIOS.values(), infrasec._DEFAULT_SCENARIO]
    assert set(fixes) == {s["file"] for s in scenarios}
    for scenario in scenarios:
        file = scenario["file"]
        assert not _check_scenario(file, "\n".join(scenario["code"])), file
        assert not _check_scenario(file, "unrelated"), file
        assert _check_scenario(file, fixes[file]), file
