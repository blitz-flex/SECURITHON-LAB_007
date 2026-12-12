from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

import os
from datetime import UTC, datetime

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Default to data/app.db if no environment variable is provided
SQLALCHEMY_DATABASE_URL = os.getenv("DATABASE_URL")
if not SQLALCHEMY_DATABASE_URL:
    data_dir = os.path.join(os.path.dirname(BASE_DIR), "data")
    os.makedirs(data_dir, exist_ok=True)
    SQLALCHEMY_DATABASE_URL = f"sqlite:///{data_dir}/app.db"

is_sqlite = SQLALCHEMY_DATABASE_URL.startswith("sqlite")
connect_args = {"check_same_thread": False} if is_sqlite else {}
engine = create_engine(SQLALCHEMY_DATABASE_URL, connect_args=connect_args)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


def utc_now() -> datetime:
    """Keep UTC timestamps compatible with existing timezone-naive columns."""
    return datetime.now(UTC).replace(tzinfo=None)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
