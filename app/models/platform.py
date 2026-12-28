from sqlalchemy import Column, String, Text

from app.db.session import Base


class PlatformSetting(Base):
    """One admin-controlled platform option, stored as JSON."""
    __tablename__ = "platform_settings"

    key = Column(String(40), primary_key=True)
    value = Column(Text, nullable=False)
