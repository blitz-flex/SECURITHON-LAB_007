"""Run python -m scripts.create_admin to provision a new administrator."""
from getpass import getpass

from pydantic import ValidationError

from app.core.security import get_password_hash
from app.db.session import Base, SessionLocal, engine
from app.db.migrations import run_db_migrations
from app.models.user import User
from app.schemas.user import UserCreate


def init_admin():
    Base.metadata.create_all(engine)
    run_db_migrations(engine)
    with SessionLocal() as db:
        if db.query(User).filter_by(username="admin").first():
            raise SystemExit("Account exists. Review its identity and role before making changes.")
        email = input("Administrator email: ").strip()
        password = getpass("New password (12 characters minimum): ")
        if len(password) < 12 or password != getpass("Confirm password: "):
            raise SystemExit("Passwords must match and contain at least 12 characters.")
        try:
            account = UserCreate(username="admin", email=email, password=password)
        except ValidationError as error:
            # The error's own text would repeat the password.
            fields = ", ".join(str(item["loc"][0]) for item in error.errors())
            raise SystemExit(f"Invalid {fields}. Passwords need 12 to 100 characters, a letter and a number.") from None
        db.add(User(username=account.username, email=account.email, is_superuser=True,
                    hashed_password=get_password_hash(password)))
        db.commit()


if __name__ == "__main__":
    init_admin()
