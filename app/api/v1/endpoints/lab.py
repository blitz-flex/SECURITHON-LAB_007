"""
SECURATION LAB — Live Lab Endpoint
===================================
REST API to start, stop, and monitor dual-container labs.

POST /api/v1/lab/start         { "challenge_id": "sqli_basic" }
POST /api/v1/lab/stop          { "session_id": "..." }
GET  /api/v1/lab/status/{session_id}
GET  /api/v1/lab/challenges    → list of available challenges
"""
import uuid
import logging
from fastapi import APIRouter, HTTPException, Depends
from app.api.deps import get_current_user
from app.core.sandbox import sandbox_manager
from app.models.user import User
from app.services.challenge_metadata_service import find_lab
from app.services.plans import free_lab_ids, has_pro
from pydantic import BaseModel


router = APIRouter()
logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────
# Challenge Registry
# ─────────────────────────────────────────────────────────────
CHALLENGE_REGISTRY = {
    "sqli_basic": {
        "id":          "sqli_basic",
        "title":       "SQL Injection — UserLookup API",
        "category":    "Web Security",
        "difficulty":  "Medium",
        "description": (
            "A web API exposes a /user endpoint that builds SQL queries "
            "using string interpolation. Extract the admin password using "
            "a UNION-based SQL injection."
        ),
        "objectives": [
            "Enumerate the users table",
            "Perform a UNION-based injection to retrieve all passwords",
            "Capture the admin flag: FLAG{...}",
        ],
        "hints": [
            "The target endpoint is /user?name= (accessible on the target machine)",
            "Try: ?name=' OR '1'='1 to bypass filters",
            "UNION SELECT syntax: ' UNION SELECT 1,username||':'||password,role FROM users--",
        ],
        "tools": ["curl", "python3"],
        "target_port": 5000,
    },
    "cmdi_basic": {
        "id":          "cmdi_basic",
        "title":       "Command Injection — PingUtil API",
        "category":    "Infrastructure",
        "difficulty":  "Critical",
        "description": (
            "A 'ping utility' web service passes user input directly to "
            "the shell via subprocess. Exploit command injection to read "
            "the flag from the filesystem."
        ),
        "objectives": [
            "Confirm the command injection with a harmless payload",
            "Use command injection to read /tmp/flag.txt on the target",
            "Capture the flag: FLAG{...}",
        ],
        "hints": [
            "The target endpoint is /ping?host= (accessible on the target machine)",
            "Try chaining: ?host=127.0.0.1;id",
            "To read the flag: ?host=127.0.0.1;cat /tmp/flag.txt",
        ],
        "tools": ["curl", "python3"],
        "target_port": 5000,
    },
    "xss_stored": {
        "id":          "xss_stored",
        "title":       "Stored XSS — Comments & Profile Bio",
        "category":    "Web Security",
        "difficulty":  "Medium",
        "description": (
            "Unsanitized user bio rendering allows persistent script execution in "
            "victim browser sessions. Bypass template auto-escaping."
        ),
        "objectives": [
            "Inject script tag payload into profile bio",
            "Extract administrator session cookie via XSS payload",
        ],
        "hints": ["Check if safe filter is used in Jinja2 template."],
        "tools": ["browser", "curl"],
        "target_port": 5000,
    },
    "auth_bypass": {
        "id":          "auth_bypass",
        "title":       "Broken Authentication — JWT Key Confusion",
        "category":    "Identity & Access",
        "difficulty":  "High",
        "description": (
            "Weak JWT algorithm handling allows token forgery and administrative "
            "privilege escalation by switching RS256 to HS256."
        ),
        "objectives": [
            "Decode existing session JWT token",
            "Re-sign JWT using public key as HMAC secret",
            "Gain administrative access to /admin/control",
        ],
        "hints": ["Look for public key exposed on /.well-known/jwks.json."],
        "tools": ["jwt_tool", "python3"],
        "target_port": 5000,
    },
    "path_traversal": {
        "id":          "path_traversal",
        "title":       "Path Traversal — Document Viewer",
        "category":    "Web Security",
        "difficulty":  "High",
        "description": (
            "Unrestricted file path concatenation allows arbitrary file reading "
            "outside the web server root folder."
        ),
        "objectives": [
            "Use ../ sequences to read /etc/passwd",
            "Extract application environment file .env",
        ],
        "hints": ["Try URL encoding dot-dot-slash (%2e%2e%2f)."],
        "tools": ["curl"],
        "target_port": 5000,
    },
    "ssrf_cloud": {
        "id":          "ssrf_cloud",
        "title":       "Server-Side Request Forgery — AWS Metadata Leakage",
        "category":    "Cloud Security",
        "difficulty":  "High",
        "description": (
            "Web image fetcher endpoint accepts internal IP addresses. Access AWS "
            "Instance Metadata Service (IMDSv1) to exfiltrate IAM role credentials."
        ),
        "objectives": [
            "Query http://169.254.169.254/latest/meta-data/iam/security-credentials/",
            "Exfiltrate AWS Secret Access Key and Session Token",
        ],
        "hints": ["Try bypassing 127.0.0.1 block with 0.0.0.0 or hex IP notation."],
        "tools": ["curl"],
        "target_port": 5000,
    },
    "csrf_token_bypass": {
        "id":          "csrf_token_bypass",
        "title":       "CSRF — Unprotected Password Change API",
        "category":    "Web Security",
        "difficulty":  "Medium",
        "description": (
            "State-changing email update endpoint lacks CSRF token validation, "
            "allowing attacker-controlled cross-domain request execution."
        ),
        "objectives": [
            "Craft HTML exploit payload with auto-submitting form",
            "Trigger automated victim password reset",
        ],
        "hints": ["Check if SameSite cookie attribute is set to None."],
        "tools": ["browser"],
        "target_port": 5000,
    },
    "hardcoded_creds": {
        "id":          "hardcoded_creds",
        "title":       "Hardcoded Credentials — Secret In Code",
        "category":    "Identity & Access",
        "difficulty":  "High",
        "description": (
            "Static API keys and private keys committed to source repository. "
            "Extract database credentials from legacy configuration file."
        ),
        "objectives": [
            "Find plain-text database credentials in source file",
            "Authenticate to DB server directly",
        ],
        "hints": ["Search git history for DB_PASSWORD or AWS_SECRET_ACCESS_KEY."],
        "tools": ["git", "grep"],
        "target_port": 5000,
    },
    "docker_sock_exposure": {
        "id":          "docker_sock_exposure",
        "title":       "Exposed Docker Socket — Container Escape",
        "category":    "Infrastructure",
        "difficulty":  "Critical",
        "description": (
            "The Docker daemon socket (/var/run/docker.sock) is mounted inside "
            "the container. Mount the host filesystem to gain root on the host machine."
        ),
        "objectives": [
            "Interact with Docker API via Unix socket",
            "Spawn privileged container mounting host root filesystem /host",
            "Read host /etc/shadow file",
        ],
        "hints": ["Use docker CLI or curl --unix-socket /var/run/docker.sock."],
        "tools": ["docker", "curl"],
        "target_port": 5000,
    },
}



