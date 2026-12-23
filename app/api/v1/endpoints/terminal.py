"""Terminal streams require a live, owned container session."""
from app.core.sandbox import sandbox_manager
from fastapi import HTTPException
import asyncio
import json
import threading
import select
import logging
import secrets
from datetime import UTC, datetime, timedelta
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Query, Depends, Request
from sqlalchemy.orm import Session
from app.api import deps
from app.api.deps import get_db
from app.db.session import SessionLocal
from app.models.user import User
from app.services.account_sessions import get_session

logger = logging.getLogger(__name__)
router = APIRouter()

WS_TICKET_TTL_SECONDS = 30
_ws_tickets: dict[str, dict] = {}


def _cleanup_expired_ws_tickets() -> None:
    now = datetime.now(UTC)
    expired = [
        ticket
        for ticket, data in _ws_tickets.items()
        if data["expires_at"] <= now
    ]
    for ticket in expired:
        _ws_tickets.pop(ticket, None)


@router.post("/ws-ticket")
def create_terminal_ws_ticket(
    request: Request,
    session_id: str = "",
    current_user: User = Depends(deps.get_current_user),
) -> dict:
    """Issue a short-lived one-time ticket for terminal WebSocket auth."""
    if not sandbox_manager.owns_lab(session_id, current_user.id):
        raise HTTPException(404, "Lab not found")
    _cleanup_expired_ws_tickets()
    ticket = secrets.token_urlsafe(32)
    expires_at = datetime.now(UTC) + timedelta(seconds=WS_TICKET_TTL_SECONDS)
    _ws_tickets[ticket] = {
        "user_id": current_user.id,
        "version": current_user.session_version,
        "account_session_id": getattr(request.state, "account_session_id", None),
        "session_id": session_id,
        "expires_at": expires_at,
    }
    return {
        "ticket": ticket,
        "expires_at": expires_at,
    }


def _consume_ws_ticket(ticket: str, session_id: str) -> dict | None:
    _cleanup_expired_ws_tickets()
    data = _ws_tickets.pop(ticket, None)
    if not data:
        return None
    if data["expires_at"] <= datetime.now(UTC):
        return None
    if data["session_id"] != session_id:
        return None
    return data


def _extract_ws_ticket(websocket: WebSocket) -> tuple[str, str | None]:
    protocol_header = websocket.headers.get("sec-websocket-protocol", "")
    for protocol in [p.strip() for p in protocol_header.split(",") if p.strip()]:
        if protocol.startswith("terminal-ticket."):
            return protocol.removeprefix("terminal-ticket."), protocol
    return "", None

# ─────────────────────────────────────────────────────────────
# DOCKER TERMINAL SESSION
# ─────────────────────────────────────────────────────────────
class DockerTerminalSession:
    """Manages raw input/output stream to an active Docker container's PTY."""
    
    def __init__(self, websocket: WebSocket, session_id: str):
        self.websocket = websocket
        self.session_id = session_id
        self.container = None
        self.exec_socket = None
        self._running = False

    def attach_to_lab(self) -> bool:
        """Attaches WebSocket stream to the existing lab AttackBox."""
        from app.core.sandbox import sandbox_manager

        lab = sandbox_manager.get_lab(self.session_id)
        if not lab or not lab.attackbox:
            logger.warning(f"Attach failed: Session {self.session_id[:8]} not found or lacks AttackBox")
            return False

        try:
            lab.attackbox.reload()
            if lab.attackbox.status != "running":
                logger.warning(f"Attach failed: AttackBox for session {self.session_id[:8]} is not running")
                return False
        except Exception as e:
            logger.error(f"Failed to check AttackBox status: {e}")
            return False

        self.container = lab.attackbox

        try:
            client = sandbox_manager._get_docker()
            # Spawn interactive bash session via docker exec API
            exec_id = client.api.exec_create(
                self.container.id,
                cmd=["/bin/bash"],
                stdin=True,
                stdout=True,
                stderr=True,
                tty=True,
                environment={
                    "TERM": "xterm-256color",
                    "PS1": "",
                    "SHELL": "/bin/bash",
                }
            )

            # Retrieve raw socket stream
            self.exec_socket = client.api.exec_start(exec_id, socket=True, tty=True)._sock
            self._running = True
            logger.info(f"Attached interactive terminal to lab {self.session_id[:8]}")
            return True

        except Exception as e:
            logger.error(f"Failed to initialize terminal exec: {e}")
            return False

    def write(self, data: bytes):
        """Sends keystrokes / input to the container PTY."""
        if self.exec_socket and self._running:
            try:
                self.exec_socket.sendall(data)
            except Exception as e:
                logger.error(f"Error writing to container socket: {e}")
                self._running = False

    def resize(self, rows: int, cols: int):
        """Notifies container PTY of window dimensions change."""
        if not self.container:
            return
        try:
            from app.core.sandbox import sandbox_manager
            client = sandbox_manager._get_docker()
            # Inspect the container to retrieve active ExecIDs
            container_info = client.api.inspect_container(self.container.id)
            exec_ids = container_info.get("ExecIDs", [])
            if exec_ids:
                for eid in exec_ids:
                    try:
                        client.api.exec_resize(eid, height=rows, width=cols)
                    except Exception:
                        pass
        except Exception as e:
            logger.debug(f"Could not resize docker container exec: {e}")

    async def read_loop(self):
        """Listens to PTY output and pushes it to the WebSocket client."""
        loop = asyncio.get_event_loop()
        queue = asyncio.Queue()

        def _socket_reader():
            """Runs synchronous recv calls in a separate background thread."""
            try:
                while self._running:
                    ready, _, _ = select.select([self.exec_socket], [], [], 0.1)
                    if ready:
                        data = self.exec_socket.recv(65536)
                        if data:
                            asyncio.run_coroutine_threadsafe(queue.put(data), loop)
                        else:
                            # EOF
                            asyncio.run_coroutine_threadsafe(queue.put(None), loop)
                            break
            except Exception:
                asyncio.run_coroutine_threadsafe(queue.put(None), loop)

        thread = threading.Thread(target=_socket_reader, daemon=True)
        thread.start()

        while self._running:
            try:
                data = await queue.get()
                if data is None:
                    break
                await self.websocket.send_bytes(data)
            except Exception as e:
                logger.error(f"WebSocket send error in read loop: {e}")
                break

    def stop(self):
        """Tears down local stream sockets without destroying lab containers."""
        self._running = False
        if self.exec_socket:
            try:
                self.exec_socket.close()
            except Exception:
                pass


