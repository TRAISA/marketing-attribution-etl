"""Pipeline behaviour: runs are logged, re-runs change nothing, incremental equals full, and a
failed run leaves the last good warehouse in place."""

from __future__ import annotations

from datetime import datetime

import pytest

from attribution_etl import transform
from attribution_etl.load import engine
from tests.conftest import run_sample, seed_sample
from tests.helpers import PG_TEST_DB, scalar, table_counts

pytestmark = pytest.mark.db


def _counts() -> dict[str, int]:
    with engine(PG_TEST_DB).connect() as conn:
        return table_counts(conn)


def test_a_successful_run_is_logged(pg, reference_run):
    row = pg.exec_driver_sql(
        "SELECT status, mode, rows_rejected, events_extracted FROM ops.etl_runs "
        f"WHERE run_id = {reference_run['run_id']}"
    ).one()
    assert row.status == "success" and row.mode == "full"
    assert row.rows_rejected == reference_run["rows_rejected"] > 0  # the sample has bad events
    assert row.events_extracted == reference_run["details"]["web_events"]["read"]


def test_rejected_records_are_kept_with_a_reason(pg, reference_run):
    reasons = [
        r[0]
        for r in pg.exec_driver_sql(
            f"SELECT reason FROM ops.etl_rejects WHERE run_id = {reference_run['run_id']}"
        )
    ]
    assert len(reasons) == reference_run["rows_rejected"]
    assert all(r.split(":")[0] in {"anonymous_id", "event_type"} for r in reasons)


def test_rerunning_changes_nothing(reference_run):
    before = _counts()
    summary = run_sample(full=False)
    assert summary["events_extracted"] == 0  # the watermark skips events already loaded
    assert _counts() == before


def test_incremental_loads_end_up_equal_to_a_full_load(reference_run):
    full_counts = _counts()
    cutoff = datetime(2026, 1, 1)
    seed_sample(keep=lambda doc: doc["ts"] < cutoff)  # MongoDB holds only 2025 events
    run_sample(full=True)
    late = seed_sample(keep=lambda doc: doc["ts"] >= cutoff, append=True)  # 2026 events arrive
    summary = run_sample(full=False)
    assert summary["events_extracted"] == late  # only the new events were read
    assert _counts() == full_counts


def test_a_failed_run_is_logged_and_keeps_the_last_good_warehouse(reference_run, monkeypatch):
    before = _counts()

    def broken(*args, **kwargs):
        raise RuntimeError("transform exploded")

    monkeypatch.setattr(transform, "build_marts", broken)
    with pytest.raises(RuntimeError):
        run_sample(full=False)
    with engine(PG_TEST_DB).connect() as conn:
        status, error = conn.exec_driver_sql(
            "SELECT status, error FROM ops.etl_runs ORDER BY run_id DESC LIMIT 1"
        ).one()
        assert status == "failed" and "transform exploded" in error
    assert _counts() == before


def test_views_exist(pg):
    views = {
        r[0]
        for r in pg.exec_driver_sql(
            "SELECT table_name FROM information_schema.views WHERE table_schema = 'analytics'"
        )
    }
    assert {
        "v_touchpoints",
        "v_attribution",
        "v_channel_kpis",
        "v_funnel_by_channel",
        "v_campaign_performance",
        "v_monthly_marketing",
        "v_journey_summary",
    } <= views
    assert scalar(pg, "SELECT COUNT(*) FROM analytics.v_channel_kpis") == 3 * 7  # models x channels
