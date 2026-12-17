# PostgreSQL 16 + PostGIS 3 for both amd64 and arm64 (Oracle Ampere, Raspberry Pi, Apple Silicon).
# The official postgis/postgis image is published for amd64 only.
FROM postgres:16-bookworm
RUN apt-get update \
    && apt-get install -y --no-install-recommends postgresql-16-postgis-3 \
    && rm -rf /var/lib/apt/lists/*
