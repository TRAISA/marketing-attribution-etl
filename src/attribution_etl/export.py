"""Export the warehouse to CSV for Power BI and the dashboard.

    dashboards/powerbi/data/star/  a compact star schema for the Power BI model
    dashboards/powerbi/data/kpi/   the KPI views, used by the dashboard and the case study

Sessions are aggregated to one row per day, channel and campaign, so the files stay small.
Every query has a full ORDER BY, so re-exporting the same data gives byte-identical files.

Usage:
    python -m attribution_etl.export
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from attribution_etl.config import EXPORT_DIR
from attribution_etl.load import engine

STAR_TABLES = {
    "dim_date": "SELECT * FROM marts.dim_date ORDER BY date_key",
    "dim_channel": "SELECT * FROM marts.dim_channel ORDER BY channel_key",
    "dim_campaign": "SELECT * FROM marts.dim_campaign ORDER BY campaign_key",
    "dim_model": """
        SELECT * FROM (VALUES (1, 'First touch'), (2, 'Last touch'), (3, 'Linear'))
            AS t(model_key, model) ORDER BY model_key""",
    # One row per person; no email hash or personal data.
    "dim_customer": """
        SELECT person_key, company_size, lifecycle_stage, crm_source, devices,
               first_seen_at, lead_at, trial_at, customer_since, churned_at, plan, mrr,
               net_revenue, (customer_since IS NOT NULL)::INT AS is_customer
        FROM marts.dim_customer ORDER BY person_key""",
    # Sessions and spend per day, channel and campaign (campaign is empty for unpaid traffic).
    "fact_daily_channel": """
        WITH s AS (
            SELECT date_key, channel_key, COALESCE(campaign_key, 0) AS campaign_key,
                   COUNT(*) AS sessions,
                   COUNT(*) FILTER (WHERE viewed_pricing) AS pricing_sessions,
                   COUNT(*) FILTER (WHERE lead_captured) AS lead_sessions,
                   COUNT(*) FILTER (WHERE trial_started) AS trial_sessions
            FROM marts.fact_sessions GROUP BY 1, 2, 3
        ),
        a AS (
            SELECT date_key, channel_key, campaign_key,
                   SUM(spend) AS spend, SUM(clicks) AS clicks, SUM(impressions) AS impressions
            FROM marts.fact_ad_spend GROUP BY 1, 2, 3
        )
        SELECT COALESCE(s.date_key, a.date_key) AS date_key,
               COALESCE(s.channel_key, a.channel_key) AS channel_key,
               NULLIF(COALESCE(s.campaign_key, a.campaign_key), 0) AS campaign_key,
               COALESCE(s.sessions, 0) AS sessions,
               COALESCE(s.pricing_sessions, 0) AS pricing_sessions,
               COALESCE(s.lead_sessions, 0) AS lead_sessions,
               COALESCE(s.trial_sessions, 0) AS trial_sessions,
               COALESCE(a.spend, 0) AS spend,
               COALESCE(a.clicks, 0) AS clicks,
               COALESCE(a.impressions, 0) AS impressions
        FROM s FULL JOIN a
          ON s.date_key = a.date_key AND s.channel_key = a.channel_key
         AND s.campaign_key = a.campaign_key
        ORDER BY 1, 2, 3 NULLS FIRST""",
    # One row per model, person and touchpoint, with the credit it gets for the trial.
    "fact_attribution": """
        SELECT CASE a.model WHEN 'First touch' THEN 1 WHEN 'Last touch' THEN 2 ELSE 3 END
                   AS model_key,
               a.person_key, a.channel_key, a.campaign_key,
               TO_CHAR(c.trial_at, 'YYYYMMDD')::INT AS trial_date_key,
               ROUND(a.credit, 6) AS credit
        FROM analytics.v_attribution AS a
        JOIN marts.dim_customer AS c USING (person_key)
        ORDER BY 1, 2, 3, 4 NULLS FIRST, 6""",
    "fact_payments": """
        SELECT event_id, charge_id, person_key, date_key, created, payment_type, plan, amount
        FROM marts.fact_payments ORDER BY event_id""",
}

KPI_VIEWS = {
    "channel_kpis": "SELECT * FROM analytics.v_channel_kpis ORDER BY model, channel",
    "funnel_by_channel": "SELECT * FROM analytics.v_funnel_by_channel ORDER BY channel",
    "campaign_performance": (
        "SELECT * FROM analytics.v_campaign_performance ORDER BY channel, campaign"
    ),
    "monthly_marketing": (
        "SELECT * FROM analytics.v_monthly_marketing ORDER BY month_start, channel"
    ),
    "journey_summary": "SELECT * FROM analytics.v_journey_summary",
    "etl_runs": """
        SELECT run_id, mode, status, TO_CHAR(started_at, 'YYYY-MM-DD HH24:MI') AS started_at,
               seconds, events_extracted, rows_loaded, rows_rejected
        FROM ops.etl_runs ORDER BY run_id""",
}

# Integer columns that can be NULL; pandas would otherwise write them as 3.0.
NULLABLE_INT_COLUMNS = {"campaign_key", "trial_date_key", "person_key"}


def _tidy(df: pd.DataFrame) -> pd.DataFrame:
    for col in NULLABLE_INT_COLUMNS & set(df.columns):
        df[col] = df[col].astype("Int64")
    if "credit" in df.columns:
        # Linear credits like 1/3 need more than the 2 decimals used for money, or each person's
        # credits would add up to 0.99 in Power BI.
        df["credit"] = df["credit"].map("{:.6f}".format)
    return df


def export_all(database: str | None = None, out_dir: Path = EXPORT_DIR) -> dict[str, int]:
    """Write every star table and KPI view to CSV. Returns rows written per file."""
    eng = engine(database)
    written = {}
    for folder, queries in (("star", STAR_TABLES), ("kpi", KPI_VIEWS)):
        out = out_dir / folder
        out.mkdir(parents=True, exist_ok=True)
        for name, sql in queries.items():
            df = _tidy(pd.read_sql(sql, eng, coerce_float=True))
            df.to_csv(out / f"{name}.csv", index=False, lineterminator="\n", float_format="%.2f")
            written[f"{folder}/{name}"] = len(df)
    return written


def main() -> None:
    for name, rows in export_all().items():
        print(f"{name:<28} {rows:>7,} rows")
    print(f"written to {EXPORT_DIR}")


if __name__ == "__main__":
    main()
