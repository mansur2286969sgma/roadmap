"""Defect area in square metres and repair rates for the cost estimate."""

from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade() -> None:
    for table in ("reports", "defects"):
        op.execute(f"""
        ALTER TABLE {table}
            ADD COLUMN area_m2 double precision CHECK (area_m2 > 0 AND area_m2 <= 100),
            ADD COLUMN area_source varchar(10) CHECK (area_source IN ('photo','manual'));
        """)
    op.execute("""
    INSERT INTO app_settings VALUES ('repair_rates',
        '{"callout": 20000, "per_m2": {"pothole": 25000, "bump": 20000, "marking": 6000}}');
    """)


def downgrade() -> None:
    op.execute("DELETE FROM app_settings WHERE key = 'repair_rates'")
    for table in ("reports", "defects"):
        op.execute(f"ALTER TABLE {table} DROP COLUMN area_m2, DROP COLUMN area_source")
