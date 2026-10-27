"""Create PostGIS schema and initialize reference data."""

from alembic import op

revision = "0001"
down_revision = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")
    op.execute("""
    CREATE TABLE defects (
        id SERIAL PRIMARY KEY,
        centroid geography(POINT,4326) NOT NULL,
        defect_type varchar(20) NOT NULL CHECK (defect_type IN ('pothole','bump','manhole','marking')),
        max_severity integer NOT NULL CHECK (max_severity BETWEEN 1 AND 5),
        road_class varchar(20) NOT NULL CHECK (road_class IN ('local','main','arterial')),
        confirmations_count integer NOT NULL CHECK (confirmations_count >= 1),
        status varchar(20) NOT NULL CHECK (status IN ('new','confirmed','in_progress','fixed')),
        first_reported_at timestamptz NOT NULL,
        updated_at timestamptz NOT NULL
    );
    CREATE INDEX idx_defects_centroid ON defects USING gist (centroid);
    CREATE INDEX ix_defects_status ON defects(status);
    CREATE TABLE reports (
        id SERIAL PRIMARY KEY,
        location geography(POINT,4326) NOT NULL,
        defect_type varchar(20) NOT NULL CHECK (defect_type IN ('pothole','bump','manhole','marking')),
        severity integer NOT NULL CHECK (severity BETWEEN 1 AND 5),
        road_class varchar(20) NOT NULL CHECK (road_class IN ('local','main','arterial')),
        description text,
        created_at timestamptz NOT NULL,
        defect_id integer NOT NULL REFERENCES defects(id)
    );
    CREATE INDEX idx_reports_location ON reports USING gist(location);
    CREATE INDEX ix_reports_defect_id ON reports(defect_id);
    CREATE TABLE status_history (
        id SERIAL PRIMARY KEY,
        defect_id integer NOT NULL REFERENCES defects(id),
        old_status varchar(20) NOT NULL,
        new_status varchar(20) NOT NULL,
        changed_at timestamptz NOT NULL
    );
    CREATE INDEX ix_status_history_defect_id ON status_history(defect_id);
    CREATE TABLE repair_costs (
        defect_type varchar(20) NOT NULL,
        severity integer NOT NULL CHECK (severity BETWEEN 1 AND 5),
        estimated_cost integer NOT NULL CHECK (estimated_cost > 0 AND estimated_cost % 1000 = 0),
        PRIMARY KEY (defect_type, severity)
    );
    INSERT INTO repair_costs
        SELECT t.name, s, t.base * s
        FROM (VALUES ('pothole',30000),('bump',25000),('manhole',50000),('marking',15000))
        AS t(name,base) CROSS JOIN generate_series(1,5) AS s;
    CREATE TABLE app_settings (key varchar(100) PRIMARY KEY, value json NOT NULL);
    INSERT INTO app_settings VALUES ('weights',
        '{"severity": 0.4,"confirmations": 0.25,"road_class": 0.2,"age": 0.15}');
    """)


def downgrade() -> None:
    for table in ("status_history", "reports", "defects", "repair_costs", "app_settings"):
        op.execute(f"DROP TABLE {table}")
