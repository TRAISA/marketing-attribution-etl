"""Data contracts: good records pass, each kind of bad record is rejected with a clear reason."""

from __future__ import annotations

from attribution_etl.validate import AdSpendRow, PaymentWebhook, WebEvent, validate

GOOD_EVENT = {
    "event_id": "evt_1",
    "anonymous_id": "anon_1",
    "event_type": "page_view",
    "ts": "2025-03-01T10:00:00Z",
    "url": "https://kolom.ai/",
    "referrer": "",
    "utm": {"source": "Google", "medium": "cpc", "campaign": "brand-search"},
}


def test_a_good_event_passes():
    valid, rejects = validate([GOOD_EVENT], WebEvent, "web_events", "event_id")
    assert len(valid) == 1 and not rejects
    assert valid[0].utm.source == "Google"  # casing is normalized later, in the transform


def test_missing_anonymous_id_is_rejected():
    _, rejects = validate(
        [{**GOOD_EVENT, "anonymous_id": None}], WebEvent, "web_events", "event_id"
    )
    assert rejects[0].reason.startswith("anonymous_id")
    assert rejects[0].record_key == "evt_1"


def test_unknown_event_type_is_rejected():
    _, rejects = validate(
        [{**GOOD_EVENT, "event_type": "pageview"}], WebEvent, "web_events", "event_id"
    )
    assert rejects[0].reason.startswith("event_type")


def test_signup_without_email_is_rejected():
    bad = {**GOOD_EVENT, "event_type": "trial_signup"}
    _, rejects = validate([bad], WebEvent, "web_events", "event_id")
    assert "no email" in rejects[0].reason


def test_utm_block_is_optional():
    valid, _ = validate([{**GOOD_EVENT, "utm": None}], WebEvent, "web_events", "event_id")
    assert valid[0].utm is None


def test_webhook_with_unknown_currency_is_rejected():
    hook = {
        "event_id": "whevt_1",
        "type": "charge.succeeded",
        "created": "2025-03-01T10:00:00Z",
        "data": {
            "charge_id": "ch_1",
            "customer_email": "a.b@x.example",
            "amount": 49.0,
            "currency": "USD",
            "plan": "starter",
        },
    }
    _, rejects = validate([hook], PaymentWebhook, "payments", "event_id")
    assert rejects[0].reason.startswith("data.currency")


def test_negative_spend_is_rejected():
    row = {
        "date": "2025-03-01",
        "channel": "Meta",
        "campaign": "x",
        "impressions": "10",
        "clicks": "1",
        "spend": "-5",
    }
    _, rejects = validate([row], AdSpendRow, "ad_spend", "campaign")
    assert rejects[0].reason.startswith("spend")
