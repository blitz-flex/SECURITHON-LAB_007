"""
Copies of the database: made, listed, looked into and put back.

Only SQLite keeps everything in one file. Another database has its own tools for this, and `supported()` says so.
A copy is a whole database: whoever has the file has every e-mail address and password hash in it.
"""
import logging
import os
import re
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import mkstemp
from threading import Lock

from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from app.db.migrations import run_db_migrations
from app.db.session import Base, engine, is_sqlite, utc_now
from app.models import audit, platform, user  # noqa: F401 - the tables that an older copy may lack

logger = logging.getLogger(__name__)

FOLDER = Path(__file__).resolve().parents[2] / "data" / "backups"
BY_HAND, BEFORE_RESTORING = "SNAP", "SAFE"
_NAME = re.compile(r"SEC_LAB_(SNAP|SAFE)_(\d{8}_\d{6})\.db")
_STAMP = "%Y%m%d_%H%M%S"
_PATIENCE = 20  # seconds to wait for the writes of others
_NEEDED = {"users", "challenge_attempts", "audit_logs"}
# These stay as they are now: what has happened does not unhappen because older data come back.
_KEPT = ("audit_logs", "failed_sign_ins", "notification_catalogs")
_restoring = Lock()


class BadCopy(Exception):
    """The file cannot take the place of the database. The text is a code that the admin panel words."""


def live_file() -> Path | None:
    name = engine.url.database if is_sqlite else None
    return Path(name).resolve() if name and name != ":memory:" else None


def supported() -> bool:
    return live_file() is not None


def _open(path: Path, mode: str = "ro") -> sqlite3.Connection:
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode={mode}", uri=True, timeout=_PATIENCE)


def _copy(source: Path, target: Path) -> None:
    """SQLite's own copying: the result is whole even if the site writes meanwhile, and nothing changes if it fails."""
    deadline = time.monotonic() + _PATIENCE

    def give_up_in_time(*_):
        if time.monotonic() > deadline:
            raise TimeoutError("the database is busy")

    with closing(_open(source)) as old, closing(_open(target, "rw")) as new:
        old.backup(new, progress=give_up_in_time, sleep=.1)


def _draft() -> Path:
    FOLDER.mkdir(parents=True, exist_ok=True)
    handle, name = mkstemp(dir=FOLDER, suffix=".part")  # only this system user may read it
    os.close(handle)
    return Path(name)


def create(kind: str = BY_HAND) -> Path:
    source = live_file()
    if source is None:
        raise BadCopy("BACKUP_UNSUPPORTED")
    draft = _draft()
    try:
        _copy(source, draft)
        moment = utc_now()
        while (path := FOLDER / f"SEC_LAB_{kind}_{moment.strftime(_STAMP)}.db").exists():
            moment += timedelta(seconds=1)
        return draft.rename(path)
    finally:
        draft.unlink(missing_ok=True)


def describe(path: Path) -> dict:
    """What the list says about a copy: its name holds when it was made."""
    kind, stamp = _NAME.fullmatch(path.name).groups()
    return {"name": path.name, "automatic": kind == BEFORE_RESTORING, "size": path.stat().st_size,
            "created_at": datetime.strptime(stamp, _STAMP).isoformat() + "Z"}


def all_copies() -> list[dict]:
    """The newest first."""
    files = [path for path in FOLDER.glob("SEC_LAB_*.db") if _is_copy(path)]
    return sorted(map(describe, files), key=lambda copy: copy["created_at"], reverse=True)


def _is_copy(path: Path) -> bool:
    return bool(_NAME.fullmatch(path.name)) and path.is_file() and not path.is_symlink()


def find(name: str) -> Path | None:
    """Only a name that a copy can have is looked up, so no other file can be asked for."""
    path = FOLDER / name if _NAME.fullmatch(name) else None
    return path if path and _is_copy(path) else None


