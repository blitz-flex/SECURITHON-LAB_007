import re
from datetime import datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict, EmailStr, Field, HttpUrl, field_validator


class UserBase(BaseModel):
    username: str
    email: Optional[str] = None
    full_name: Optional[str] = None
    points: int = 0
    is_superuser: bool = False
    is_mfa_enabled: bool = False
    solved_labs: Optional[str] = None

    @field_validator('username')
    @classmethod
    def validate_username(cls, v: str) -> str:
        if not v:
            raise ValueError("Username cannot be empty.")
        v_stripped = v.strip()
        if not v_stripped:
            raise ValueError("Username cannot consist purely of whitespace.")
        if len(v_stripped) < 3 or len(v_stripped) > 30:
            raise ValueError("Username must be between 3 and 30 characters.")
        if not re.match(r'^[a-zA-Z0-9_-]+$', v_stripped):
            raise ValueError("Username can only contain letters, numbers, underscores, and hyphens (no spaces allowed).")
        return v_stripped

    @field_validator('full_name')
    @classmethod
    def validate_full_name(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            v_stripped = v.strip()
            return v_stripped if v_stripped else None
        return v


class UserCreate(UserBase):
    password: str
    email: EmailStr

    @field_validator('email')
    @classmethod
    def validate_email(cls, v: EmailStr) -> str:
        if v:
            return v.strip().lower()
        return v

    @field_validator('password')
    @classmethod
    def validate_password(cls, v: str) -> str:
        if not v:
            raise ValueError("Password cannot be empty.")
        if not v.strip():
            raise ValueError("Password cannot consist purely of whitespace.")
        if len(v) < 6:
            raise ValueError("Password must be at least 6 characters long.")
        return v


class UserUpdate(UserBase):
    password: Optional[str] = None


class UserProfileUpdate(BaseModel):
    full_name: Optional[str] = None
    email: Optional[EmailStr] = None
    password: Optional[str] = None
    current_password: Optional[str] = None
    security_code: str = Field(default="", max_length=60)
    profile_bio: str | None = Field(default=None, max_length=240)
    github_url: HttpUrl | None = None
    portfolio_url: HttpUrl | None = None

    @field_validator("profile_bio", "github_url", "portfolio_url", mode="before")
    @classmethod
    def trim_profile_details(cls, value):
        return (value.strip() or None) if isinstance(value, str) else value

    @field_validator("github_url", "portfolio_url")
    @classmethod
    def validate_profile_links(cls, value: HttpUrl | None, info) -> HttpUrl | None:
        if value is None:
            return None
        if value.username or value.password:
            raise ValueError("Profile links cannot contain credentials.")
        if info.field_name == "github_url" and value.host not in {"github.com", "www.github.com"}:
            raise ValueError("Enter a link on github.com.")
        return value


class UserInDBBase(UserBase):
    model_config = ConfigDict(from_attributes=True)


class User(UserInDBBase):
    pass


class CurrentUserProfile(User):
    created_at: Optional[datetime] = None
    has_avatar: bool = False
    profile_bio: str | None = None
    github_url: str | None = None
    portfolio_url: str | None = None


class SecurityEvent(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    action: str
    occurred_at: datetime


class UserInDB(UserInDBBase):
    hashed_password: str
