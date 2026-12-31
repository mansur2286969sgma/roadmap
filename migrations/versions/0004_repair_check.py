"""AI comparison of the photos before and after a repair."""

from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade() -> None:
    op.execute("""
    ALTER TABLE photos
        ADD COLUMN verdict varchar(20) CHECK (
            verdict IN ('fixed','partial','not_fixed','different_place','unclear')
        ),
        ADD COLUMN verdict_note text;
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE photos DROP COLUMN verdict, DROP COLUMN verdict_note")
