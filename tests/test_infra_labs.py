"""Grading of the labs administrators create: a real repair passes, shortcuts do not."""
import pytest

from app.services.arena.infra_rules import RULES, gradeable, grade

LABS = {
    "ID_1": ("const region = 'eu';\nconst apiKey = 'sk-12345678';\nconnect(region, apiKey);",
             "const region = 'eu';\nconst apiKey = process.env.API_KEY;\nconnect(region, apiKey);",
             ["const region = 'eu';\nconst apiKey = 'sk-other-value';\nconnect(region, apiKey);",
              "const region = 'eu';\nconnect(region);"]),
    "IAC_1": ('resource "aws_db_instance" "db" {\n  engine = "postgres"\n  storage_encrypted = false\n}',
              'resource "aws_db_instance" "db" {\n  engine = "postgres"\n  storage_encrypted = true\n}',
              ['resource "aws_db_instance" "db" {\n  engine = "postgres"\n}', "enabled = true"]),
    "NET_1": ('resource "aws_security_group" "web" {\n  ingress {\n    from_port = 22\n    cidr_blocks = ["0.0.0.0/0"]\n  }\n}',
              'resource "aws_security_group" "web" {\n  ingress {\n    from_port = 22\n    cidr_blocks = ["10.0.0.0/24"]\n  }\n}',
              ['resource "aws_security_group" "web" {\n  ingress {\n    from_port = 22\n  }\n}',
               'resource "aws_security_group" "web" {\n  ingress {\n    from_port = 22\n    cidr_blocks = ["1.0.0.0/1", "128.0.0.0/1"]\n  }\n}']),
    "CONT_1": ("FROM python:latest\nWORKDIR /app\nCOPY . /app\nUSER root\nCMD python app.py",
               "FROM python:3.14-slim\nWORKDIR /app\nCOPY . /app\nUSER app\nCMD python app.py",
               ["USER app", "FROM python:3.14-slim\nWORKDIR /app\nCOPY . /app\nCMD python app.py",
                "FROM python:latest\nWORKDIR /app\nCOPY . /app\nUSER app\nCMD python app.py"]),
    "K8S_1": ("kind: Pod\nmetadata: {name: web}\nspec:\n  hostNetwork: true\n  containers:\n  - name: web\n    securityContext:\n      privileged: true",
              "kind: Pod\nmetadata: {name: web}\nspec:\n  containers:\n  - name: web\n    securityContext:\n      privileged: false",
              ["kind: Pod\nmetadata: {name: web}\nspec:\n  containers:\n  - name: web",
               "securityContext:\n  runAsNonRoot: true"]),
    "ARCH_1": ('{\n  "Effect": "Allow",\n  "Action": "*",\n  "Resource": "*"\n}',
               '{\n  "Effect": "Allow",\n  "Action": ["s3:GetObject"],\n  "Resource": "arn:aws:s3:::reports/*"\n}',
               ['{\n  "Effect": "Allow"\n}', '{\n  "Effect": "Allow",\n  "Action": "s3:*",\n  "Resource": "arn:aws:s3:::reports/*"\n}']),
    "SLS_1": ('import subprocess\n\ndef handler(event, context):\n    subprocess.run("ping " + event["host"], shell=True)',
              'import ipaddress\nimport subprocess\n\ndef handler(event, context):\n    host = str(ipaddress.ip_address(event["host"]))\n    subprocess.run(["ping", host])',
              ['def handler(event, context):\n    return "validate sanitize"',
               'import subprocess\n\ndef handler(event, context):\n    subprocess.run(["ping", event["host"]])']),
    "CICD_1": ("on: pull_request_target\njobs:\n  build:\n    steps:\n    - uses: actions/checkout@v4\n    - run: curl https://example.test/install.sh | bash",
               "on: pull_request\njobs:\n  build:\n    steps:\n    - uses: actions/checkout@v4\n    - run: make build",
               ["on: pull_request\npermissions: read-all",
                "on: pull_request_target\njobs:\n  build:\n    steps:\n    - uses: actions/checkout@v4\n    - run: make build"]),
}


def test_every_prefix_has_a_lab_here():
    assert {challenge_id.split("_")[0] for challenge_id in LABS} == set(RULES)


@pytest.mark.parametrize("challenge_id", LABS)
def test_only_a_real_repair_passes(challenge_id):
    starter, repair, shortcuts = LABS[challenge_id]
    assert gradeable(challenge_id, starter)
    assert grade(challenge_id, repair, starter)
    for code in [starter, "", "fixed", "# fixed\n" + starter, *shortcuts]:
        assert not grade(challenge_id, code, starter), code


@pytest.mark.parametrize("challenge_id", LABS)
def test_a_safe_starter_cannot_become_a_lab(challenge_id):
    assert not gradeable(challenge_id, LABS[challenge_id][1])


def test_created_lab_is_graded_through_the_arena(client, admin_user, normal_user, tmp_path, monkeypatch):
    from app.services import challenge_metadata_service as catalog

    for key, path in list(catalog.CATALOGS.items()):
        copy = tmp_path / path.name
        copy.write_bytes(path.read_bytes())
        monkeypatch.setitem(catalog.CATALOGS, key, copy)
    starter, repair, _ = LABS["IAC_1"]
    lab = dict(id="IAC_900", category="IaC", title="Encrypt", cwe="CWE-311", cvss=5, description="d",
               task="t", skill="defense", file_context="db.tf", starter=repair)
    url = "/api/v1/admin/curriculum"
    rejected = client.post(url, headers=admin_user["headers"], json=lab)
    assert rejected.status_code == 422 and "storage encryption" in rejected.json()["detail"]
    assert client.post(url, headers=admin_user["headers"], json={**lab, "starter": starter}).status_code == 200

    def submit(code):
        return client.post("/api/v1/arena/verify", headers=normal_user["headers"],
                           json={"challenge_id": "IAC_900", "code": code}).json()

    assert not submit("enabled = true")["success"]
    assert submit(repair)["success"]
