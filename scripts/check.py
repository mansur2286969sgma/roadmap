"""Create/migrate the dedicated test database and run all checks inside Docker."""

import os
import subprocess
import sys

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.config import settings


def main() -> None:
    source = make_url(settings.database_url)
    target = source.set(database="road_priority_test")
    admin = create_engine(source.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        if not conn.scalar(text("SELECT 1 FROM pg_database WHERE datname='road_priority_test'")):
            conn.execute(text("CREATE DATABASE road_priority_test"))
    admin.dispose()
    env = dict(
        os.environ,
        DATABASE_URL=target.render_as_string(hide_password=False),
        TEST_DATABASE_URL=target.render_as_string(hide_password=False),
    )
    subprocess.run(["alembic", "upgrade", "head"], env=env, check=True)
    subprocess.run(["ruff", "check", "."], check=True)
    subprocess.run(["ruff", "format", "--check", "."], check=True)
    subprocess.run([sys.executable, "-m", "pytest", "-q", *sys.argv[1:]], env=env, check=True)


if __name__ == "__main__":
    main()
