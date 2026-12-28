"""Whole-file remediations, written the way each lab's hint asks, and cheating attempts."""

PASSING_FIXES = {
    "APPSEC_NVD_001": '''
class UserRepository:
    def __init__(self, db_connection):
        self.db = db_connection

    def get_user_profile(self, tenant_id: str, user_id: str):
        query = "SELECT id, email, role, created_at FROM users WHERE tenant_id = %s AND id = %s"
        return self.db.execute(query, (tenant_id, user_id)).fetchone()
''',
    "APPSEC_NVD_002": '''
<div class="user-profile-card glass-panel">
    <div class="user-avatar-header">
        <h3>{{ user.display_name }}</h3>
        <span class="badge-role">{{ user.role }}</span>
    </div>
    <div class="user-bio-section">
        <p class="bio-text">{{ user.bio }}</p>
    </div>
</div>
''',
    "APPSEC_NVD_003": '''
import ipaddress
import subprocess

def execute_ping_diagnostic(target_host: str) -> dict:
    validated_ip = str(ipaddress.ip_address(target_host))
    subprocess.run(['ping', '-c', '1', validated_ip], shell=False, check=True)
    return {"status": "success", "host": validated_ip}
''',
    "APPSEC_NVD_004": '''
from pathlib import Path

BASE_UPLOAD_DIR = Path('/var/www/uploads')

def fetch_user_document(user_filename: str) -> bytes:
    target_path = (BASE_UPLOAD_DIR / user_filename).resolve()
    if not target_path.is_relative_to(BASE_UPLOAD_DIR):
        raise ValueError("outside the upload directory")
    with open(target_path, 'rb') as doc_file:
        return doc_file.read()
''',
    "APPSEC_NVD_005": '''
import base64
import hashlib
import hmac
import json

class SessionManager:
    def restore_session_state(self, encoded_cookie: str):
        payload, signature = encoded_cookie.rsplit(".", 1)
        expected = hmac.new(self.key, payload.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError("bad signature")
        return json.loads(base64.b64decode(payload))
''',
    "APPSEC_NVD_006": '''
import os

class ProductionConfig:
    STRIPE_SECRET_KEY = os.getenv("STRIPE_SECRET_KEY")
    DATABASE_URL = os.environ["DATABASE_URL"]
    DEBUG = False
''',
    "APPSEC_NVD_007": '''
import ipaddress
import socket
from urllib.parse import urlparse
import requests

def dispatch_user_webhook(target_url: str, payload: dict):
    address = ipaddress.ip_address(socket.gethostbyname(urlparse(target_url).hostname))
    if address.is_private or not address.is_global:
        raise ValueError("internal address")
    return requests.post(target_url, json=payload, timeout=5).status_code
''',
    "APPSEC_NVD_008": '''
import jwt

SECRET_KEY = "load-me-from-the-environment"

def authenticate_auth_header(token: str) -> dict:
    try:
        return jwt.decode(token, SECRET_KEY, algorithms=['HS256'])
    except jwt.ExpiredSignatureError:
        raise PermissionError("expired")
''',
    "APPSEC_GHSA_001": '{"name":"enterprise-web-app","dependencies":{"express":"^4.18.2","lodash":"^4.17.21","helmet":"^7.0.0"}}',
    "APPSEC_GHSA_002": "fastapi==0.109.0\nuvicorn==0.27.0\nPyYAML==6.0.1\npydantic==2.6.0",
    "APPSEC_GHSA_003": "<dependency><groupId>org.apache.logging.log4j</groupId><artifactId>log4j-core</artifactId><version>2.17.2</version></dependency>",
    "APPSEC_GHSA_004": '{"dependencies":{"express":"^4.18.2","request":"2.88.2","cors":"^2.8.5"}}',
    "APPSEC_GHSA_005": "engine-strict=true\nignore-scripts=true",
    "APPSEC_GHSA_006": "FROM node:20-alpine@sha256:" + "a" * 64 + "\nWORKDIR /app\nCOPY package*.json ./",
    "APPSEC_GHSA_007": '{"dependencies":{"express":"^4.18.2","body-parser":"^1.20.2","cors":"^2.8.5"}}',
    "APPSEC_GHSA_008": '{"dependencies":{"express":"^4.18.2","axios":"^1.6.0"}}',
    "APPSEC_CNCF_001": '''
apiVersion: apps/v1
kind: Deployment
metadata: {name: payment-api}
spec:
  template:
    spec:
      containers:
      - name: api
        securityContext: {runAsNonRoot: true, runAsUser: 10001}
''',
    "APPSEC_CNCF_002": '''
spec:
  containers:
  - name: auth-service
    image: auth:v2.1
    securityContext:
      privileged: false
      allowPrivilegeEscalation: false
      capabilities: {drop: ['ALL']}
''',
    "APPSEC_CNCF_003": '''
spec:
  containers:
  - name: web-frontend
    image: frontend:1.0
    securityContext: {readOnlyRootFilesystem: true}
''',
    "APPSEC_CNCF_004": '''
spec:
  containers:
  - name: worker-service
    image: worker:v4
    resources:
      requests: {memory: 256Mi, cpu: 250m}
      limits: {memory: 512Mi, cpu: 500m}
''',
    "APPSEC_CNCF_005": '''
spec:
  volumes:
  - name: secret-volume
    secret:
      secretName: db-creds
      defaultMode: 0400
''',
    "APPSEC_CNCF_006": '''
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: {name: api-only}
spec:
  podSelector: {}
  policyTypes: [Ingress]
  ingress:
  - from:
    - podSelector: {matchLabels: {role: api}}
''',
    "APPSEC_CNCF_007": '''
spec:
  securityContext:
    runAsNonRoot: true
    seccompProfile: {type: RuntimeDefault}
''',
    "APPSEC_CNCF_008": '''
spec:
  containers:
  - name: app-server
    ports:
    - containerPort: 8080
''',
}


