"""Data-quality checks on the warehouse built from the sample: completeness, keys, money,
privacy, and that every attribution model hands out exactly the same total credit."""

from __future__ import annotations

import pytest

from tests.helpers import scalar

pytestmark = pytest.mark.db


def test_duplicate_webhooks_are_loaded_once(pg):
    assert scalar(pg, "SELECT COUNT(*) - COUNT(DISTINCT event_id) FROM marts.fact_payments") == 0


def test_payments_reconcile_to_the_cent(pg):
    staged = scalar(
        pg,
        """
        SELECT SUM(CASE WHEN type = 'charge.succeeded' THEN amount ELSE -amount END)
        FROM staging.payments""",
    )
    assert scalar(pg, "SELECT SUM(amount) FROM marts.fact_payments") == staged
    assert scalar(pg, "SELECT SUM(net_revenue) FROM marts.dim_customer") == staged


def test_every_session_has_a_channel_and_date(pg):
    assert (
        scalar(
            pg,
            """
        SELECT COUNT(*) FROM marts.fact_sessions
        WHERE channel_key IS NULL OR date_key IS NULL""",
        )
        == 0
    )


def test_every_channel_appears(pg):
    assert scalar(pg, "SELECT COUNT(DISTINCT channel_key) FROM marts.fact_sessions") == 7


def test_every_valid_event_lands_in_a_session(pg):
    assert scalar(pg, "SELECT COUNT(*) FROM staging.web_events") == scalar(
        pg, "SELECT SUM(pageviews) FROM marts.fact_sessions"
    ) + scalar(pg, "SELECT COUNT(*) FROM staging.web_events WHERE event_type <> 'page_view'")


def test_some_people_are_stitched_across_devices(pg):
    assert scalar(pg, "SELECT COUNT(*) FROM marts.dim_customer WHERE devices > 1") > 0


def test_marts_hold_no_personal_data(pg):
    assert (
        scalar(
            pg,
            """
        SELECT COUNT(*) FROM information_schema.columns
        WHERE table_schema = 'marts'
          AND column_name IN ('email', 'first_name', 'last_name', 'company')""",
        )
        == 0
    )


def test_each_person_gets_one_unit_of_credit_per_model(pg):
    assert (
        scalar(
            pg,
            """
        SELECT COUNT(*) FROM (
            SELECT model, person_key, SUM(credit) AS total
            FROM analytics.v_attribution GROUP BY model, person_key
        ) AS t WHERE ABS(total - 1) > 1e-9""",
        )
        == 0
    )


def test_every_model_credits_the_same_totals(pg):
    rows = pg.exec_driver_sql(
        "SELECT model, SUM(trials), SUM(customers) FROM analytics.v_channel_kpis GROUP BY model"
    ).all()
    assert len({(round(float(t), 1), round(float(c), 1)) for _, t, c in rows}) == 1


def test_channel_spend_matches_the_ad_spend_fact(pg):
    per_model = scalar(
        pg,
        """
        SELECT SUM(spend) FROM analytics.v_channel_kpis WHERE model = 'Last touch'""",
    )
    assert per_model == scalar(pg, "SELECT SUM(spend) FROM marts.fact_ad_spend")


def test_customers_never_exceed_trials_in_the_funnel(pg):
    assert (
        scalar(
            pg,
            """
        SELECT COUNT(*) FROM analytics.v_funnel_by_channel
        WHERE customers > trial_sessions""",
        )
        == 0
    )
