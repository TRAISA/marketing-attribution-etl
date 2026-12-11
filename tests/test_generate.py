"""Tests for the mock data generator: reproducibility, source formats, injected patterns."""

from __future__ import annotations

import pandas as pd
import pytest

from attribution_etl.generate import PAID_CHANNELS, PLAN_PRICES, generate

IDENTIFY_EVENTS = {"lead_capture", "trial_signup", "login"}
KNOWN_EVENTS = {"page_view", "pricing_view"} | IDENTIFY_EVENTS


@pytest.fixture(scope="module")
def small():
    return generate(seed=7, scale=0.05)


@pytest.fixture(scope="module")
def larger():
    """The published configuration (seed 42, full scale): the numbers the README reports."""
    return generate(seed=42, scale=1.0)


def test_same_seed_gives_identical_data(small):
    again = generate(seed=7, scale=0.05)
    assert small["web_events"] == again["web_events"]
    assert small["payments"] == again["payments"]
    pd.testing.assert_frame_equal(small["crm_contacts"], again["crm_contacts"])
    pd.testing.assert_frame_equal(small["ad_spend"], again["ad_spend"])


def test_different_seed_gives_different_data(small):
    assert generate(seed=8, scale=0.05)["web_events"] != small["web_events"]


def test_events_have_the_tracking_schema(small):
    for doc in small["web_events"][:500]:
        assert {"event_id", "anonymous_id", "event_type", "ts", "url", "referrer", "utm"} <= set(
            doc
        )


def test_only_identify_events_carry_an_email(small):
    for doc in small["web_events"]:
        if doc["event_type"] in IDENTIFY_EVENTS:
            assert "@" in doc["email"]
        else:
            assert "email" not in doc


def test_a_few_events_are_malformed_on_purpose(small):
    bad = [
        d
        for d in small["web_events"]
        if d["anonymous_id"] is None or d["event_type"] not in KNOWN_EVENTS
    ]
    assert 0 < len(bad) < 0.01 * len(small["web_events"])


def test_some_webhooks_are_delivered_twice(small):
    ids = pd.Series([w["event_id"] for w in small["payments"]])
    assert ids.duplicated().sum() > 0


def test_payments_belong_to_crm_customers(small):
    emails = {w["data"]["customer_email"] for w in small["payments"]}
    customers = small["crm_contacts"].query("lifecycle_stage in ['customer', 'churned']")
    assert emails <= set(customers["email"])


def test_charges_use_list_prices(small):
    for w in small["payments"]:
        assert w["data"]["amount"] == PLAN_PRICES[w["data"]["plan"]]
        assert w["data"]["currency"] == "CAD"


def test_ad_spend_covers_only_paid_and_sponsored_channels(small):
    assert set(small["ad_spend"]["channel"]) <= set(PAID_CHANNELS) | {"Newsletter"}
    assert (small["ad_spend"]["spend"] > 0).all()


# --- Injected patterns (ground truth, before any ETL) -------------------------------------


@pytest.fixture(scope="module")
def channel_truth(larger) -> pd.DataFrame:
    """Customers, revenue, plan value and ROAS by the channel of the trial signup."""
    people = larger["_people"]
    pay = pd.json_normalize(larger["payments"]).drop_duplicates("event_id")
    pay["signed"] = pay["data.amount"].where(pay["type"] == "charge.succeeded", -pay["data.amount"])
    people = people.assign(
        revenue=people["email"].map(pay.groupby("data.customer_email")["signed"].sum()).fillna(0),
        mrr=people["plan"].map(PLAN_PRICES),
    )
    customers = people[people["customer_since"].notna()]
    g = customers.groupby("trial_channel").agg(
        customers=("email", "count"), revenue=("revenue", "sum"), avg_mrr=("mrr", "mean")
    )
    g["spend"] = larger["ad_spend"].groupby("channel")["spend"].sum()
    g["roas"] = g["revenue"] / g["spend"]
    g["cac"] = g["spend"] / g["customers"]
    return g


def test_newsletter_has_the_best_roas(channel_truth):
    roas = channel_truth["roas"].dropna()
    assert roas.idxmax() == "Newsletter"


def test_linkedin_buyers_choose_the_biggest_plans(channel_truth):
    assert channel_truth.loc[list(PAID_CHANNELS), "avg_mrr"].idxmax() == "LinkedIn"


def test_linkedin_has_the_highest_cac(channel_truth):
    assert channel_truth["cac"].dropna().idxmax() == "LinkedIn"


def test_meta_visits_rarely_convert(larger):
    sessions = larger["_sessions"]
    people = larger["_people"]
    customers = people[people["customer_since"].notna()]
    rate = customers.groupby("first_channel").size() / sessions.groupby("channel").size()
    assert rate[list(PAID_CHANNELS)].idxmin() == "Meta"
