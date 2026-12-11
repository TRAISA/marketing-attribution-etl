"""Kolom.AI marketing attribution dashboard (interactive fallback for the Power BI report).

Reads only the small KPI CSVs in dashboards/powerbi/data/kpi, so it runs without a database.
The charts and numbers come from attribution_etl.charts, the same module that builds the static
case study, so both always agree.

Run locally:  make dashboard   (or: uv run streamlit run app/streamlit_app.py)
"""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
# Lets the app run from a plain checkout without installing the package first.
# charts.py only needs pandas and plotly.
sys.path.insert(0, str(ROOT / "src"))

from attribution_etl import charts  # noqa: E402

KPI_DIR = ROOT / "dashboards" / "powerbi" / "data" / "kpi"

st.set_page_config(page_title="Kolom.AI Marketing Attribution", page_icon="📈", layout="wide")


@st.cache_data
def load() -> tuple[charts.Kpis, charts.Headline]:
    kpis = charts.load_kpis(KPI_DIR)
    return kpis, charts.headline(kpis)


k, h = load()


def show(fig, where=st) -> None:
    where.plotly_chart(fig, use_container_width=True)


st.title("Kolom.AI Marketing Attribution")
st.caption(
    "Synthetic data for a portfolio project, modelled on Kolom.AI's own SaaS funnel. "
    "Jan 2025 to Nov 2026, CAD. Revenue is net of refunds, before tax."
)

channels, models, funnel, pipeline = st.tabs(
    ["Channel Performance", "Attribution Models", "Funnel & Campaigns", "Pipeline"]
)

with channels:
    model = st.radio("Attribution model", charts.MODELS, index=2, horizontal=True)
    rows = k.channels[k.channels["model"] == model]
    paid = rows[rows["channel"].isin(charts.PAID)]
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Ad spend", charts.money(h.spend))
    c2.metric("Paying customers", f"{h.customers:,.0f}", help="The same total under every model")
    c3.metric(
        "Paid-channel customers",
        f"{paid['customers'].sum():,.0f}",
        help=f"Credited to paid channels under {model.lower()}",
    )
    c4.metric("Blended CAC", f"${h.blended_cac:,.0f}", help="All spend / all paying customers")
    show(charts.cac_vs_roas(k, h, model))
    table = paid[["channel", "spend", "customers", "cac", "roas", "avg_mrr", "payback_months"]]
    st.dataframe(
        table.rename(columns={"avg_mrr": "avg plan $/month", "payback_months": "payback (months)"}),
        hide_index=True,
        use_container_width=True,
    )

with models:
    c1, c2, c3 = st.columns(3)
    c1.metric("Journeys with 2+ sessions", f"{h.multi_session_pct:.0f}%")
    c2.metric("Journeys across 2+ channels", f"{h.multi_channel_pct:.0f}%")
    c3.metric(
        "People on 2+ devices",
        f"{h.multi_device_pct:.0f}%",
        help="Only visible because the pipeline stitches identities",
    )
    show(charts.credit_by_model(k, h))
    show(charts.roas_by_model(k, h))

with funnel:
    left, right = st.columns(2)
    show(charts.visit_to_paid(k, h), left)
    show(charts.plan_value(k, h), right)
    show(charts.campaign_roas(k, h))
    show(charts.monthly_sessions(k, h))

with pipeline:
    c1, c2, c3 = st.columns(3)
    c1.metric("Full run time", f"{h.full_run_seconds:.0f} s")
    c2.metric("Web events extracted", f"{h.full_run_events:,}")
    c3.metric("Records rejected (kept with a reason)", f"{h.full_run_rejected:,}")
    st.subheader("Run log (ops.etl_runs)")
    st.dataframe(k.runs, hide_index=True, use_container_width=True)
