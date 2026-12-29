"""
CRUD / Repository Layer — User
All database interactions for the User model live here.
Endpoints must NOT call db.query(User) directly — use this module instead.
"""
from collections.abc import Sequence
from datetime import timedelta
from typing import Optional
import json
import secrets

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.engine import Row
from sqlalchemy.orm import Session

from app.db.session import utc_now
from app.models.user import User, UserSecurityEvent
from app.schemas.user import UserCreate, UserProfileUpdate
from app.core.security import get_password_hash, verify_totp, get_current_totp_code

from app.services.notifications import SECURITY_ALERTS, enqueue, warn_former_address


SECURITY_EVENT_RETENTION = timedelta(days=90)


class CRUDUser:
    # ── Read ────────────────────────────────────────────────────────────────

    def get(self, db: Session, user_id: int) -> Optional[User]:
        """Fetch a user by primary key."""
        return db.query(User).filter(User.id == user_id).first()

    def get_by_username(self, db: Session, username: str) -> Optional[User]:
        """Fetch a user by username (case-sensitive)."""
        return db.query(User).filter(User.username == username).first()

    def get_avatar_photo(self, db: Session, username: str, *, include_private: bool = False) -> str | None:
        statement = select(User.avatar_photo).where(User.username == username)
        if not include_private:
            statement = statement.where(User.is_active.is_(True),
                                        User.public_profile_visible.is_(True), User.public_avatar_visible.is_(True),
                                        User.leaderboard_alias.is_(None))
        return db.execute(statement).scalar_one_or_none()

    def get_by_email(self, db: Session, email: str) -> Optional[User]:
        """Fetch a user by email address."""
        return db.query(User).filter(User.email == email).first()

    def get_by_username_or_email(self, db: Session, username: str, email: str) -> Optional[User]:
        """Check whether a username OR email is already taken (used during registration)."""
        return (
            db.query(User)
            .filter((User.username == username) | (func.lower(User.email) == email.lower()))
            .first()
        )

    # ── Create ──────────────────────────────────────────────────────────────

    def create(self, db: Session, *, obj_in: UserCreate, session_version: int = 0) -> User:
        """Create a new user with a bcrypt-hashed password."""
        return self.add(db, username=obj_in.username, email=obj_in.email, full_name=obj_in.full_name,
                        hashed_password=get_password_hash(obj_in.password), session_version=session_version)

    def add(self, db: Session, **fields) -> User:
        """Store a new account whose password, if it has one, is already hashed."""
        db_user = User(**fields)
        db.add(db_user)
        db.commit()
        db.refresh(db_user)
        return db_user

    # ── Update — Profile ─────────────────────────────────────────────────────

    def update_profile(self, db: Session, *, db_user: User, obj_in: UserProfileUpdate) -> User:
        """Update account details and explicitly supplied profile fields."""
        if obj_in.full_name is not None:
            db_user.full_name = obj_in.full_name
        if obj_in.password is not None:
            db_user.hashed_password = get_password_hash(obj_in.password)
            db_user.session_version += 1
            self.record_security_event(db, db_user, "password_changed")
        if "profile_bio" in obj_in.model_fields_set:
            db_user.profile_bio = obj_in.profile_bio
        for field in ("github_url", "portfolio_url"):
            if field in obj_in.model_fields_set:
                value = getattr(obj_in, field)
                setattr(db_user, field, str(value) if value else None)
        db.add(db_user)
        db.commit()
        db.refresh(db_user)
        return db_user

    def change_email(self, db: Session, *, db_user: User, address: str) -> User:
        """Switch to an address once the code sent to it has been entered."""
        self.record_security_event(db, db_user, "email_changed")
        warn_former_address(db, db_user, db_user.email)
        db_user.email = address
        db.commit()
        db.refresh(db_user)
        return db_user


    # ── Lab progress (solved challenge ids) ─────────────────────────────────

    def get_solved_labs(self, db_user: User) -> list[str]:
        from app.services.tactical_stats_service import parse_solved_labs

        return parse_solved_labs(db_user.solved_labs)

    def set_solved_labs(self, db: Session, *, db_user: User, lab_ids: list[str]) -> User:
        user = self.get(db, db_user.id)
        if user is None:
            user = db.merge(db_user)
        user.solved_labs = json.dumps(sorted(set(lab_ids)))
        db.add(user)
        db.commit()
        db.refresh(user)
        return user

    def add_solved_lab(self, db: Session, *, db_user: User, lab_id: str) -> User:
        from app.services.tactical_stats_service import merge_solved_labs

        merged = merge_solved_labs(db_user.solved_labs, [lab_id])
        return self.set_solved_labs(db, db_user=db_user, lab_ids=merged)

    def remove_solved_lab(self, db: Session, *, db_user: User, lab_id: str) -> User:
        current = self.get_solved_labs(db_user)
        return self.set_solved_labs(
            db, db_user=db_user, lab_ids=[lid for lid in current if lid != lab_id]
        )

    def merge_solved_labs(self, db: Session, *, db_user: User, lab_ids: list[str]) -> User:
        from app.services.tactical_stats_service import merge_solved_labs

        merged = merge_solved_labs(db_user.solved_labs, lab_ids)
        return self.set_solved_labs(db, db_user=db_user, lab_ids=merged)

    # ── Leaderboard ──────────────────────────────────────────────────────────

    @staticmethod
    def _ranked_players():
        eligible = (User.is_active.is_(True), User.is_superuser.is_(False), User.username != "admin")
        return (
            select(
                User.id,
                func.row_number().over(order_by=(User.points.desc(), User.id.asc())).label("rank"),
                func.count().over().label("total_players"),
            )
            .where(*eligible)
            .subquery()
        )

    def update_ranks(self, db: Session) -> None:
        db.flush()
        ranked = self._ranked_players()
        # Advance rank history only for players whose rank changed.
        changed = db.execute(
            update(User)
            .where(
                User.id == ranked.c.id,
                or_(User.leaderboard_current_rank.is_(None), User.leaderboard_current_rank != ranked.c.rank),
            )
            .values(
                leaderboard_previous_rank=func.coalesce(User.leaderboard_current_rank, ranked.c.rank),
                leaderboard_current_rank=ranked.c.rank,
            )
            .returning(User.id, User.leaderboard_previous_rank, User.leaderboard_current_rank)
            .execution_options(synchronize_session=False)
        ).all()
        ranks = {uid: current for uid, previous, current in changed if previous != current}
        if ranks:
            for user in db.scalars(select(User).where(User.id.in_(ranks))):
                enqueue(db, user, "rank", str(ranks[user.id]))

    def get_leaderboard(
        self, db: Session, *, viewer_id: int, limit: int, offset: int, include_leaders: bool = False
    ) -> tuple[Sequence[Row], int]:
        """Return the requested ranks, the viewer's row, and the player count."""
        ranked = self._ranked_players()
        requested = or_(ranked.c.rank.between(offset + 1, offset + limit), User.id == viewer_id)
        if include_leaders:
            requested = or_(requested, ranked.c.rank <= 3)
        rows = db.execute(
            select(
                ranked.c.rank,
                ranked.c.total_players,
                User.id,
                User.username,
                User.full_name,
                User.has_avatar.label("has_avatar"),
                User.public_profile_visible,
                User.public_avatar_visible,
                User.leaderboard_alias,
                User.points,
                User.solved_labs,
                User.leaderboard_efficiency_total,
                User.leaderboard_efficiency_count,
                User.leaderboard_clean_code_total,
                User.leaderboard_clean_code_count,
                (User.leaderboard_previous_rank - User.leaderboard_current_rank).label("delta"),
            )
            .join_from(ranked, User, User.id == ranked.c.id)
            .where(requested)
            .order_by(ranked.c.rank)
        ).all()
        total = rows[0].total_players if rows else db.execute(
            select(func.count()).select_from(ranked)
        ).scalar_one()
        return rows, total

    def record_leaderboard_metrics(
        self,
        db: Session,
        *,
        db_user: User,
        efficiency_score: int | None,
        clean_code_score: int | None,
    ) -> User:
        """Persist measured leaderboard metrics from a successful first-time solve."""
        user = db_user
        if efficiency_score is not None:
            user.leaderboard_efficiency_total = (user.leaderboard_efficiency_total or 0) + max(0, min(100, efficiency_score))
            user.leaderboard_efficiency_count = (user.leaderboard_efficiency_count or 0) + 1
        if clean_code_score is not None:
            user.leaderboard_clean_code_total = (user.leaderboard_clean_code_total or 0) + max(0, min(100, clean_code_score))
            user.leaderboard_clean_code_count = (user.leaderboard_clean_code_count or 0) + 1

        return user

    # ── Update — Points ──────────────────────────────────────────────────────

    def update_points(self, db: Session, *, db_user: User, points: int) -> User:
        """Overwrite the user's point total."""
        db_user = db.merge(db_user)
        db_user.points = points
        self.update_ranks(db)
        db.commit()
        db.refresh(db_user)
        return db_user

    # ── MFA — Setup ──────────────────────────────────────────────────────────

    def ensure_mfa_secret(self, db: Session, *, db_user: User) -> User:
        """Generate and persist a TOTP secret if the user doesn't have one yet."""
        if not db_user.mfa_secret:
            chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
            db_user.mfa_secret = "".join(secrets.choice(chars) for _ in range(16))
            db.add(db_user)
            db.commit()
            db.refresh(db_user)
        return db_user

    def build_otpauth_url(self, db_user: User) -> str:
        """Build the otpauth:// URI for QR-code generation."""
        from urllib.parse import quote
        label = quote(f"SecurithonLab:{db_user.username}", safe="")
        return (
            f"otpauth://totp/{label}"
            f"?secret={db_user.mfa_secret}&issuer=SecurithonLab&digits=6&period=30"
        )

    # ── MFA — Enable / Disable ───────────────────────────────────────────────

    def enable_mfa(self, db: Session, *, db_user: User) -> User:
        """Mark MFA as enabled after successful email code verification."""
        return self.set_mfa_enabled(db, db_user=db_user, enabled=True)

    def set_mfa_enabled(self, db: Session, *, db_user: User, enabled: bool) -> User:
        """Toggle MFA on or off."""
        if bool(db_user.is_mfa_enabled) != enabled:
            self.record_security_event(db, db_user, "mfa_enabled" if enabled else "mfa_disabled")
        db_user.is_mfa_enabled = enabled
        db.add(db_user)
        db.commit()
        db.refresh(db_user)
        return db_user

    # ── Activity Tracking ────────────────────────────────────────────────────

    def record_security_event(self, db: Session, user: User, action: str) -> None:
        db.add(UserSecurityEvent(user_id=user.id, action=action))
        if action in SECURITY_ALERTS:
            enqueue(db, user, "security", action)

    def get_recent_security_events(self, db: Session, user_id: int) -> Sequence[UserSecurityEvent]:
        statement = (
            select(UserSecurityEvent)
            .where(
                UserSecurityEvent.user_id == user_id,
                UserSecurityEvent.occurred_at >= utc_now() - SECURITY_EVENT_RETENTION,
            )
            .order_by(UserSecurityEvent.occurred_at.desc(), UserSecurityEvent.id.desc())
            .limit(7)
        )
        return db.scalars(statement).all()

    def purge_expired_security_events(self, db: Session) -> None:
        db.execute(delete(UserSecurityEvent).where(
            UserSecurityEvent.occurred_at < utc_now() - SECURITY_EVENT_RETENTION,
        ))
        db.commit()

    def touch(self, db: Session, *, db_user: User, ip: str, user_agent: str | None = None) -> User:
        """Update last_active timestamp, last known IP address, and user agent."""
        db_user.last_active = utc_now()
        db_user.last_ip = ip
        if user_agent:
            db_user.user_agent = user_agent
        db.add(db_user)
        db.commit()
        db.refresh(db_user)
        return db_user

    # ── Admin: activate user ─────────────────────────────────────────────────

    def activate(self, db: Session, *, db_user: User) -> User:
        """Force-activate a user account (used for admin/superuser recovery)."""
        db_user.is_active = True
        db.add(db_user)
        db.commit()
        db.refresh(db_user)
        return db_user


# Singleton instance — import as `from app.crud import user`
user = CRUDUser()
