"""The CSV export is the contract with Power BI: every file present, credits add up exactly."""

from __future__ import annotations

import pandas as pd
import pytest

from attribution_etl.export import KPI_VIEWS, STAR_TABLES, export_all
from tests.helpers import PG_TEST_DB

pytestmark = pytest.mark.db


@pytest.fixture(scope="module")
def exported(pg, tmp_path_factory):
    out = tmp_path_factory.mktemp("export")
    return out, export_all(database=PG_TEST_DB, out_dir=out)


def test_every_table_and_view_is_exported(exported):
    out, written = exported
    for name in STAR_TABLES:
        assert (out / "star" / f"{name}.csv").exists()
    for name in KPI_VIEWS:
        assert (out / "kpi" / f"{name}.csv").exists()
    assert len(written) == len(STAR_TABLES) + len(KPI_VIEWS)


def test_each_persons_credits_sum_to_one_in_the_csv(exported):
    out, _ = exported
    attribution = pd.read_csv(out / "star" / "fact_attribution.csv")
    totals = attribution.groupby(["model_key", "person_key"])["credit"].sum()
    assert (totals - 1).abs().max() < 1e-5


def test_daily_spend_matches_the_campaign_view(exported):
    out, _ = exported
    daily = pd.read_csv(out / "star" / "fact_daily_channel.csv")["spend"].sum()
    campaigns = pd.read_csv(out / "kpi" / "campaign_performance.csv")["spend"].sum()
    assert daily == pytest.approx(campaigns, abs=0.05)


def test_no_personal_data_is_exported(exported):
    out, _ = exported
    for path in (out / "star").glob("*.csv"):
        header = path.read_text(encoding="utf-8").splitlines()[0]
        assert not {"email", "email_hash", "first_name", "last_name"} & set(header.split(","))
