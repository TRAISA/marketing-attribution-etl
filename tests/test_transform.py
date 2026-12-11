"""Unit tests for the transform rules: channels, sessions and identity stitching. No database."""

from __future__ import annotations

import pandas as pd
import pytest

from attribution_etl.transform import classify_channel, sessionize, stitch_identities


@pytest.mark.parametrize(
    ("utm_source", "url", "referrer", "expected"),
    [
        ("google", "https://kolom.ai/", "", "Google Ads"),
        ("GOOGLE", "https://kolom.ai/", "", "Google Ads"),  # mixed-case UTM
        (" Facebook ", "https://kolom.ai/", "", "Meta"),
        ("LinkedIn", "https://kolom.ai/", "", "LinkedIn"),
        ("newsletter", "https://kolom.ai/", "", "Newsletter"),
        (None, "https://kolom.ai/?gclid=123", "", "Google Ads"),  # UTM lost, click ID survives
        (None, "https://kolom.ai/?fbclid=9", "", "Meta"),
        (None, "https://kolom.ai/?a=1&li_fat_id=7", "", "LinkedIn"),
        (None, "https://kolom.ai/features", "https://www.google.com/", "Organic"),
        (None, "https://kolom.ai/", "https://duckduckgo.com/", "Organic"),
        (None, "https://kolom.ai/", "https://saasreviews.example/kolom-ai", "Referral"),
        (None, "https://kolom.ai/", "", "Direct"),
        ("", "https://kolom.ai/", None, "Direct"),
    ],
)
def test_classify_channel(utm_source, url, referrer, expected):
    assert classify_channel(utm_source, url, referrer) == expected


def _events(rows: list[tuple]) -> pd.DataFrame:
    cols = [
        "event_id",
        "anonymous_id",
        "event_type",
        "ts",
        "url",
        "referrer",
        "utm_source",
        "utm_campaign",
        "email",
    ]
    df = pd.DataFrame(rows, columns=cols)
    df["ts"] = pd.to_datetime(df["ts"])
    return df


def test_events_within_30_minutes_share_a_session():
    ev = _events(
        [
            (
                "e1",
                "a",
                "page_view",
                "2025-01-01 10:00",
                "https://kolom.ai/",
                "",
                "google",
                "brand-search",
                None,
            ),
            (
                "e2",
                "a",
                "pricing_view",
                "2025-01-01 10:20",
                "https://kolom.ai/pricing",
                "",
                None,
                None,
                None,
            ),
            (
                "e3",
                "a",
                "page_view",
                "2025-01-01 10:45",
                "https://kolom.ai/blog",
                "",
                None,
                None,
                None,
            ),
        ]
    )
    _, sessions = sessionize(ev)
    assert len(sessions) == 1
    s = sessions.iloc[0]
    assert s["channel"] == "Google Ads" and s["campaign"] == "brand-search"
    assert s["pageviews"] == 2 and s["viewed_pricing"]


def test_a_gap_over_30_minutes_starts_a_new_session():
    ev = _events(
        [
            (
                "e1",
                "a",
                "page_view",
                "2025-01-01 10:00",
                "https://kolom.ai/",
                "",
                "google",
                "x",
                None,
            ),
            ("e2", "a", "page_view", "2025-01-01 10:31", "https://kolom.ai/", "", None, None, None),
        ]
    )
    _, sessions = sessionize(ev)
    assert list(sessions["channel"]) == ["Google Ads", "Direct"]  # the return visit is direct


def test_sessions_never_mix_visitors():
    ev = _events(
        [
            ("e1", "a", "page_view", "2025-01-01 10:00", "https://kolom.ai/", "", None, None, None),
            ("e2", "b", "page_view", "2025-01-01 10:01", "https://kolom.ai/", "", None, None, None),
        ]
    )
    events, sessions = sessionize(ev)
    assert len(sessions) == 2
    assert events.groupby("session_id")["anonymous_id"].nunique().max() == 1


def test_trial_and_lead_flags():
    ev = _events(
        [
            ("e1", "a", "page_view", "2025-01-01 10:00", "https://kolom.ai/", "", None, None, None),
            (
                "e2",
                "a",
                "lead_capture",
                "2025-01-01 10:05",
                "https://kolom.ai/g",
                "",
                None,
                None,
                "x@y.example",
            ),
            (
                "e3",
                "a",
                "trial_signup",
                "2025-01-01 10:09",
                "https://kolom.ai/signup",
                "",
                None,
                None,
                "x@y.example",
            ),
        ]
    )
    _, sessions = sessionize(ev)
    assert sessions.iloc[0]["lead_captured"] and sessions.iloc[0]["trial_started"]


def test_two_devices_stitch_to_one_person():
    ev = _events(
        [
            # Laptop: anonymous visit, then a trial signup.
            (
                "e1",
                "laptop",
                "page_view",
                "2025-01-01 10:00",
                "https://kolom.ai/",
                "",
                None,
                None,
                None,
            ),
            (
                "e2",
                "laptop",
                "trial_signup",
                "2025-01-03 09:00",
                "https://kolom.ai/signup",
                "",
                None,
                None,
                "Ann@X.example",
            ),
            # Phone: saw a Meta ad first, logged in a week later.
            (
                "e3",
                "phone",
                "page_view",
                "2024-12-28 20:00",
                "https://kolom.ai/?fbclid=1",
                "",
                None,
                None,
                None,
            ),
            (
                "e4",
                "phone",
                "login",
                "2025-01-10 08:00",
                "https://kolom.ai/app/login",
                "",
                None,
                None,
                "ann@x.example",
            ),
            # A visitor who never identified.
            (
                "e5",
                "stranger",
                "page_view",
                "2025-01-02 12:00",
                "https://kolom.ai/",
                "",
                None,
                None,
                None,
            ),
        ]
    )
    identity = stitch_identities(ev)
    assert identity["laptop"] == identity["phone"] == "ann@x.example"  # case does not matter
    assert "stranger" not in identity


def test_first_identification_wins_on_a_shared_device():
    ev = _events(
        [
            (
                "e1",
                "shared",
                "lead_capture",
                "2025-01-01 10:00",
                "u",
                "",
                None,
                None,
                "first@x.example",
            ),
            ("e2", "shared", "login", "2025-02-01 10:00", "u", "", None, None, "second@x.example"),
        ]
    )
    assert stitch_identities(ev)["shared"] == "first@x.example"