# ─────────────────────────────────────────────────────────────
# Request / Response models
# ─────────────────────────────────────────────────────────────
class StartLabRequest(BaseModel):
    challenge_id: str


class StopLabRequest(BaseModel):
    session_id: str


class LabStatusResponse(BaseModel):
    session_id: str
    challenge_id: str
    status: str              # "offline" | "spawning" | "online"
    target_host: str
    attackbox_id: str = ""


# ─────────────────────────────────────────────────────────────
# Routes
# ─────────────────────────────────────────────────────────────
# A terminal belongs to an AppSec lab and to the InfraSec labs with the same code.
_TERMINAL_LABS = {"sqli_basic": {"APPSEC_NVD_001", "FlaskSqliHandler.py"}, "cmdi_basic": {"APPSEC_NVD_003", "SubprocessExecutor.py"}}


def _terminal_is_open(user: User, name: str) -> bool:
    return has_pro(user) or any(_TERMINAL_LABS[name] & {lab["id"], lab["file_context"]} for lab in map(find_lab, free_lab_ids()))


@router.get("/challenges")
async def list_challenges(user: User = Depends(get_current_user)):
    """List the lab challenges that the plan of the account opens."""
    return [CHALLENGE_REGISTRY[key] for key in _TERMINAL_LABS if _terminal_is_open(user, key)]


@router.post("/start", response_model=LabStatusResponse)
def start_lab(req: StartLabRequest, user: User = Depends(get_current_user)):
    """
    Start a dual-container lab.
    Returns session_id that the client uses to connect its terminal.
    """
    if req.challenge_id not in _TERMINAL_LABS:
        raise HTTPException(404, "No terminal environment for this exercise")
    if not _terminal_is_open(user, req.challenge_id):
        raise HTTPException(403, "PRO_REQUIRED")

    session_id = str(uuid.uuid4())
    with sandbox_manager.provision_lock:
        if not sandbox_manager.is_available():
            raise HTTPException(503, "Isolated terminal unavailable")
        sandbox_manager.remove_user_labs(user.id)
        lab = sandbox_manager.create_lab(session_id, req.challenge_id, user.id)
    if not lab:
        raise HTTPException(
            status_code=500,
            detail="Failed to start lab containers. Check server logs."
        )

    challenge = CHALLENGE_REGISTRY[req.challenge_id]
    logger.info(f"Lab started: session={session_id[:8]} challenge={req.challenge_id}")

    return LabStatusResponse(
        session_id=session_id,
        challenge_id=req.challenge_id,
        status="online",
        target_host=f"target:{challenge['target_port']}",
        attackbox_id=lab.attackbox.short_id if lab.attackbox else "",
    )


@router.post("/stop")
def stop_lab(req: StopLabRequest, user: User = Depends(get_current_user)):
    """Stop and remove a lab session."""
    if not sandbox_manager.owns_lab(req.session_id, user.id):
        raise HTTPException(404, "Lab not found")
    sandbox_manager.remove_lab(req.session_id)
    return {"status": "stopped", "session_id": req.session_id}


@router.get("/status/{session_id}", response_model=LabStatusResponse)
def lab_status(session_id: str, user: User = Depends(get_current_user)):
    """Get the current status of a lab session."""
    if not sandbox_manager.owns_lab(session_id, user.id):
        raise HTTPException(404, "Lab not found")
    lab = sandbox_manager.get_lab(session_id)
    status_info = sandbox_manager.get_lab_status(session_id)

    return LabStatusResponse(
        session_id=session_id,
        challenge_id=status_info["challenge_id"],
        status=status_info["status"],
        target_host=status_info["target_host"],
        attackbox_id=lab.attackbox.short_id if lab.attackbox else "",
    )
