from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Index, Integer, LargeBinary, String, Text, UniqueConstraint, false, true
from sqlalchemy.orm import column_property, deferred, relationship
from app.core.security import NO_PASSWORD
from app.db.session import Base, utc_now

class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    full_name = Column(String, index=True)
    username = Column(String, unique=True, index=True, nullable=False)
    email = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    google_sub = Column(String(255), unique=True, index=True, nullable=True)  # Google's fixed account id
    is_active = Column(Boolean(), default=True)
    is_superuser = Column(Boolean(), default=False)
    session_version = Column(Integer, nullable=False, default=0)
    points = Column(Integer, default=0)
    solved_labs = Column(Text, nullable=True)  # JSON array of challenge ids
    leaderboard_efficiency_total = Column(Integer, default=0)
    leaderboard_efficiency_count = Column(Integer, default=0)
    leaderboard_clean_code_total = Column(Integer, default=0)
    leaderboard_clean_code_count = Column(Integer, default=0)
    leaderboard_current_rank = Column(Integer, nullable=True)
    leaderboard_previous_rank = Column(Integer, nullable=True)
    is_mfa_enabled = Column(Boolean(), default=False)
    mfa_secret = Column(String, nullable=True)
    phone_number = Column(String, nullable=True)   # Optional phone number
    sms_otp = Column(String, nullable=True)         # Current OTP code (reused for Email OTP)
    otp_expires_at = Column(DateTime, nullable=True) # OTP expiry
    last_active = Column(DateTime, default=utc_now)
    last_ip = Column(String, nullable=True)
    user_agent = Column(String, nullable=True)
    created_at = Column(DateTime, default=utc_now)
    avatar_photo = deferred(Column(Text, nullable=True))
    profile_bio = Column(Text, nullable=True)
    github_url = Column(Text, nullable=True)
    portfolio_url = Column(Text, nullable=True)
    notification_preferences = Column(Text, nullable=True, default='{}')
    notification_language = Column(String(2), nullable=False, default="en", server_default="en")
    mentor_history_enabled = Column(Boolean, nullable=False, default=True, server_default=true())
    public_profile_visible = Column(Boolean, nullable=False, default=True, server_default=true())
    public_avatar_visible = Column(Boolean, nullable=False, default=True, server_default=true())
    public_bio_visible = Column(Boolean, nullable=False, default=True, server_default=true())
    public_links_visible = Column(Boolean, nullable=False, default=True, server_default=true())
    leaderboard_alias = Column(String(32), nullable=True)
    mentor_history_revision = Column(Integer, nullable=False, default=0, server_default="0")
    is_pro = Column(Boolean, nullable=False, default=False, server_default=false())  # the paid plan; see services/plans.py
    mentor_limit = Column(Integer, nullable=True)  # questions a week for each lab; empty: the limit of the platform

    ai_mentor_quotas = relationship("AIMentorQuota", back_populates="user", cascade="all, delete-orphan")
    challenge_attempts = relationship("ChallengeAttempt", back_populates="user", cascade="all, delete-orphan")
    sessions = relationship("AccountSession", cascade="all, delete-orphan")
    authenticator = relationship("AccountAuthenticator", cascade="all, delete-orphan", uselist=False)
    recovery_codes = relationship("AccountRecoveryCode", cascade="all, delete-orphan")
    passkeys = relationship("AccountPasskey", cascade="all, delete-orphan")
    security_challenges = relationship("AccountSecurityChallenge", cascade="all, delete-orphan")
    notification_events = relationship("AccountNotification", cascade="all, delete-orphan")
    support_tickets = relationship("SupportTicket", cascade="all, delete-orphan")
    security_events = relationship("UserSecurityEvent", cascade="all, delete-orphan")
    failed_sign_ins = relationship("FailedSignIn", cascade="all, delete-orphan")

    @property
    def has_password(self) -> bool:
        return self.hashed_password != NO_PASSWORD

    @property
    def google_linked(self) -> bool:
        return self.google_sub is not None


User.has_avatar = column_property(User.avatar_photo.is_not(None))


class UserSecurityEvent(Base):
    __tablename__ = "user_security_events"
    __table_args__ = (
        Index("ix_user_security_events_account_order", "user_id", "occurred_at", "id"),
        Index("ix_user_security_events_occurred_at", "occurred_at"),
    )

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    action = Column(String(32), nullable=False)
    occurred_at = Column(DateTime, default=utc_now, nullable=False)


class FailedSignIn(Base):
    __tablename__ = "failed_sign_ins"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)  # empty: no such account
    reason = Column(String(16), nullable=False)
    address = Column(String(64), nullable=False)
    user_agent = Column(String(240), nullable=False)
    occurred_at = Column(DateTime, nullable=False, default=utc_now, index=True)