def _terminal_account_active(db: Session, grant: dict) -> bool:
    user = db.get(User, grant["user_id"])
    if not user or not user.is_active or grant["version"] != user.session_version:
        return False
    account_session_id = grant.get("account_session_id")
    return not account_session_id or get_session(db, user, account_session_id) is not None


def _terminal_grant_active(grant: dict) -> bool:
    with SessionLocal() as db:
        return _terminal_account_active(db, grant)


@router.websocket("/ws")
async def terminal_websocket(
    websocket: WebSocket,
    session_id: str = Query(default=""),
    db: Session = Depends(get_db),
):
    ticket, selected_protocol = _extract_ws_ticket(websocket)
    grant = _consume_ws_ticket(ticket, session_id) if ticket else None
    if (not grant or not _terminal_account_active(db, grant)
            or not sandbox_manager.owns_lab(session_id, grant["user_id"])):
        await websocket.accept()
        await websocket.send_text("\r\n\x1b[1;31m[ERROR] Connection unauthorized. Invalid or expired terminal ticket.\x1b[0m\r\n")
        await websocket.close(code=4003)
        return

    await websocket.accept(subprotocol=selected_protocol)

    owner_id = grant["user_id"]
    db.close()
    docker_session = DockerTerminalSession(websocket, session_id)
    if not await asyncio.to_thread(docker_session.attach_to_lab):
        await websocket.close(code=1013, reason="Isolated terminal unavailable")
        return
    read_task = asyncio.create_task(docker_session.read_loop())

    clock = asyncio.get_running_loop().time
    checked_at = 0.0
    try:
        while True:
            if clock() - checked_at >= 5:
                if not await asyncio.to_thread(_terminal_grant_active, grant):
                    await websocket.close(code=4003)
                    break
                checked_at = clock()
            try:
                message = await asyncio.wait_for(websocket.receive(), timeout=5)
            except TimeoutError:
                continue
            
            # Check if connection was closed or requested shutdown
            if message.get("type") == "websocket.disconnect":
                break
                
            if not sandbox_manager.owns_lab(session_id, owner_id):
                await websocket.close(code=4003)
                break
            raw = message.get("bytes") or (
                message.get("text", "").encode() if message.get("text") else None
            )
            if raw is None:
                continue

            # Check if it's a control message (resize, heartbeat, etc.)
            try:
                ctrl = json.loads(raw)
                mtype = ctrl.get("type")
                if mtype == "resize":
                    rows = ctrl.get("rows", 24)
                    cols = ctrl.get("cols", 80)
                    docker_session.resize(rows, cols)
                    continue
                elif mtype == "heartbeat":
                    continue
                elif mtype == "input":
                    raw = ctrl.get("data", "").encode()
            except Exception:
                pass

            # Write input to PTY
            docker_session.write(raw)

    except WebSocketDisconnect:
        pass
    except Exception as e:
        logger.error(f"Unhandled terminal websocket error: {e}")
    finally:
        read_task.cancel()
        docker_session.stop()
