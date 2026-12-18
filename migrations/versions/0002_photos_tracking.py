"""Photos attached to defects and private tracking links for reports."""

from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade() -> None:
    op.execute("""
    ALTER TABLE reports ADD COLUMN tracking_token varchar(32);
    CREATE UNIQUE INDEX ux_reports_tracking_token ON reports(tracking_token);
    CREATE TABLE photos (
        id SERIAL PRIMARY KEY,
        defect_id integer NOT NULL REFERENCES defects(id),
        report_id integer REFERENCES reports(id),
        kind varchar(10) NOT NULL CHECK (kind IN ('report','after')),
        file_key varchar(32) NOT NULL UNIQUE,
        width integer NOT NULL CHECK (width > 0),
        height integer NOT NULL CHECK (height > 0),
        caption text,
        hidden boolean NOT NULL DEFAULT false,
        created_at timestamptz NOT NULL
    );
    CREATE INDEX ix_photos_defect_id ON photos(defect_id);
    CREATE UNIQUE INDEX ux_photos_report_id ON photos(report_id) WHERE report_id IS NOT NULL;
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS photos")
    op.execute("ALTER TABLE reports DROP COLUMN IF EXISTS tracking_token")
