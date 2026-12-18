"""Delete the synthetic demo data and keep real reports.

Run in Docker:  docker compose exec app python -m scripts.clear_demo
Bring demo data back into an empty database:  python -m scripts.seed
"""

from app.database import SessionLocal
from app.services.demo import clear_synthetic


def main() -> None:
    with SessionLocal() as session:
        result = clear_synthetic(session)
        session.commit()
    print(
        f"Removed {result['reports_removed']} synthetic reports and "
        f"{result['defects_removed']} defects; kept {result['defects_kept']} defects "
        f"with real reports. Reports left: {result['reports_left']}. "
        "Automatic demo seeding is now off for this database."
    )


if __name__ == "__main__":
    main()
