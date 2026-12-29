"""
SECURATION LAB — Multi-Container Lab Engine
==========================================
Manages two-container attack labs:
  1. AttackBox: The operator's terminal (already exists as seclab-terminal)
  2. Target: The vulnerable server the operator attacks

Architecture:
  - Each lab session gets a private Docker bridge network
  - AttackBox can reach Target via hostname "target"
  - Target is NOT exposed to the internet or other sessions
  - All containers are cleaned up when a session is explicitly removed

Sessions are owned by a user and expire after a bounded lifetime.
"""
import asyncio
import hashlib
import logging
import os
import tempfile
import time
from threading import Lock
from typing import Optional

try:
    import fcntl
except ImportError:  # Windows has no advisory file locks of this kind
    fcntl = None

logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────────────────────
# Images
# ─────────────────────────────────────────────────────────────
ATTACKBOX_IMAGE = "seclab-terminal:latest"
TARGET_IMAGE    = "seclab-target:latest"

# Label used to find and clean up all our containers
LAB_LABEL = "seclab-managed"

# Where the instances running on one machine find each other's lab daemon locks
LOCK_DIR = tempfile.gettempdir()

# ─────────────────────────────────────────────────────────────
# Container resource limits (safe defaults)
# ─────────────────────────────────────────────────────────────
ATTACKBOX_LIMITS = {
    "mem_limit": "256m",
    "auto_remove": False,
    "pids_limit": 128,
    "nano_cpus": 500_000_000,
}

TARGET_LIMITS = {
    "mem_limit": "128m",
    "auto_remove": False,
    "pids_limit": 128,
    "nano_cpus": 500_000_000,
    "read_only": False,
}


# ─────────────────────────────────────────────────────────────
# Lab Session dataclass
# ─────────────────────────────────────────────────────────────
class LabSession:
    """Holds references to all Docker objects for one user lab."""
    def __init__(self, session_id: str, challenge_id: str = ""):
        self.owner_id = None
        self.expires_at = time.monotonic() + 3600
        self.session_id   = session_id
        self.network      = None   # docker.models.networks.Network
        self.attackbox    = None   # docker.models.containers.Container
        self.target       = None   # docker.models.containers.Container
        self.challenge_id = challenge_id
        # Keep old attribute name for backward-compat
        self.challenge    = challenge_id
        self.status       = "spawning"   # "spawning" | "online" | "offline"


