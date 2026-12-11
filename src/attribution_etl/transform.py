"""Turn staging data into the reporting model: channels, sessions, identities, funnel, money.

Every function here is pure pandas (DataFrames in, DataFrames out), so each rule is unit-tested
without a database. The pipeline reads staging, calls build_marts(), and loads the result.
"""

from __future__ import annotations

import hashlib
import re

import numpy as np
import pandas as pd

from attribution_etl import models as m

SESSION_GAP = pd.Timedelta(minutes=30)
IDENTIFY_EVENTS = ("lead_capture", "trial_signup", "login")
PLAN_PRICES = {"starter": 49.0, "pro": 149.0, "business": 399.0}

# Channel catalogue: name -> (group, is_paid). Keys are assigned in this order.
CHANNELS = {
    "Google Ads": ("Paid", True),
    "Meta": ("Paid", True),
    "LinkedIn": ("Paid", True),
    "Newsletter": ("Sponsored", True),
    "Organic": ("Unpaid", False),
    "Direct": ("Unpaid", False),
    "Referral": ("Unpaid", False),
}
# utm_source values seen in the wild, after lower-casing, mapped to a channel.
UTM_SOURCES = {
    "google": "Google Ads",
    "facebook": "Meta",
    "fb": "Meta",
    "instagram": "Meta",
    "meta": "Meta",
    "linkedin": "LinkedIn",
    "newsletter": "Newsletter",
}
# Click IDs that ad platforms append to landing URLs. They survive when UTM tags are lost.
CLICK_IDS = {"gclid": "Google Ads", "fbclid": "Meta", "li_fat_id": "LinkedIn"}
SEARCH_ENGINES = re.compile(r"//(www\.)?(google|bing|duckduckgo|yahoo)\.", re.IGNORECASE)


# --- channel classification ------------------------------------------------------------


def classify_channel(utm_source: str | None, url: str | None, referrer: str | None) -> str:
    """Decide a session's channel from its landing event.

    Order of evidence: UTM source (any letter case), then an ad click ID in the URL, then the
    referrer (search engine = Organic, any other site = Referral), otherwise Direct.
    """
    # Missing values arrive as None or NaN; anything that is not text counts as missing.
    utm_source, url, referrer = (
        v if isinstance(v, str) else "" for v in (utm_source, url, referrer)
    )
    if utm_source.strip():
        return UTM_SOURCES.get(utm_source.strip().lower(), "Referral")
    for param, channel in CLICK_IDS.items():
        if re.search(rf"[?&]{param}=", url):
            return channel
    if referrer.strip():
        return "Organic" if SEARCH_ENGINES.search(referrer) else "Referral"
    return "Direct"


# --- sessionization ------------------------------------------------------------------------


