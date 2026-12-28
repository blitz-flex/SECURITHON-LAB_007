import yaml

from appsec_fixes import LIVE_SQL_FIX
from app.services.arena.registry import verify_patch


def _verify(challenge_id, code):
    result = verify_patch(challenge_id, code)
    return result.success, result.message


def test_live_validator_pass_and_fail(live_sql):
    assert _verify(live_sql, LIVE_SQL_FIX)[0] is True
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

    scenarios = [*infrasec._KEYWORD_SCENARIOS, *infrasec._TRACK_SCENARIOS.values(), infrasec._DEFAULT_SCENARIO]
    originals = {s["file"]: "\n".join(s["code"]) for s in scenarios}

    def patched(file, *pairs):
        source = originals[file]
        for old, new in pairs:
            assert old in source, (file, old)
            source = source.replace(old, new)
        return source

    fixes = {
        "FlaskSqliHandler.py": LIVE_SQL_FIX,
        "SubprocessExecutor.py": "import subprocess\nALLOWED = {'date': ['date']}\n\ndef run_cmd(cmd):\n    subprocess.run(ALLOWED[cmd], shell=False)",
        "SsrfMetadataFetcher.py": patched("SsrfMetadataFetcher.py", (
            "    resp = requests.get(target_url) # VULNERABLE: Unfiltered SSRF Proxy",
            "    addr = ipaddress.ip_address(socket.gethostbyname(urlparse(target_url).hostname))\n"
            "    if not addr.is_global:\n        return 'blocked', 400\n    resp = requests.get(target_url)")),
        "TeamCityAuthDeserializer.java": patched("TeamCityAuthDeserializer.java", (
            "Object obj = ois.readObject();", "ois.setObjectInputFilter(filter);\n                Object obj = ois.readObject();")),
        "TomcatFileUploadServlet.java": patched("TomcatFileUploadServlet.java", (
            'if (filename.toLowerCase().endsWith(".jsp")',
            'String lower = filename.toLowerCase();\n        if (lower.endsWith(".jspx") || lower.endsWith(".jspf") || lower.endsWith(".jsp")')),
        "Log4jLookupHandler.java": patched("Log4jLookupHandler.java", ('startsWith("jndi:")', 'startsWith("java:")')),
        "SpringDataQueryController.java": patched("SpringDataQueryController.java", (
            "u.username = '\" + name + \"'\";", "u.username = :name\";"),
            ("createQuery(jql);", 'createQuery(jql).setParameter("name", name);')),
        "ExpressPathSanitizer.js": patched("ExpressPathSanitizer.js", (
            "path.join(BASE_DIR, filename);", "path.join(BASE_DIR, path.basename(filename));")),
        "IamLeastPrivilege.tf": patched("IamLeastPrivilege.tf", (
            'Action = "*"', 'Action = "s3:GetObject"'), ('Principal = "*"', 'Principal = "arn:aws:iam::123456789012:role/Reader"')),
        "K8sHardenedPod.yaml": patched("K8sHardenedPod.yaml", (
            "privileged: true", "privileged: false\n      runAsNonRoot: true")),
        "config_check.yml": "status: secured\nsecurity_check: passed",
        "cloud_native_config.tf": patched("cloud_native_config.tf", ("0.0.0.0/0", "10.0.0.0/24"), ('"true"', '"false"')),
        "iam_secret_policy.tf": 'resource "aws_iam_policy" "app" {\n  policy = jsonencode({ Action = "secretsmanager:GetSecretValue", Resource = var.secret_arn })\n}',
        "zero_trust_segments.yaml": patched("zero_trust_segments.yaml", ("0.0.0.0/0", "10.0.0.0/24"), ("identity_required: false", "identity_required: true")),
        "terraform_state_backend.tf": patched("terraform_state_backend.tf", (
            "encrypt = false", "encrypt = true"), ("# Configure state locking here", "use_lockfile = true")),
    }
    assert set(fixes) == set(originals)
    for file, original in originals.items():
        assert not _check_scenario(file, original, original), file
        assert _check_scenario(file, fixes[file], original), file
        for cheat in ("unrelated", "// fixed\n" + original, "# fixed\n" + original):
            try:
                assert not _check_scenario(file, cheat, original), (file, cheat)
            except (SyntaxError, ValueError, yaml.YAMLError):
                pass