# ─────────────────────────────────────────────────────────────
# SandboxManager — singleton
# ─────────────────────────────────────────────────────────────
class SandboxManager:
    """
    Central manager for all Docker-based lab sessions.
    Provides:
      - create_lab(session_id, challenge_id, owner_id) → LabSession
      - remove_lab(session_id)
      - get_lab(session_id) → LabSession | None
      - cleanup_all()
      - is_available() → bool
      - start_cleanup_worker() / stop_cleanup_worker()
    """

    def __init__(self):
        self._client = None
        self._daemon_lock: Optional[int] = None  # held for as long as this process uses the daemon
        self.provision_lock = Lock()
        self._labs: dict[str, LabSession] = {}
        self._cleanup_task: Optional[asyncio.Task] = None

    # ── Docker client ──────────────────────────────────────────
    def _get_client(self):
        import docker
        if self._client is None:
            if not os.getenv("DOCKER_HOST"):
                raise RuntimeError("No isolated Docker endpoint configured")
            self._client = docker.from_env(timeout=10)
        return self._client

    def _get_docker(self):
        return self._get_client()

    def is_available(self) -> bool:
        try:
            self._get_client().ping()
            return True
        except Exception as e:
            logger.warning(f"Docker not available: {e}")
            return False

    # ── Lab lifecycle ──────────────────────────────────────────
    def create_lab(self, session_id: str, challenge_id: str, owner_id: int) -> Optional[LabSession]:
        """
        Spin up a full two-container lab:
          1. Create an isolated bridge network
          2. Start the target container (vulnerable server)
          3. Start the attackbox container, connected to the same network
        Returns a LabSession, or None on failure.
        """
        client = self._get_client()
        lab    = LabSession(session_id, challenge_id)
        lab.owner_id = owner_id
        sid = session_id[:8]

        try:
            # 1. Private network
            net_name = f"seclab-net-{sid}"
            lab.network = client.networks.create(
                net_name,
                driver="bridge",
                internal=True,          # no outbound internet from this network
                labels={LAB_LABEL: session_id},
            )
            logger.info(f"[{sid}] Network created: {net_name}")

            # 2. Target container
            target_name = f"seclab-target-{sid}"
            lab.target = client.containers.run(
                image=TARGET_IMAGE,
                name=target_name,
                hostname="target",
                environment={"CHALLENGE_ID": challenge_id},
                network=net_name,
                detach=True,
                stdin_open=False,
                tty=False,
                labels={LAB_LABEL: session_id, "seclab-role": "target"},
                **TARGET_LIMITS,
            )
            logger.info(f"[{sid}] Target started: {lab.target.short_id}")

            # 3. AttackBox container
            box_name = f"seclab-box-{sid}"
            lab.attackbox = client.containers.run(
                image=ATTACKBOX_IMAGE,
                name=box_name,
                hostname="attackbox",
                network=net_name,
                detach=True,
                stdin_open=True,
                tty=True,
                labels={LAB_LABEL: session_id, "seclab-role": "attackbox"},
                **ATTACKBOX_LIMITS,
            )
            logger.info(f"[{sid}] AttackBox started: {lab.attackbox.short_id}")

            # Verify attackbox is running
            import time
            time.sleep(0.5)
            lab.attackbox.reload()
            if lab.attackbox.status != "running":
                logs = lab.attackbox.logs().decode(errors="ignore")
                logger.error(f"[{sid}] AttackBox not running. Logs: {logs}")
                self._cleanup_lab_objects(lab)
                return None

            lab.status = "online"
            self._labs[session_id] = lab
            return lab

        except Exception as e:
            logger.error(f"[{sid}] Lab creation failed: {e}")
            self._cleanup_lab_objects(lab)
            return None

    @property
    def active_count(self) -> int:
        return len(self._labs)

    def owns_lab(self, session_id: str, owner_id: int) -> bool:
        lab = self.get_lab(session_id)
        return bool(lab and lab.owner_id == owner_id and lab.expires_at > time.monotonic())

    def remove_user_labs(self, owner_id: int):
        for sid, lab in list(self._labs.items()):
            if lab.owner_id == owner_id:
                self.remove_lab(sid)

    def get_lab(self, session_id: str) -> Optional[LabSession]:
        return self._labs.get(session_id)

    def get_lab_status(self, session_id: str) -> dict:
        """
        Returns a status dict for the given session:
          - status: "offline" | "spawning" | "online"
          - target_host: str
          - challenge_id: str
        """
        lab = self._labs.get(session_id)
        if not lab:
            return {
                "status": "offline",
                "target_host": "",
                "challenge_id": "",
            }

        # Refresh container status from Docker
        try:
            lab.attackbox.reload()
            if lab.attackbox.status != "running":
                lab.status = "offline"
        except Exception:
            lab.status = "offline"

        return {
            "status": lab.status,
            "target_host": "target:5000",
            "challenge_id": lab.challenge_id,
        }

    def remove_lab(self, session_id: str):
        """Tear down all resources for a session."""
        lab = self._labs.pop(session_id, None)
        if lab:
            lab.status = "offline"
            self._cleanup_lab_objects(lab)
            logger.info(f"Lab removed: {session_id[:8]}")

    def reap_orphans(self) -> None:
        """
        Remove labelled containers and networks left behind by an earlier process.

        Every instance holds a shared lock on its lab daemon while it runs, so only one that can
        take that lock exclusively is alone. Otherwise what it would find is another's running lab.
        This covers one machine; instances on different machines need a lab daemon each.
        """
        if not os.getenv("DOCKER_HOST"):
            return
        if fcntl is None:
            self._remove_orphans()
            return
        endpoint = hashlib.sha256(os.environ["DOCKER_HOST"].encode()).hexdigest()[:16]
        path = os.path.join(LOCK_DIR, f"seclab-daemon-{endpoint}.lock")
        try:
            if self._daemon_lock is None:
                self._daemon_lock = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        except OSError as e:
            logger.warning(f"Leftover labs are kept: cannot open the lock file {path}: {e}")
            return
        try:
            fcntl.flock(self._daemon_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            logger.warning("Another instance is using this lab daemon: its labs are left alone.")
        else:
            self._remove_orphans()
        finally:
            fcntl.flock(self._daemon_lock, fcntl.LOCK_SH)

    def release_daemon(self) -> None:
        """Stop counting as a user of the lab daemon. A process that exits does so by itself."""
        if self._daemon_lock is not None:
            os.close(self._daemon_lock)
            self._daemon_lock = None

    def _remove_orphans(self) -> None:
        try:
            client = self._get_client()
            containers = client.containers.list(all=True, filters={"label": LAB_LABEL})
            networks = client.networks.list(filters={"label": LAB_LABEL})
        except Exception as e:
            logger.warning(f"Could not look for orphaned labs: {e}")
            return
        # Containers first: a network with attached containers cannot be removed.
        for item, options in [(c, {"force": True}) for c in containers] + [(n, {}) for n in networks]:
            try:
                item.remove(**options)
            except Exception as e:
                logger.warning(f"Could not remove orphaned lab resource: {e}")

    def cleanup_all(self):
        for sid in list(self._labs):
            self.remove_lab(sid)

    async def _cleanup_expired(self):
        while True:
            await asyncio.sleep(30)
            for sid, lab in list(self._labs.items()):
                if lab.expires_at <= time.monotonic():
                    await asyncio.to_thread(self.remove_lab, sid)

    def start_cleanup_worker(self):
        if not self._cleanup_task or self._cleanup_task.done():
            self._cleanup_task = asyncio.create_task(self._cleanup_expired())

    def stop_cleanup_worker(self):
        """Cancel any legacy cleanup task if one exists."""
        if self._cleanup_task and not self._cleanup_task.done():
            self._cleanup_task.cancel()

    # ── Private helpers ────────────────────────────────────────
    def _cleanup_lab_objects(self, lab: LabSession):
        """Best-effort cleanup of a partial or complete lab."""
        for container in (lab.attackbox, lab.target):
            if container:
                try:
                    container.stop(timeout=1)
                except Exception:
                    pass
                try:
                    container.remove(force=True)
                except Exception:
                    pass

        if lab.network:
            try:
                lab.network.remove()
            except Exception:
                pass


# Global singleton
sandbox_manager = SandboxManager()
