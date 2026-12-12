"""Copy an offline SQLite snapshot into an empty, initialized PostgreSQL database."""
from getpass import getpass
from pathlib import Path

from sqlalchemy import MetaData, Table, create_engine, select, text

TABLES = ("users", "challenge_attempts", "ai_mentor_quotas")


def copy_data(source, target):
    schema = MetaData()
    for name in TABLES:
        table = Table(name, schema, autoload_with=target)
        if target.execute(select(table.c.id).limit(1)).first():
            raise ValueError(f"Destination table {name} must be empty")

    for name in TABLES:
        table = schema.tables[name]
        original = Table(name, MetaData(), autoload_with=source)
        for batch in source.execute(select(original)).mappings().partitions(500):
            records = [dict(row) for row in batch]
            if name == "users":
                for row in records:
                    row.update(sms_otp=None, otp_expires_at=None, session_version=(row.get("session_version") or 0) + 1)
            target.execute(table.insert(), records)
        if target.dialect.name == "postgresql":
            target.execute(text(
                f"SELECT setval(pg_get_serial_sequence('{name}', 'id'), "
                f"COALESCE(max(id), 1), count(*) > 0) FROM {name}"
            ))


def main():
    path = Path("data/app.db")
    if not path.is_file():
        raise SystemExit("Missing SQLite snapshot")
    url = getpass("Empty PostgreSQL destination URL: ").strip().replace("postgres://", "postgresql://", 1)
    if not url.startswith("postgresql://"):
        raise SystemExit("Expected a PostgreSQL URL")
    with create_engine(f"sqlite:///{path}").connect() as source, create_engine(url).begin() as target:
        copy_data(source, target)


if __name__ == "__main__":
    main()