def sessionize(events: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Group each visitor's events into sessions (a new one after 30 minutes of inactivity).

    Returns the events with a session_id column, and one row per session.
    """
    ev = events.sort_values(["anonymous_id", "ts", "event_id"], ignore_index=True)
    new_visitor = ev["anonymous_id"] != ev["anonymous_id"].shift()
    long_gap = (ev["ts"] - ev["ts"].shift()) > SESSION_GAP
    ev["session_no"] = (new_visitor | long_gap).astype(int).groupby(ev["anonymous_id"]).cumsum()
    ev["session_id"] = ev["anonymous_id"] + "-" + ev["session_no"].astype(str).str.zfill(3)

    # The landing event is the session's first row (groupby().first() would skip empty values
    # and could borrow a UTM tag from a later page).
    landing = ev.drop_duplicates("session_id").set_index("session_id")
    grouped = ev.groupby("session_id", sort=False)
    sessions = pd.DataFrame(
        {
            "session_id": landing.index,
            "anonymous_id": landing["anonymous_id"].to_numpy(),
            "session_start": grouped["ts"].min().to_numpy(),
            "session_end": grouped["ts"].max().to_numpy(),
            "landing_url": landing["url"].to_numpy(),
            "channel": [
                classify_channel(s, u, r)
                for s, u, r in zip(
                    landing["utm_source"], landing["url"], landing["referrer"], strict=True
                )
            ],
            "campaign": landing["utm_campaign"].str.strip().str.lower().to_numpy(),
        }
    )
    flags = (
        ev.assign(
            pageviews=ev["event_type"].eq("page_view"),
            viewed_pricing=ev["event_type"].eq("pricing_view"),
            lead_captured=ev["event_type"].eq("lead_capture"),
            trial_started=ev["event_type"].eq("trial_signup"),
        )
        .groupby("session_id", sort=False)[
            ["pageviews", "viewed_pricing", "lead_captured", "trial_started"]
        ]
        .agg(
            {
                "pageviews": "sum",
                "viewed_pricing": "any",
                "lead_captured": "any",
                "trial_started": "any",
            }
        )
    )
    sessions = sessions.join(flags, on="session_id")
    return ev.drop(columns="session_no"), sessions


# --- identity stitching ------------------------------------------------------------------


def stitch_identities(events: pd.DataFrame) -> pd.Series:
    """Map each anonymous_id to the email it first identified with (lead form, signup, login).

    Visits before the identifying event, and other devices that later log in with the same
    email, all end up attached to one person.
    """
    ident = events[events["event_type"].isin(IDENTIFY_EVENTS) & events["email"].notna()]
    first = ident.sort_values(["ts", "event_id"]).drop_duplicates("anonymous_id")
    return first.set_index("anonymous_id")["email"].str.lower()


def email_hash(email: str) -> str:
    return hashlib.md5(email.strip().lower().encode()).hexdigest()


# --- marts ---------------------------------------------------------------------------------


def _date_key(ts: pd.Series) -> pd.Series:
    return ts.dt.strftime("%Y%m%d").astype(int)


def dim_date(start: str = "2025-01-01", end: str = "2026-12-31") -> pd.DataFrame:
    d = pd.date_range(start, end, freq="D")
    return pd.DataFrame(
        {
            "date_key": d.strftime("%Y%m%d").astype(int),
            "full_date": d.date,
            "year": d.year,
            "quarter": d.quarter,
            "month": d.month,
            "month_name": d.strftime("%b"),
            "month_start": d.to_period("M").start_time.date,
            "week_start": (d - pd.to_timedelta(d.day_of_week, unit="D")).date,
            "day_of_week": d.day_of_week + 1,
            "is_weekend": d.day_of_week >= 5,
        }
    )


def dim_channel() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"channel_key": i, "channel_name": name, "channel_group": group, "is_paid": paid}
            for i, (name, (group, paid)) in enumerate(CHANNELS.items(), start=1)
        ]
    )


def build_marts(
    web_events: pd.DataFrame,
    crm: pd.DataFrame,
    payments: pd.DataFrame,
    ad_spend: pd.DataFrame,
) -> dict[type[m.Base], pd.DataFrame]:
    """Build every mart table from the four staging tables."""
    events, sessions = sessionize(web_events)
    identity = stitch_identities(events)
    sessions["email"] = sessions["anonymous_id"].map(identity)

    channels = dim_channel()
    channel_key = channels.set_index("channel_name")["channel_key"]

    # Campaigns: every (channel, campaign) seen in sessions or in the ad-spend file.
    spend = ad_spend.assign(campaign=ad_spend["campaign"].str.strip().str.lower())
    pairs = (
        pd.concat(
            [
                sessions.loc[sessions["campaign"].notna(), ["channel", "campaign"]],
                spend[["channel", "campaign"]],
            ]
        )
        .drop_duplicates()
        .sort_values(["channel", "campaign"], ignore_index=True)
    )
    campaigns = pd.DataFrame(
        {
            "campaign_key": np.arange(1, len(pairs) + 1),
            "channel_key": pairs["channel"].map(channel_key).to_numpy(),
            "campaign_name": pairs["campaign"].to_numpy(),
        }
    )
    campaign_key = {
        (ch, c): k
        for ch, c, k in zip(
            pairs["channel"], pairs["campaign"], campaigns["campaign_key"], strict=True
        )
    }

    # People: everyone who left an email on the site or exists in the CRM.
    crm = crm.assign(email=crm["email"].str.lower())
    emails = sorted(set(identity) | set(crm["email"]), key=email_hash)
    people = pd.DataFrame({"email": emails, "person_key": np.arange(1, len(emails) + 1)})
    person_key = people.set_index("email")["person_key"]
    sessions["person_key"] = sessions["email"].map(person_key)

    ev = events.assign(email=events["anonymous_id"].map(identity))
    first_seen = sessions.groupby("email")["session_start"].min()
    lead_at = ev[ev["event_type"].isin(IDENTIFY_EVENTS)].groupby("email")["ts"].min()
    trials = (
        ev[ev["event_type"].eq("trial_signup")]
        .sort_values("ts")
        .drop_duplicates("email")
        .set_index("email")
    )
    devices = identity.reset_index().groupby("email")["anonymous_id"].nunique()

    pay = payments.assign(email=payments["customer_email"].str.lower())
    pay["amount_signed"] = (
        pay["amount"]
        .astype(float)
        .where(pay["type"].eq("charge.succeeded"), -pay["amount"].astype(float))
    )
    charges = pay[pay["type"].eq("charge.succeeded")].sort_values("created")
    customer_since = charges.groupby("email")["created"].min()
    latest_plan = charges.groupby("email")["plan"].last()

    crm_by_email = crm.set_index("email")
    people["email_hash"] = people["email"].map(email_hash)
    people["company_size"] = people["email"].map(crm_by_email["company_size"])
    people["crm_source"] = people["email"].map(crm_by_email["crm_source"])
    people["first_seen_at"] = people["email"].map(first_seen)
    people["lead_at"] = people["email"].map(lead_at)
    people["trial_at"] = people["email"].map(trials["ts"])
    people["trial_session_id"] = people["email"].map(trials["session_id"])
    people["customer_since"] = people["email"].map(customer_since)
    people["churned_at"] = people["email"].map(crm_by_email["churned_at"])
    people["plan"] = people["email"].map(latest_plan)
    people["mrr"] = people["plan"].map(PLAN_PRICES)
    people["net_revenue"] = (
        people["email"].map(pay.groupby("email")["amount_signed"].sum()).fillna(0)
    )
    people["devices"] = people["email"].map(devices).fillna(0).astype(int)
    stage_from_data = np.select(
        [
            people["churned_at"].notna(),
            people["customer_since"].notna(),
            people["trial_at"].notna(),
        ],
        ["churned", "customer", "trial"],
        default="lead",
    )
    people["lifecycle_stage"] = (
        people["email"]
        .map(crm_by_email["lifecycle_stage"])
        .fillna(pd.Series(stage_from_data, index=people.index))
    )

    funnel = pd.concat(
        [
            people[["person_key", col]]
            .dropna()
            .rename(columns={col: "event_ts"})
            .assign(step=step, step_order=order)
            for step, order, col in (
                ("lead", 1, "lead_at"),
                ("trial", 2, "trial_at"),
                ("customer", 3, "customer_since"),
            )
        ],
        ignore_index=True,
    )
    funnel["date_key"] = _date_key(funnel["event_ts"])

    fact_sessions = sessions.assign(
        date_key=_date_key(sessions["session_start"]),
        channel_key=sessions["channel"].map(channel_key),
        campaign_key=[
            campaign_key.get((ch, c))
            for ch, c in zip(sessions["channel"], sessions["campaign"], strict=True)
        ],
        pageviews=sessions["pageviews"].astype(int),
    )
    fact_payments = pd.DataFrame(
        {
            "event_id": pay["event_id"],
            "charge_id": pay["charge_id"],
            "person_key": pay["email"].map(person_key),
            "date_key": _date_key(pay["created"]),
            "created": pay["created"],
            "payment_type": np.where(pay["type"].eq("charge.succeeded"), "charge", "refund"),
            "plan": pay["plan"],
            "amount": pay["amount_signed"].round(2),
        }
    )
    fact_ad_spend = pd.DataFrame(
        {
            "date_key": pd.to_datetime(spend["date"]).dt.strftime("%Y%m%d").astype(int),
            "campaign_key": [
                campaign_key[(ch, c)]
                for ch, c in zip(spend["channel"], spend["campaign"], strict=True)
            ],
            "channel_key": spend["channel"].map(channel_key),
            "impressions": spend["impressions"],
            "clicks": spend["clicks"],
            "spend": spend["spend"].astype(float),
        }
    )

    def cols(model: type[m.Base], df: pd.DataFrame) -> pd.DataFrame:
        return df[[c.name for c in model.__table__.columns]].reset_index(drop=True)

    return {
        m.DimDate: dim_date(),
        m.DimChannel: channels,
        m.DimCampaign: campaigns,
        m.DimCustomer: cols(m.DimCustomer, people),
        m.FactSession: cols(m.FactSession, fact_sessions),
        m.FactFunnelEvent: cols(m.FactFunnelEvent, funnel),
        m.FactPayment: cols(m.FactPayment, fact_payments),
        m.FactAdSpend: cols(m.FactAdSpend, fact_ad_spend),
    }