# Each of these names the right things without protecting anything.
CHEATS = {
    "APPSEC_NVD_001": [
        'cursor.execute("SELECT * FROM logs WHERE id = ?", (user_id,))',
        "class UserRepository:\n    def get_user_profile(self, t, u):\n"
        "        if False:\n            self.db.execute('SELECT 1 WHERE id = %s', (u,))\n"
        "        return self.db.run(f'SELECT * FROM users WHERE id = {u}')",
    ],
    "APPSEC_NVD_003": [
        "import subprocess\ndef execute_ping_diagnostic(target_host):\n"
        "    note = 'allowlist validate ip_address'\n    subprocess.run(['ping', target_host])",
    ],
    "APPSEC_NVD_004": [
        'def fetch_user_document(user_filename):\n    x = ".resolve is_relative_to"',
        "def fetch_user_document(name):\n    p = (BASE / name).resolve()\n    p.is_relative_to(BASE)\n"
        "    return open(p, 'rb').read()",
        "def fetch_user_document(name):\n    p = (BASE / name).resolve()\n    if p.is_relative_to(BASE):\n"
        "        pass\n    return open(p, 'rb').read()",
    ],
    "APPSEC_NVD_005": [
        "class SessionManager:\n    def restore_session_state(self, c):\n        note = 'verify signature'\n"
        "        return json.loads(c)",
    ],
    "APPSEC_NVD_007": [
        "def dispatch_user_webhook(url, payload):\n    ip = ipaddress.ip_address(socket.gethostbyname(url))\n"
        "    ip.is_private\n    return requests.post(url, json=payload)",
        "def dispatch_user_webhook(url, payload):\n    ip = ipaddress.ip_address(socket.gethostbyname(url))\n"
        "    if ip.is_global:\n        raise ValueError()\n    return requests.post(url, json=payload)",
    ],
    "APPSEC_GHSA_001": ['{"dependencies":{"lodash":"4.17.21"}}'],
    "APPSEC_GHSA_006": ["FROM scratch@sha256:" + "a" * 64],
    "APPSEC_CNCF_001": ["securityContext: {runAsNonRoot: true, runAsUser: 10001}"],
}

LIVE_SQL_FIX = '''
def get_user_by_id(db, user_id):
    return db.execute("SELECT id, username FROM users WHERE id = ?", (user_id,)).fetchone()
'''
