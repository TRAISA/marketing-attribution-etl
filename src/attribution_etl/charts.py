"""Headline numbers and charts shared by the Streamlit dashboard and the static case study.

Both read the KPI CSVs written by `make export`, so the dashboard, the case-study page and the PDF
always show the same figures. Chart titles are computed from the data. Only pandas and plotly
are imported here, so the dashboard runs without the database stack.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

NAVY, TEAL, GOLD, CORAL, SLATE = "#1B3A57", "#2A9D8F", "#E9C46A", "#E76F51", "#8D99AE"
MODELS = ["First touch", "Linear", "Last touch"]
MODEL_COLORS = {"First touch": GOLD, "Linear": TEAL, "Last touch": NAVY}
PAID = ["Google Ads", "Meta", "LinkedIn", "Newsletter"]
CHANNEL_ORDER = ["Google Ads", "Meta", "LinkedIn", "Newsletter", "Organic", "Direct", "Referral"]
CHANNEL_COLORS = {
    "Google Ads": NAVY,
    "Meta": CORAL,
    "LinkedIn": "#264653",
    "Newsletter": TEAL,
    "Organic": GOLD,
    "Direct": SLATE,
    "Referral": "#F4A261",
}


@dataclass(frozen=True)
class Kpis:
    channels: pd.DataFrame  # one row per model and channel
    funnel: pd.DataFrame
    campaigns: pd.DataFrame
    monthly: pd.DataFrame
    journey: pd.Series
    runs: pd.DataFrame


def load_kpis(kpi_dir: Path) -> Kpis:
    """Read every KPI CSV from dashboards/powerbi/data/kpi."""

    def read(name: str, dates: tuple[str, ...] = ()) -> pd.DataFrame:
        return pd.read_csv(kpi_dir / f"{name}.csv", parse_dates=list(dates))

    return Kpis(
        channels=read("channel_kpis"),
        funnel=read("funnel_by_channel"),
        campaigns=read("campaign_performance"),
        monthly=read("monthly_marketing", ("month_start",)),
        journey=read("journey_summary").iloc[0],
        runs=read("etl_runs"),
    )


@dataclass(frozen=True)
class Headline:
    """Every number quoted in titles, cards and the case study."""

    spend: float
    customers: float
    trials: float
    revenue: float
    blended_cac: float
    newsletter_roas_min: float
    newsletter_roas_max: float
    newsletter_cac: float
    meta_roas_last: float
    meta_roas_linear: float
    meta_visit_to_paid: float
    avg_visit_to_paid: float
    linkedin_cac: float
    linkedin_avg_mrr: float
    other_paid_avg_mrr: float
    direct_first: float
    direct_last: float
    multi_session_pct: float
    multi_channel_pct: float
    multi_device_pct: float
    best_campaign: str
    best_campaign_roas: float
    worst_campaign: str
    worst_campaign_roas: float
    peak_months: str
    low_month: str
    full_run_seconds: float
    full_run_events: int
    full_run_rejected: int


def _kpi(k: Kpis, model: str, channel: str, col: str) -> float:
    row = k.channels[(k.channels["model"] == model) & (k.channels["channel"] == channel)]
    return float(row[col].iloc[0])


def headline(k: Kpis) -> Headline:
    """Compute every headline figure from the KPI tables."""
    last = k.channels[k.channels["model"] == "Last touch"]
    news = k.channels[k.channels["channel"] == "Newsletter"]
    others = last[last["channel"].isin(["Google Ads", "Meta", "Newsletter"])]
    spent = k.campaigns[k.campaigns["spend"] > 0].sort_values(["roas", "campaign"])
    by_month = (
        k.monthly.assign(m=k.monthly["month_start"].dt.month)
        .groupby(["m", "month_start"])["sessions"]
        .sum()
        .groupby("m")
        .mean()
    )
    month_names = {i: pd.Timestamp(2025, i, 1).strftime("%B") for i in range(1, 13)}
    full = k.runs[k.runs["mode"] == "full"].iloc[-1]
    return Headline(
        spend=float(last["spend"].sum()),
        customers=float(last["customers"].sum()),
        trials=float(last["trials"].sum()),
        revenue=float(last["revenue"].sum()),
        blended_cac=float(last["spend"].sum() / last["customers"].sum()),
        newsletter_roas_min=float(news["roas"].min()),
        newsletter_roas_max=float(news["roas"].max()),
        newsletter_cac=_kpi(k, "Last touch", "Newsletter", "cac"),
        meta_roas_last=_kpi(k, "Last touch", "Meta", "roas"),
        meta_roas_linear=_kpi(k, "Linear", "Meta", "roas"),
        meta_visit_to_paid=float(k.funnel.set_index("channel").loc["Meta", "visit_to_paid_pct"]),
        avg_visit_to_paid=float(100 * k.funnel["customers"].sum() / k.funnel["sessions"].sum()),
        linkedin_cac=_kpi(k, "Last touch", "LinkedIn", "cac"),
        linkedin_avg_mrr=_kpi(k, "Last touch", "LinkedIn", "avg_mrr"),
        other_paid_avg_mrr=float(
            (others["avg_mrr"] * others["customers"]).sum() / others["customers"].sum()
        ),
        direct_first=_kpi(k, "First touch", "Direct", "customers"),
        direct_last=_kpi(k, "Last touch", "Direct", "customers"),
        multi_session_pct=float(k.journey["multi_session_pct"]),
        multi_channel_pct=float(k.journey["multi_channel_pct"]),
        multi_device_pct=float(k.journey["multi_device_pct"]),
        best_campaign=str(spent.iloc[-1]["campaign"]),
        best_campaign_roas=float(spent.iloc[-1]["roas"]),
        worst_campaign=str(spent.iloc[0]["campaign"]),
        worst_campaign_roas=float(spent.iloc[0]["roas"]),
        peak_months=" and ".join(month_names[i] for i in sorted(by_month.nlargest(2).index)),
        low_month=month_names[int(by_month.idxmin())],
        full_run_seconds=float(full["seconds"]),
        full_run_events=int(full["events_extracted"]),
        full_run_rejected=int(full["rows_rejected"]),
    )


def money(x: float) -> str:
    return f"${x / 1e6:.2f}M" if x >= 1e6 else f"${x:,.0f}"


def style(fig: go.Figure, height: int = 380) -> go.Figure:
    """Apply the portfolio look to a chart."""
    fig.update_layout(
        template="simple_white",
        height=height,
        margin=dict(l=10, r=10, t=60, b=10),
        title_font=dict(size=17, color=NAVY),
        font=dict(color="#333333"),
        legend_title_text="",
    )
    return fig


# --- Attribution models ---------------------------------------------------------------------


def credit_by_model(k: Kpis, h: Headline) -> go.Figure:
    """Customers credited to every channel, side by side for the three models."""
    fig = px.bar(
        k.channels,
        x="channel",
        y="customers",
        color="model",
        barmode="group",
        category_orders={"channel": CHANNEL_ORDER, "model": MODELS},
        color_discrete_map=MODEL_COLORS,
    )
    fig.update_layout(
        title=f"The model decides the winner: last touch gives Direct {h.direct_last:.0f} "
        f"customers, first touch only {h.direct_first:.0f}",
        xaxis_title="",
        yaxis_title="Customers credited",
    )
    return style(fig)


def roas_by_model(k: Kpis, h: Headline) -> go.Figure:
    paid = k.channels[k.channels["channel"].isin(PAID)]
    fig = px.bar(
        paid,
        x="channel",
        y="roas",
        color="model",
        barmode="group",
        text_auto=".1f",
        category_orders={"channel": PAID, "model": MODELS},
        color_discrete_map=MODEL_COLORS,
    )
    fig.update_layout(
        title=f"Newsletter returns {h.newsletter_roas_min:.1f}x to {h.newsletter_roas_max:.1f}x "
        f"under every model; Meta swings from {h.meta_roas_last:.1f}x to {h.meta_roas_linear:.1f}x",
        xaxis_title="",
        yaxis_title="ROAS (revenue / spend)",
    )
    fig.update_traces(textposition="outside", cliponaxis=False)
    return style(fig)


# --- Channel efficiency ---------------------------------------------------------------------


def cac_vs_roas(k: Kpis, h: Headline, model: str = "Last touch") -> go.Figure:
    paid = k.channels[(k.channels["model"] == model) & k.channels["channel"].isin(PAID)]
    fig = px.scatter(
        paid,
        x="cac",
        y="roas",
        size="spend",
        color="channel",
        text="channel",
        color_discrete_map=CHANNEL_COLORS,
        size_max=55,
    )
    fig.update_traces(textposition="top center", showlegend=False, cliponaxis=False)
    fig.update_layout(
        title=f"{model}: Newsletter has the lowest CAC (${h.newsletter_cac:,.0f}); "
        f"LinkedIn the highest (${h.linkedin_cac:,.0f})"
        if model == "Last touch"
        else f"{model}: cost to win a customer against return per dollar",
        xaxis_title="CAC (spend per paying customer, CAD)",
        yaxis_title="ROAS",
        xaxis_tickprefix="$",
    )
    fig.update_xaxes(range=[0, paid["cac"].max() * 1.2])
    fig.update_yaxes(range=[0, paid["roas"].max() * 1.4])
    return style(fig, height=420)


def plan_value(k: Kpis, h: Headline) -> go.Figure:
    last = k.channels[(k.channels["model"] == "Last touch") & k.channels["channel"].isin(PAID)]
    fig = px.bar(
        last,
        x="channel",
        y="avg_mrr",
        color="channel",
        color_discrete_map=CHANNEL_COLORS,
        text_auto="$.0f",
        category_orders={"channel": PAID},
    )
    fig.update_layout(
        title=f"LinkedIn buyers pick bigger plans: ${h.linkedin_avg_mrr:.0f}/month against "
        f"${h.other_paid_avg_mrr:.0f} from the other paid channels",
        xaxis_title="",
        yaxis_title="CAD per month",
        showlegend=False,
        yaxis_tickprefix="$",
    )
    return style(fig)


# --- Funnel and campaigns ------------------------------------------------------------------


def visit_to_paid(k: Kpis, h: Headline) -> go.Figure:
    f = k.funnel.sort_values("visit_to_paid_pct")
    fig = px.bar(
        f,
        x="visit_to_paid_pct",
        y="channel",
        orientation="h",
        color="channel",
        color_discrete_map=CHANNEL_COLORS,
        text_auto=".2f",
    )
    fig.update_layout(
        title=f"Meta visits rarely pay: {h.meta_visit_to_paid:.2f}% become customers, against "
        f"{h.avg_visit_to_paid:.2f}% on average",
        xaxis_title="Visits that became paying customers (%)",
        yaxis_title="",
        showlegend=False,
        xaxis_range=[0, f["visit_to_paid_pct"].max() * 1.15],
    )
    fig.update_traces(textposition="outside", cliponaxis=False)
    return style(fig)


def campaign_roas(k: Kpis, h: Headline) -> go.Figure:
    c = k.campaigns[k.campaigns["spend"] > 0].sort_values("roas")
    fig = px.bar(
        c,
        x="roas",
        y="campaign",
        orientation="h",
        color="channel",
        color_discrete_map=CHANNEL_COLORS,
        text_auto=".1f",
    )
    fig.update_layout(
        title=f"{h.best_campaign} returns {h.best_campaign_roas:.1f}x its cost; "
        f"{h.worst_campaign} only {h.worst_campaign_roas:.1f}x (last touch)",
        xaxis_title="ROAS (revenue / spend)",
        yaxis_title="",
        xaxis_range=[0, c["roas"].max() * 1.15],
    )
    fig.update_traces(textposition="outside", cliponaxis=False)
    return style(fig, height=420)


def monthly_sessions(k: Kpis, h: Headline) -> go.Figure:
    fig = px.area(
        k.monthly,
        x="month_start",
        y="sessions",
        color="channel",
        category_orders={"channel": CHANNEL_ORDER},
        color_discrete_map=CHANNEL_COLORS,
    )
    fig.update_layout(
        title=f"Traffic peaks in {h.peak_months} and dips in {h.low_month}",
        xaxis_title="",
        yaxis_title="Sessions per month",
    )
    return style(fig)
