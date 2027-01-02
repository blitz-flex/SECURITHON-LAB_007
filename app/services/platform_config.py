"""
Admin-controlled platform options.

PLATFORM_CONFIG is the in-process cache that requests read; the database keeps it
across restarts. The application runs a single worker, so the two cannot diverge.
"""
import json
from typing import Any

from sqlalchemy.orm import Session

from app.models.platform import PlatformSetting

PLATFORM_CONFIG: dict[str, Any] = {
    "maintenance_mode": False,
    "global_announcement": "",
    "allow_registration": True,
    "system_alert": "NORMAL",
    "threat_level": "STABLE",
    "system_language": "English (US) - UTF-8",
    "session_timeout": 30,
    "max_login_attempts": 5,
    "enforce_2fa": False,
    "mentor_weekly_limit": 30,
}
_DEFAULTS = dict(PLATFORM_CONFIG)
MENTOR_LIMITS = (0, 1000)  # questions a week for each lab; with 0 the mentor does not answer
_INTEGER_RANGES = {"session_timeout": (1, 1440), "max_login_attempts": (1, 20), "mentor_weekly_limit": MENTOR_LIMITS}
_MAX_TEXT = 500


def invalid_keys(changes: dict[str, Any]) -> list[str]:
    """Names of unknown options and of values with the wrong type or range."""
    def valid(key: str, value: Any) -> bool:
        if key not in PLATFORM_CONFIG or type(value) is not type(PLATFORM_CONFIG[key]):
            return False
        if key in _INTEGER_RANGES:
            low, high = _INTEGER_RANGES[key]
            return low <= value <= high
        return not isinstance(value, str) or len(value) <= _MAX_TEXT

    return sorted(key for key, value in changes.items() if not valid(key, value))


def load(db: Session) -> None:
    stored = {row.key: json.loads(row.value) for row in db.query(PlatformSetting)}
    PLATFORM_CONFIG.update({key: value for key, value in stored.items() if not invalid_keys({key: value})})


def reload(db: Session) -> None:
    """After the database was replaced: what it does not mention goes back to the default."""
    PLATFORM_CONFIG.update(_DEFAULTS)
    load(db)


def update(db: Session, changes: dict[str, Any]) -> None:
    """Persist first, so a failed write never leaves a setting that a restart would undo."""
    for key, value in changes.items():
        db.merge(PlatformSetting(key=key, value=json.dumps(value)))
    db.commit()
    PLATFORM_CONFIG.update(changes)