class AIMentorQuota(Base):
    __tablename__ = "ai_mentor_quotas"
    __table_args__ = (UniqueConstraint("user_id", "challenge_id", name="uq_ai_mentor_quota_user_challenge"),)

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    challenge_id = Column(String, nullable=False, index=True)
    used_count = Column(Integer, nullable=False, default=0)
    window_started_at = Column(DateTime, nullable=False, default=utc_now)
    chat_history = Column(Text, nullable=True)
    created_at = Column(DateTime, default=utc_now)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now)

    user = relationship("User", back_populates="ai_mentor_quotas")


class ChallengeAttempt(Base):
    __tablename__ = "challenge_attempts"
    __table_args__ = (UniqueConstraint("user_id", "challenge_id", name="uq_challenge_attempt_user_challenge"),)

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    challenge_id = Column(String, nullable=False, index=True)
    last_successful_code = Column(Text, nullable=True)
    # ── Telemetry fields ────────────────────────────────────────────────────────
    is_success = Column(Boolean(), nullable=True, default=False)      # Ever passed validation
    clean_code_score = Column(Integer, nullable=True)                  # Static patch quality 0–100
    time_to_solve_seconds = Column(Integer, nullable=True)            # Wall-clock seconds first-open → pass
    attempts_count = Column(Integer, nullable=False, default=0)        # Total validation retries (incl. failures)
    # ────────────────────────────────────────────────────────────────────────────
    created_at = Column(DateTime, default=utc_now)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now)

    user = relationship("User", back_populates="challenge_attempts")


class AccountSession(Base):
    __tablename__ = "account_sessions"

    id = Column(String(48), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    version = Column(Integer, nullable=False)
    user_agent = Column(String(240), nullable=False)
    created_at = Column(DateTime, nullable=False, default=utc_now)
    last_active = Column(DateTime, nullable=False, default=utc_now)
    expires_at = Column(DateTime, nullable=False, index=True)


class AccountAuthenticator(Base):
    __tablename__ = "account_authenticators"

    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    encrypted_secret = Column(Text, nullable=False)
    last_counter = Column(Integer, nullable=False)


class AccountRecoveryCode(Base):
    __tablename__ = "account_recovery_codes"

    digest = Column(String(64), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)


class AccountPasskey(Base):
    __tablename__ = "account_passkeys"

    credential_id = Column(String(512), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    public_key = Column(LargeBinary, nullable=False)
    sign_count = Column(Integer, nullable=False)
    name = Column(String(60), nullable=False)
    created_at = Column(DateTime, nullable=False, default=utc_now)


class AccountSecurityChallenge(Base):
    __tablename__ = "account_security_challenges"

    id = Column(String(48), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    session_id = Column(String(48), nullable=True)
    purpose = Column(String(20), nullable=False)
    value = Column(Text, nullable=False)
    expires_at = Column(DateTime, nullable=False, index=True)


class AccountSecurityRate(Base):
    __tablename__ = "account_security_rates"

    key = Column(String(80), primary_key=True)
    window = Column(Integer, primary_key=True)
    attempts = Column(Integer, nullable=False, default=0)


class AccountNotification(Base):
    __tablename__ = "account_notifications"
    __table_args__ = (UniqueConstraint("user_id", "dedupe", name="uq_account_notification_dedupe"),)

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = Column(String(20), nullable=False)
    detail = Column(String(50), nullable=True)
    dedupe = Column(String(96), nullable=True)
    # Set only for a letter to an address the account no longer has.
    recipient = Column(String(320), nullable=True)
    unread = Column(Boolean, nullable=False, default=False)
    email_pending = Column(Boolean, nullable=False, default=False)
    email_attempts = Column(Integer, nullable=False, default=0)
    email_after = Column(DateTime, nullable=False, default=utc_now, index=True)
    created_at = Column(DateTime, nullable=False, default=utc_now, index=True)


class NotificationCatalog(Base):
    __tablename__ = "notification_catalogs"

    track = Column(String(12), primary_key=True)
    seen_ids = Column(Text, nullable=False)


class SupportTicket(Base):
    __tablename__ = "support_tickets"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    subject = Column(String(120), nullable=False)
    status = Column(String(12), nullable=False, default="open")
    updated_at = Column(DateTime, nullable=False, default=utc_now)
    archived_at = Column(DateTime, nullable=True, index=True)
    messages = relationship("SupportMessage", cascade="all, delete-orphan", order_by="SupportMessage.id")


class SupportMessage(Base):
    __tablename__ = "support_messages"

    id = Column(Integer, primary_key=True)
    ticket_id = Column(Integer, ForeignKey("support_tickets.id", ondelete="CASCADE"), nullable=False, index=True)
    body = Column(Text, nullable=False)
    from_support = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, nullable=False, default=utc_now)
