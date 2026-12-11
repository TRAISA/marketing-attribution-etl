"""Generate synthetic marketing data for Kolom.AI's own SaaS funnel.

Four sources, shaped like the systems they imitate:

    web_events.jsonl.gz  site telemetry (loaded into MongoDB by seed_mongo.py)
    crm_contacts.csv     CRM export of leads, trials and customers
    payments.jsonl       payment-gateway webhook log (generic, no real provider)
    ad_spend.csv         daily spend per paid channel and campaign

The funnel is visit -> pricing page -> email capture -> free trial (14 days) -> paid plan.
Everything is made up. Patterns are injected on purpose (docs/data_dictionary.md lists them),
and so are data-quality problems the pipeline has to handle: UTM values in mixed case, missing
UTMs, duplicate webhook deliveries, malformed events, and visitors who use two devices.

Usage:
    python -m attribution_etl.generate --seed 42 --scale 1.0 --out data/raw
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from faker import Faker

START = pd.Timestamp("2025-01-01")
END = pd.Timestamp("2026-11-30 23:59:59")
BASE_VISITORS = 45_000  # at --scale 1.0
YEARLY_GROWTH = 0.15
TRIAL_DAYS = 14
MONTHLY_CHURN = 0.03
REFUND_RATE = 0.03
DUPLICATE_WEBHOOK_RATE = 0.02
BAD_EVENT_RATE = 0.003
SECOND_DEVICE_RATE = 0.12  # share of trial users who also browsed on another device
LOOKBACK_GAP_DAYS = 9.0  # average gap between a visitor's sessions
PLAN_PRICES = {"starter": 49.0, "pro": 149.0, "business": 399.0}  # CAD per month

# Signups peak in January and September (new budgets, back to work) and dip in December.
MONTH_FACTOR = {
    1: 1.25,
    2: 1.05,
    3: 1.0,
    4: 0.95,
    5: 0.95,
    6: 0.9,
    7: 0.85,
    8: 0.9,
    9: 1.25,
    10: 1.1,
    11: 1.0,
    12: 0.7,
}


@dataclass(frozen=True)
class Channel:
    share: float  # share of first visits
    lead_rate: float  # chance a session leaves an email
    trial_rate: float  # chance a session starts a trial
    paid_rate: float  # chance a trial becomes a paying customer
    plan_mix: tuple[float, float, float]  # starter, pro, business
    cpc: float | None  # cost per click in CAD; None if the channel is not paid
    ctr: float | None  # click-through rate, used to back out impressions
    campaigns: tuple[str, ...]
    utm_source: str | None
    utm_medium: str | None


CHANNELS: dict[str, Channel] = {
    "Google Ads": Channel(
        0.18,
        0.035,
        0.022,
        0.22,
        (0.45, 0.40, 0.15),
        3.50,
        0.04,
        ("brand-search", "ai-analytics-generic", "competitor-terms"),
        "google",
        "cpc",
    ),
    # Cheap clicks that rarely convert.
    "Meta": Channel(
        0.17,
        0.020,
        0.006,
        0.15,
        (0.70, 0.25, 0.05),
        0.90,
        0.010,
        ("prospecting-lookalike", "retargeting-visitors"),
        "facebook",
        "paid_social",
    ),
    # The most expensive clicks, but buyers choose bigger plans.
    "LinkedIn": Channel(
        0.06,
        0.050,
        0.028,
        0.30,
        (0.15, 0.40, 0.45),
        12.00,
        0.006,
        ("decision-makers", "lead-gen-form"),
        "linkedin",
        "paid_social",
    ),
    # Sponsored placements in data newsletters: cheap per visit and high intent.
    "Newsletter": Channel(
        0.06,
        0.070,
        0.042,
        0.32,
        (0.40, 0.45, 0.15),
        None,
        None,
        ("data-weekly-sponsor", "saas-growth-digest"),
        "newsletter",
        "sponsorship",
    ),
    "Organic": Channel(0.30, 0.030, 0.020, 0.25, (0.45, 0.40, 0.15), None, None, (), None, None),
    "Direct": Channel(0.15, 0.030, 0.025, 0.28, (0.45, 0.40, 0.15), None, None, (), None, None),
    "Referral": Channel(0.09, 0.040, 0.030, 0.30, (0.40, 0.40, 0.20), None, None, (), None, None),
}
PAID_CHANNELS = ("Google Ads", "Meta", "LinkedIn")
# How likely a visitor is to convert in any later visit, by the channel that first brought them.
# Meta audiences are broad and low intent; newsletter readers and LinkedIn buyers are focused.
VISITOR_INTENT = {"Meta": 0.4, "LinkedIn": 1.1, "Newsletter": 1.2}
# How often visitors come back, relative to the average, by acquisition channel.
VISITOR_RETURN = {"Meta": 0.5}
# Newsletter sponsorship fees (CAD per issue at --scale 1.0, scaled with the audience) and the
# weekday each newsletter goes out.
NEWSLETTER_ISSUES = {"data-weekly-sponsor": (180.0, 1, 7), "saas-growth-digest": (120.0, 3, 14)}
# Click IDs that ad platforms append to landing URLs; they identify the channel when UTMs are lost.
CLICK_IDS = {"Google Ads": "gclid", "Meta": "fbclid", "LinkedIn": "li_fat_id"}
SEARCH_REFERRERS = ("https://www.google.com/", "https://www.bing.com/", "https://duckduckgo.com/")
PARTNER_REFERRERS = (
    "https://saasreviews.example/kolom-ai",
    "https://bi-community.example/tools",
    "https://analytics-weekly.example/blog",
)
CONTENT_PAGES = (
    "/features",
    "/blog/cohort-analysis",
    "/blog/attribution-101",
    "/customers",
    "/integrations",
    "/docs/getting-started",
)
COMPANY_SIZES = ("1-10", "11-50", "51-200", "201-1000")
CRM_SOURCE_LABELS = {
    "Google Ads": "Paid Search",
    "Meta": "Paid Social",
    "LinkedIn": "Paid Social",
    "Newsletter": "Sponsorship",
    "Organic": "Organic Search",
    "Direct": "Direct",
    "Referral": "Referral",
}


def _iso(ts: pd.Timestamp) -> str:
    return ts.strftime("%Y-%m-%dT%H:%M:%SZ")


def _daily_weights(days: pd.DatetimeIndex) -> np.ndarray:
    years = (days - days[0]).days.to_numpy() / 365.0
    w = (1 + YEARLY_GROWTH * years) * days.month.map(MONTH_FACTOR).to_numpy()
    w *= np.where(days.day_of_week >= 5, 0.6, 1.0)  # B2B: quieter weekends
    return w / w.sum()


def _newsletter_issue_dates(campaign: str) -> pd.DatetimeIndex:
    _, weekday, every = NEWSLETTER_ISSUES[campaign]
    first = START + pd.Timedelta(days=(weekday - START.day_of_week) % 7)
    return pd.date_range(first, END.normalize(), freq=f"{every}D")


class _Builder:
    """Holds the random state and the rows being built for each source."""

    def __init__(self, seed: int, scale: float) -> None:
        self.rng = np.random.default_rng(seed)
        self.fake = Faker("en_CA")
        self.fake.seed_instance(seed)
        self.scale = scale
        self.n_visitors = max(200, round(BASE_VISITORS * scale))
        self.events: list[dict] = []
        self.sessions: list[dict] = []  # ground truth, used only for ad spend and tests
        self.people: dict[str, dict] = {}  # email -> person record
        self._event_no = 0
        self._webhook_no = 0
        self.channel_names = list(CHANNELS)
        self.channel_shares = np.array([c.share for c in CHANNELS.values()])
        self.channel_shares /= self.channel_shares.sum()
        self.newsletter_days = {c: _newsletter_issue_dates(c) for c in NEWSLETTER_ISSUES}

    # --- helpers ----------------------------------------------------------------------------

    def _event_id(self) -> str:
        self._event_no += 1
        return f"evt_{self._event_no:08d}"

    def _anon_id(self) -> str:
        return f"anon_{int(self.rng.integers(0, 16**12)):012x}"

    def _pick_channel(self, returning: bool) -> str:
        if returning:
            roll = self.rng.random()
            if roll < 0.45:
                return "Direct"
            if roll < 0.60:
                return "Organic"
        return str(self.rng.choice(self.channel_names, p=self.channel_shares))

    def _landing(self, channel: str, campaign: str | None) -> tuple[str, str, dict | None]:
        """Landing URL, referrer and UTM block for a session from `channel`."""
        c = CHANNELS[channel]
        utm = None
        url, referrer = "https://kolom.ai/", ""
        if channel in PAID_CHANNELS or channel == "Newsletter":
            campaign = campaign or str(self.rng.choice(c.campaigns))
            source = c.utm_source
            # Data-quality issue: hand-typed UTM tags in mixed case.
            if self.rng.random() < 0.20:
                source = str(self.rng.choice([source.upper(), source.capitalize()]))
            utm = {"source": source, "medium": c.utm_medium, "campaign": campaign}
            if channel in CLICK_IDS:
                url += f"?{CLICK_IDS[channel]}={int(self.rng.integers(10**9, 10**10))}"
            # Data-quality issue: some links lose their UTM tags; the click ID often survives.
            if self.rng.random() < 0.04:
                utm = None
        elif channel == "Organic":
            referrer = str(self.rng.choice(SEARCH_REFERRERS))
            url = "https://kolom.ai" + str(
                self.rng.choice(
                    ("/", "/features", "/blog/cohort-analysis", "/blog/attribution-101")
                )
            )
        elif channel == "Referral":
            referrer = str(self.rng.choice(PARTNER_REFERRERS))
        return url, referrer, utm

    def _add_event(
        self,
        anon: str,
        event_type: str,
        ts: pd.Timestamp,
        url: str,
        referrer: str = "",
        utm: dict | None = None,
        email: str | None = None,
    ) -> None:
        doc = {
            "event_id": self._event_id(),
            "anonymous_id": anon,
            "event_type": event_type,
            "ts": _iso(ts),
            "url": url,
            "referrer": referrer,
            "utm": utm,
        }
        if email:
            doc["email"] = email
        # Data-quality issue: a few events arrive malformed and must be rejected.
        if self.rng.random() < BAD_EVENT_RATE:
            if self.rng.random() < 0.5:
                doc["anonymous_id"] = None
            else:
                doc["event_type"] = "pageview"  # not a known event type
        self.events.append(doc)

    def _new_person(self, channel_first: str, created: pd.Timestamp) -> dict:
        first, last = self.fake.first_name(), self.fake.last_name()
        n = len(self.people) + 1
        email = (
            re.sub(r"[^a-z.]", "", f"{first}.{last}".lower())
            + f"{n}@"
            + str(self.rng.choice(("gmail.com", "outlook.com", "company.example", "work.example")))
        )
        person = {
            "email": email,
            "first_name": first,
            "last_name": last,
            "company": self.fake.company(),
            "company_size": str(self.rng.choice(COMPANY_SIZES, p=[0.35, 0.35, 0.2, 0.1])),
            "created_at": created,
            "first_channel": channel_first,
            "trial_at": None,
            "trial_channel": None,
            "plan": None,
            "customer_since": None,
            "churned_at": None,
        }
        self.people[email] = person
        return person

    # --- simulation -------------------------------------------------------------------------

    def _session(
        self,
        anon: str,
        channel: str,
        start: pd.Timestamp,
        number: int,
        person: dict | None,
        can_convert: bool,
        campaign: str | None = None,
        first_channel: str | None = None,
    ) -> dict | None:
        """Simulate one session. Returns the person, if the visitor is (or becomes) identified."""
        c = CHANNELS[channel]
        url, referrer, utm = self._landing(channel, campaign)
        ts = start
        self._add_event(anon, "page_view", ts, url, referrer, utm)
        self.sessions.append(
            {
                "anonymous_id": anon,
                "start": start,
                "channel": channel,
                "campaign": utm["campaign"] if utm else None,
            }
        )
        for _ in range(self.rng.poisson(1.5)):
            ts += pd.Timedelta(seconds=int(self.rng.integers(20, 300)))
            self._add_event(
                anon, "page_view", ts, "https://kolom.ai" + str(self.rng.choice(CONTENT_PAGES))
            )
        if self.rng.random() < (0.25 if number == 1 else 0.38):
            ts += pd.Timedelta(seconds=int(self.rng.integers(20, 240)))
            self._add_event(anon, "pricing_view", ts, "https://kolom.ai/pricing")
        if not can_convert:
            return person
        # Returning visitors convert more often; low-intent audiences convert less in every visit.
        boost = (1.8 if number > 1 else 1.0) * VISITOR_INTENT.get(first_channel or channel, 1.0)
        if person is None and self.rng.random() < c.lead_rate * boost:
            ts += pd.Timedelta(seconds=int(self.rng.integers(30, 300)))
            person = self._new_person(first_channel or channel, ts)
            self._add_event(
                anon,
                "lead_capture",
                ts,
                "https://kolom.ai/guides/bi-playbook",
                email=person["email"],
            )
        trial_open = person is None or person["trial_at"] is None
        if trial_open and self.rng.random() < c.trial_rate * boost:
            ts += pd.Timedelta(seconds=int(self.rng.integers(30, 600)))
            if person is None:
                person = self._new_person(first_channel or channel, ts)
            person["trial_at"], person["trial_channel"] = ts, channel
            self._add_event(
                anon, "trial_signup", ts, "https://kolom.ai/signup", email=person["email"]
            )
        return person

    def _session_start(
        self, day: pd.Timestamp, channel: str, campaign_hint: str | None
    ) -> pd.Timestamp:
        if channel == "Newsletter" and campaign_hint:
            # Newsletter visits cluster on the issue day and the two days after it.
            issues = self.newsletter_days[campaign_hint]
            nearest = issues[issues <= day]
            if len(nearest):
                day = nearest[-1] + pd.Timedelta(days=int(self.rng.choice([0, 0, 0, 1, 2])))
        hour = int(self.rng.choice(24, p=_HOURS))
        return day + pd.Timedelta(hours=hour, minutes=int(self.rng.integers(0, 60)))

    def simulate_visitors(self) -> None:
        days = pd.date_range(START, END.normalize(), freq="D")
        first_days = days[self.rng.choice(len(days), size=self.n_visitors, p=_daily_weights(days))]
        for first_day in sorted(first_days):
            anon = self._anon_id()
            person: dict | None = None
            first_channel = self._pick_channel(returning=False)  # the acquisition channel
            n_sessions = 1 + self.rng.poisson(0.9 * VISITOR_RETURN.get(first_channel, 1.0))
            day = first_day
            for number in range(1, n_sessions + 1):
                if number > 1:
                    day = day + pd.Timedelta(days=float(self.rng.exponential(LOOKBACK_GAP_DAYS)))
                    if day > END:
                        break
                channel = first_channel if number == 1 else self._pick_channel(returning=True)
                hint = (
                    str(self.rng.choice(CHANNELS["Newsletter"].campaigns))
                    if channel == "Newsletter"
                    else None
                )
                start = self._session_start(day.normalize(), channel, hint)
                if start > END:
                    break
                person = self._session(
                    anon,
                    channel,
                    start,
                    number,
                    person,
                    can_convert=True,
                    campaign=hint,
                    first_channel=first_channel,
                )

    def simulate_second_devices(self) -> None:
        """Some trial users also browsed on a phone, usually after a social ad, then logged in."""
        trial_people = [p for p in self.people.values() if p["trial_at"] is not None]
        for person in trial_people:
            if self.rng.random() >= SECOND_DEVICE_RATE:
                continue
            anon = self._anon_id()
            before = person["trial_at"] - pd.Timedelta(days=float(self.rng.uniform(2, 25)))
            if before < START:
                continue
            channel = "Meta" if self.rng.random() < 0.6 else "LinkedIn"
            self._session(anon, channel, before, 1, None, can_convert=False)
            # Later the person logs in on the same device, which links it to their email.
            login_at = person["trial_at"] + pd.Timedelta(days=float(self.rng.uniform(1, 10)))
            if login_at <= END:
                self._add_event(
                    anon, "login", login_at, "https://kolom.ai/app/login", email=person["email"]
                )

    def simulate_subscriptions(self) -> list[dict]:
        """Turn trials into paying customers and emit monthly charges and refunds."""
        webhooks: list[dict] = []
        charge_no = 0
        for person in self.people.values():
            if person["trial_at"] is None:
                continue
            first, last_touch = CHANNELS[person["first_channel"]], CHANNELS[person["trial_channel"]]
            if self.rng.random() >= (first.paid_rate + last_touch.paid_rate) / 2:
                continue
            plan = str(self.rng.choice(list(PLAN_PRICES), p=first.plan_mix))
            charge_at = person["trial_at"] + pd.Timedelta(days=TRIAL_DAYS)
            if charge_at > END:
                continue
            person["plan"], person["customer_since"] = plan, charge_at
            while charge_at <= END:
                charge_no += 1
                charge_id = f"ch_{charge_no:07d}"
                webhooks.append(
                    self._webhook(
                        "charge.succeeded", charge_at, charge_id, person, PLAN_PRICES[plan]
                    )
                )
                if self.rng.random() < REFUND_RATE:
                    refund_at = charge_at + pd.Timedelta(days=int(self.rng.integers(1, 8)))
                    if refund_at <= END:
                        webhooks.append(
                            self._webhook(
                                "charge.refunded", refund_at, charge_id, person, PLAN_PRICES[plan]
                            )
                        )
                if self.rng.random() < MONTHLY_CHURN:
                    person["churned_at"] = charge_at + pd.Timedelta(days=30)
                    break
                charge_at = charge_at + pd.DateOffset(months=1)
        webhooks.sort(key=lambda w: (w["created"], w["event_id"]))
        # Data-quality issue: the gateway sometimes delivers the same webhook twice.
        dupes = [dict(w) for w in webhooks if self.rng.random() < DUPLICATE_WEBHOOK_RATE]
        return sorted(webhooks + dupes, key=lambda w: (w["created"], w["event_id"]))

    def _webhook(
        self, kind: str, ts: pd.Timestamp, charge_id: str, person: dict, amount: float
    ) -> dict:
        self._webhook_no += 1
        return {
            "event_id": f"whevt_{self._webhook_no:07d}",
            "type": kind,
            "created": _iso(ts),
            "data": {
                "charge_id": charge_id,
                "customer_email": person["email"],
                "amount": amount,
                "currency": "CAD",
                "plan": person["plan"],
            },
        }

    def crm_contacts(self) -> pd.DataFrame:
        rows = []
        for i, p in enumerate(self.people.values(), start=1):
            stage = (
                "churned"
                if p["churned_at"] is not None and p["churned_at"] <= END
                else "customer"
                if p["customer_since"] is not None
                else "trial"
                if p["trial_at"] is not None
                else "lead"
            )
            # The CRM's own "source" field is filled in by hand and often missing.
            source = CRM_SOURCE_LABELS[p["first_channel"]] if self.rng.random() < 0.6 else "Unknown"
            rows.append(
                {
                    "contact_id": f"CRM-{i:06d}",
                    "email": p["email"],
                    "first_name": p["first_name"],
                    "last_name": p["last_name"],
                    "company": p["company"],
                    "company_size": p["company_size"],
                    "lifecycle_stage": stage,
                    "created_at": p["created_at"],
                    "trial_started_at": p["trial_at"],
                    "customer_since": p["customer_since"],
                    "churned_at": p["churned_at"]
                    if p["churned_at"] is not None and p["churned_at"] <= END
                    else None,
                    "crm_source": source,
                    "plan": p["plan"],
                }
            )
        df = pd.DataFrame(rows)
        for col in ("created_at", "trial_started_at", "customer_since", "churned_at"):
            df[col] = pd.to_datetime(df[col]).dt.strftime("%Y-%m-%d %H:%M:%S")
        return df

    def ad_spend(self) -> pd.DataFrame:
        sessions = pd.DataFrame(self.sessions)
        sessions["date"] = sessions["start"].dt.normalize()
        rows = []
        for channel in PAID_CHANNELS:
            c = CHANNELS[channel]
            daily = sessions[sessions["channel"] == channel].groupby(["date", "campaign"]).size()
            for (date, campaign), visits in daily.items():
                # Ad blockers and closed tabs: about 12% of paid clicks never show up as visits.
                clicks = int(round(visits / 0.88))
                spend = round(clicks * c.cpc * float(self.rng.lognormal(0, 0.15)), 2)
                impressions = int(round(clicks / c.ctr * float(self.rng.uniform(0.8, 1.2))))
                rows.append(
                    {
                        "date": date,
                        "channel": channel,
                        "campaign": campaign,
                        "impressions": impressions,
                        "clicks": clicks,
                        "spend": spend,
                    }
                )
        for campaign, (fee, _, _) in NEWSLETTER_ISSUES.items():
            for date in self.newsletter_days[campaign]:
                visits = int(
                    (
                        (sessions["channel"] == "Newsletter")
                        & (sessions["campaign"] == campaign)
                        & (sessions["date"] >= date)
                        & (sessions["date"] <= date + pd.Timedelta(days=2))
                    ).sum()
                )
                rows.append(
                    {
                        "date": date,
                        "channel": "Newsletter",
                        "campaign": campaign,
                        "impressions": 0,
                        "clicks": visits,
                        "spend": round(fee * self.scale, 2),
                    }
                )
        df = pd.DataFrame(rows).sort_values(["date", "channel", "campaign"], ignore_index=True)
        df["date"] = df["date"].dt.strftime("%Y-%m-%d")
        return df


# Share of sessions starting in each hour (business hours, Eastern time stored as UTC-ish).
_HOURS = np.array(
    [
        0.3,
        0.2,
        0.2,
        0.2,
        0.3,
        0.6,
        1.2,
        2.5,
        4,
        5.5,
        6,
        6,
        5.5,
        6,
        6,
        5.5,
        5,
        4,
        3,
        3,
        2.5,
        2,
        1.2,
        0.6,
    ]
)
_HOURS = _HOURS / _HOURS.sum()


def generate(seed: int = 42, scale: float = 1.0) -> dict[str, object]:
    """Build all four sources. The same seed and scale always give the same data."""
    b = _Builder(seed, scale)
    b.simulate_visitors()
    b.simulate_second_devices()
    webhooks = b.simulate_subscriptions()
    events = sorted(b.events, key=lambda e: (e["ts"], e["event_id"]))
    return {
        "web_events": events,
        "crm_contacts": b.crm_contacts(),
        "payments": webhooks,
        "ad_spend": b.ad_spend(),
        "_sessions": pd.DataFrame(b.sessions),  # ground truth for tests; not written out
        "_people": pd.DataFrame(list(b.people.values())),  # ground truth; not written out
    }


def write_outputs(data: dict[str, object], out_dir: Path) -> None:
    """Write the four sources the way each system would deliver them."""
    out_dir.mkdir(parents=True, exist_ok=True)
    # mtime=0 keeps the gzip file byte-identical between runs.
    with (
        open(out_dir / "web_events.jsonl.gz", "wb") as raw,
        gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as gz,
    ):
        for doc in data["web_events"]:
            gz.write((json.dumps(doc, separators=(",", ":")) + "\n").encode("utf-8"))
    with open(out_dir / "payments.jsonl", "w", encoding="utf-8", newline="\n") as f:
        for doc in data["payments"]:
            f.write(json.dumps(doc, separators=(",", ":")) + "\n")
    for name in ("crm_contacts", "ad_spend"):
        data[name].to_csv(
            out_dir / f"{name}.csv", index=False, lineterminator="\n", float_format="%.2f"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--scale",
        type=float,
        default=1.0,
        help="1.0 gives about 45,000 visitors and 240,000 web events",
    )
    parser.add_argument("--out", type=Path, default=Path("data/raw"))
    args = parser.parse_args()
    data = generate(seed=args.seed, scale=args.scale)
    write_outputs(data, args.out)
    for name in ("web_events", "crm_contacts", "payments", "ad_spend"):
        print(f"{name:<13} {len(data[name]):>8,} records")
    print(f"written to {args.out}")


if __name__ == "__main__":
    main()
