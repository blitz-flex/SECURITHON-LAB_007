from __future__ import annotations

import logging

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)


USER_COLUMN_MIGRATIONS: dict[str, str] = {
    "notification_language": "ALTER TABLE users ADD COLUMN notification_language VARCHAR(2) NOT NULL DEFAULT 'en'",
    "public_profile_visible": "ALTER TABLE users ADD COLUMN public_profile_visible BOOLEAN NOT NULL DEFAULT TRUE",
    "public_avatar_visible": "ALTER TABLE users ADD COLUMN public_avatar_visible BOOLEAN NOT NULL DEFAULT TRUE",
    "public_bio_visible": "ALTER TABLE users ADD COLUMN public_bio_visible BOOLEAN NOT NULL DEFAULT TRUE",
    "public_links_visible": "ALTER TABLE users ADD COLUMN public_links_visible BOOLEAN NOT NULL DEFAULT TRUE",
    "leaderboard_alias": "ALTER TABLE users ADD COLUMN leaderboard_alias VARCHAR(32)",
    "mentor_history_enabled": "ALTER TABLE users ADD COLUMN mentor_history_enabled BOOLEAN NOT NULL DEFAULT TRUE",
    "mentor_history_revision": "ALTER TABLE users ADD COLUMN mentor_history_revision INTEGER NOT NULL DEFAULT 0",
    "sms_otp": "ALTER TABLE users ADD COLUMN sms_otp TEXT",
    "otp_expires_at": "ALTER TABLE users ADD COLUMN otp_expires_at TIMESTAMP",
    "session_version": "ALTER TABLE users ADD COLUMN session_version INTEGER NOT NULL DEFAULT 0",
    "last_active": "ALTER TABLE users ADD COLUMN last_active TIMESTAMP",
    "last_ip": "ALTER TABLE users ADD COLUMN last_ip TEXT",
    "user_agent": "ALTER TABLE users ADD COLUMN user_agent TEXT",
    "is_mfa_enabled": "ALTER TABLE users ADD COLUMN is_mfa_enabled BOOLEAN DEFAULT FALSE",
    "mfa_secret": "ALTER TABLE users ADD COLUMN mfa_secret TEXT",
    "solved_labs": "ALTER TABLE users ADD COLUMN solved_labs TEXT",
    "leaderboard_efficiency_total": "ALTER TABLE users ADD COLUMN leaderboard_efficiency_total INTEGER DEFAULT 0",
    "leaderboard_efficiency_count": "ALTER TABLE users ADD COLUMN leaderboard_efficiency_count INTEGER DEFAULT 0",
    "leaderboard_clean_code_total": "ALTER TABLE users ADD COLUMN leaderboard_clean_code_total INTEGER DEFAULT 0",
    "leaderboard_clean_code_count": "ALTER TABLE users ADD COLUMN leaderboard_clean_code_count INTEGER DEFAULT 0",
    "leaderboard_current_rank": "ALTER TABLE users ADD COLUMN leaderboard_current_rank INTEGER",
    "leaderboard_previous_rank": "ALTER TABLE users ADD COLUMN leaderboard_previous_rank INTEGER",
    "avatar_photo": "ALTER TABLE users ADD COLUMN avatar_photo TEXT",
    "profile_bio": "ALTER TABLE users ADD COLUMN profile_bio TEXT",
    "github_url": "ALTER TABLE users ADD COLUMN github_url TEXT",
    "portfolio_url": "ALTER TABLE users ADD COLUMN portfolio_url TEXT",
    "notification_preferences": "ALTER TABLE users ADD COLUMN notification_preferences TEXT DEFAULT '{}'",
    "google_sub": "ALTER TABLE users ADD COLUMN google_sub VARCHAR(255)",
    "mentor_limit": "ALTER TABLE users ADD COLUMN mentor_limit INTEGER",
    "is_pro": "ALTER TABLE users ADD COLUMN is_pro BOOLEAN NOT NULL DEFAULT FALSE",
}

CHALLENGE_ATTEMPT_COLUMN_MIGRATIONS: dict[str, str] = {
    "last_successful_code": "ALTER TABLE challenge_attempts ADD COLUMN last_successful_code TEXT",
    "is_success": "ALTER TABLE challenge_attempts ADD COLUMN is_success BOOLEAN DEFAULT FALSE",
    "clean_code_score": "ALTER TABLE challenge_attempts ADD COLUMN clean_code_score INTEGER",
    "time_to_solve_seconds": "ALTER TABLE challenge_attempts ADD COLUMN time_to_solve_seconds INTEGER",
    "attempts_count": "ALTER TABLE challenge_attempts ADD COLUMN attempts_count INTEGER NOT NULL DEFAULT 0",
}

AI_MENTOR_QUOTA_COLUMN_MIGRATIONS: dict[str, str] = {
    "chat_history": "ALTER TABLE ai_mentor_quotas ADD COLUMN chat_history TEXT",
}


def run_db_migrations(engine: Engine) -> None:
    """Apply small SQLite-compatible schema repairs for deployments without Alembic."""
    inspector = inspect(engine)
    table_names = inspector.get_table_names()
    if "users" not in table_names:
        return

    existing_columns = {column["name"] for column in inspector.get_columns("users")}
    with engine.begin() as conn:
        for column_name, statement in USER_COLUMN_MIGRATIONS.items():
            if column_name in existing_columns:
                continue
            logger.info("Applying lightweight DB migration for users.%s", column_name)
            conn.execute(text(statement))
        # One Google account signs in to one account. ALTER TABLE cannot add the constraint itself.
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_google_sub ON users (google_sub)"))

    if "support_tickets" in table_names:
        columns = {column["name"] for column in inspector.get_columns("support_tickets")}
        if "archived_at" not in columns:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE support_tickets ADD COLUMN archived_at TIMESTAMP"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_support_tickets_archived_at ON support_tickets (archived_at)"))

    if "account_notifications" in table_names:
        columns = {column["name"] for column in inspector.get_columns("account_notifications")}
        if "recipient" not in columns:
            logger.info("Applying lightweight DB migration for account_notifications.recipient")
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE account_notifications ADD COLUMN recipient VARCHAR(320)"))

    if "challenge_attempts" not in table_names:
        return

    existing_columns = {column["name"] for column in inspector.get_columns("challenge_attempts")}
    with engine.begin() as conn:
        for column_name, statement in CHALLENGE_ATTEMPT_COLUMN_MIGRATIONS.items():
            if column_name in existing_columns:
                continue
            logger.info("Applying lightweight DB migration for challenge_attempts.%s", column_name)
            conn.execute(text(statement))

    if "ai_mentor_quotas" not in table_names:
        return

    existing_columns = {column["name"] for column in inspector.get_columns("ai_mentor_quotas")}
    with engine.begin() as conn:
        for column_name, statement in AI_MENTOR_QUOTA_COLUMN_MIGRATIONS.items():
            if column_name in existing_columns:
                continue
            logger.info("Applying lightweight DB migration for ai_mentor_quotas.%s", column_name)
            conn.execute(text(statement))