def _read(connection: sqlite3.Connection) -> dict:
    if connection.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok":
        raise BadCopy("BACKUP_DAMAGED")
    kinds = connection.execute("SELECT type, name FROM sqlite_master").fetchall()
    if not _NEEDED <= {name for kind, name in kinds if kind == "table"}:
        raise BadCopy("BACKUP_DAMAGED")
    if any(kind in ("trigger", "view") for kind, _ in kinds):  # this application makes none
        raise BadCopy("BACKUP_DAMAGED")
    people = connection.execute("SELECT id, username, is_active AND is_superuser FROM users").fetchall()
    if not any(administers for *_, administers in people):
        raise BadCopy("BACKUP_WITHOUT_ADMIN")
    return {
        "people": {(number, name) for number, name, _ in people},
        "administrators": {name for _, name, administers in people if administers},
        "attempts": connection.execute("SELECT COALESCE(SUM(attempts_count), 0) FROM challenge_attempts").fetchone()[0],
    }


def _look(path: Path) -> dict:
    try:
        with closing(_open(path)) as connection:
            return _read(connection)
    except sqlite3.DatabaseError as error:
        raise BadCopy("BACKUP_DAMAGED") from error


def compare(path: Path, username: str) -> dict:
    """What would change if this copy took the place of the database, before anybody decides it."""
    source = live_file()
    if source is None:
        raise BadCopy("BACKUP_UNSUPPORTED")
    old, now = _look(path), _look(source)
    return {
        **describe(path),
        "users": len(old["people"]), "attempts": old["attempts"],
        "users_now": len(now["people"]), "attempts_now": now["attempts"],
        "lost": sorted(name for _, name in now["people"] - old["people"]),
        "returned": sorted(name for _, name in old["people"] - now["people"]),
        "you_administer": username in old["administrators"],
    }


def _bring_up_to_date(draft: Path) -> None:
    """A copy from an older version of the application gets the tables and columns added since."""
    old = create_engine(f"sqlite:///{draft}", poolclass=NullPool)
    Base.metadata.create_all(old)
    run_db_migrations(old)


def _prepare(draft: Path, live: Path, *, admin_id: int, admin_name: str, note: str) -> None:
    """Make old data safe to use now: nobody is signed in with them and no old letter is sent again."""
    with closing(_open(draft, "rw")) as connection, connection:
        connection.execute("ATTACH DATABASE ? AS live", (f"{live.as_uri()}?mode=ro",))
        for table in _KEPT:
            columns = ", ".join(Base.metadata.tables[table].columns.keys())
            connection.execute(f"DELETE FROM main.{table}")
            connection.execute(f"INSERT INTO main.{table} ({columns}) SELECT {columns} FROM live.{table}")
        # The number of an account that is gone may be given to a new one.
        connection.execute("UPDATE main.failed_sign_ins SET user_id = NULL WHERE NOT EXISTS ("
                           "SELECT 1 FROM main.users u JOIN live.users l ON l.id = u.id AND l.username = u.username"
                           " WHERE u.id = failed_sign_ins.user_id)")
        connection.execute("DELETE FROM main.account_sessions")
        connection.execute("DELETE FROM main.account_security_challenges")
        connection.execute("UPDATE main.users SET sms_otp = NULL, otp_expires_at = NULL, session_version ="
                           " 1 + MAX(session_version, (SELECT COALESCE(MAX(session_version), 0) FROM live.users))")
        connection.execute("UPDATE main.account_notifications SET email_pending = 0, unread = 0")
        connection.execute("INSERT INTO main.audit_logs (timestamp, user_id, username, action, detail) VALUES (?, ?, ?, ?, ?)",
                           (utc_now().isoformat(" "), admin_id, admin_name, "DB_RESTORE", note))


def restore(path: Path, *, admin_id: int, admin_name: str) -> Path:
    """
    Put the copy in the place of the database and return the copy made of what was there before.

    Everything is made ready in a separate file. The database itself changes in one last step,
    which SQLite takes back as a whole if it is interrupted.
    """
    live = live_file()
    if live is None:
        raise BadCopy("BACKUP_UNSUPPORTED")
    if not _restoring.acquire(blocking=False):
        raise BadCopy("RESTORE_RUNNING")
    draft = None
    try:
        _look(path)
        before = create(BEFORE_RESTORING)
        draft = _draft()
        _copy(path, draft)
        _bring_up_to_date(draft)
        _prepare(draft, live, admin_id=admin_id, admin_name=admin_name,
                 note=f"Restored snapshot {path.name}; the state before it is in {before.name}")
        _look(draft)
        _copy(draft, live)
        logger.warning("The database was replaced by %s; the state before it is in %s", path.name, before.name)
        return before
    finally:
        if draft:
            draft.unlink(missing_ok=True)
        _restoring.release()
