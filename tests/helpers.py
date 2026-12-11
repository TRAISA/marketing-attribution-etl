"""Constants and helpers shared by the test modules."""

from __future__ import annotations

from sqlalchemy import Connection, text

from attribution_etl.config import DATA_DIR

SAMPLE_DIR = DATA_DIR / "sample"
PG_TEST_DB = "kolom_marketing_test"
MONGO_TEST_DB = "kolom_raw_test"

COUNTED_TABLES = [
    "staging.web_events",
    "staging.crm_contacts",
    "staging.payments",
    "staging.ad_spend",
    "marts.dim_customer",
    "marts.fact_sessions",
    "marts.fact_funnel_events",
    "marts.fact_payments",
    "marts.fact_ad_spend",
]


def scalar(conn: Connection, sql: str):
    return conn.execute(text(sql)).scalar()


def table_counts(conn: Connection) -> dict[str, int]:
    return {t: scalar(conn, f"SELECT COUNT(*) FROM {t}") for t in COUNTED_TABLES}
