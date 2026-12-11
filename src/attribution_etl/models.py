"""Every warehouse table, defined once as SQLAlchemy ORM models.

    staging  validated raw records, upserted by their natural key (safe to load twice)
    marts    the reporting model, rebuilt from staging on every run
    ops      pipeline bookkeeping: run log, reject log, watermarks

The KPI and attribution views live in sql/attribution/ because they are plain SQL.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

SCHEMAS = ("staging", "marts", "ops")
Money = Numeric(12, 2)


class Base(DeclarativeBase):
    pass


# --- staging ------------------------------------------------------------------------------


class StgWebEvent(Base):
    __tablename__ = "web_events"
    __table_args__ = {"schema": "staging"}
    event_id: Mapped[str] = mapped_column(String, primary_key=True)
    anonymous_id: Mapped[str] = mapped_column(String, index=True)
    event_type: Mapped[str] = mapped_column(String)
    ts: Mapped[datetime] = mapped_column(DateTime, index=True)
    url: Mapped[str] = mapped_column(Text)
    referrer: Mapped[str] = mapped_column(Text)
    utm_source: Mapped[str | None] = mapped_column(String)
    utm_medium: Mapped[str | None] = mapped_column(String)
    utm_campaign: Mapped[str | None] = mapped_column(String)
    email: Mapped[str | None] = mapped_column(String)


class StgCrmContact(Base):
    __tablename__ = "crm_contacts"
    __table_args__ = {"schema": "staging"}
    contact_id: Mapped[str] = mapped_column(String, primary_key=True)
    email: Mapped[str] = mapped_column(String, unique=True)
    first_name: Mapped[str | None] = mapped_column(String)
    last_name: Mapped[str | None] = mapped_column(String)
    company: Mapped[str | None] = mapped_column(String)
    company_size: Mapped[str | None] = mapped_column(String)
    lifecycle_stage: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    trial_started_at: Mapped[datetime | None] = mapped_column(DateTime)
    customer_since: Mapped[datetime | None] = mapped_column(DateTime)
    churned_at: Mapped[datetime | None] = mapped_column(DateTime)
    crm_source: Mapped[str | None] = mapped_column(String)
    plan: Mapped[str | None] = mapped_column(String)


class StgPayment(Base):
    __tablename__ = "payments"
    __table_args__ = {"schema": "staging"}
    event_id: Mapped[str] = mapped_column(String, primary_key=True)  # dedupes repeat deliveries
    type: Mapped[str] = mapped_column(String)
    created: Mapped[datetime] = mapped_column(DateTime)
    charge_id: Mapped[str] = mapped_column(String)
    customer_email: Mapped[str] = mapped_column(String)
    amount: Mapped[float] = mapped_column(Money)
    currency: Mapped[str] = mapped_column(String(3))
    plan: Mapped[str] = mapped_column(String)


class StgAdSpend(Base):
    __tablename__ = "ad_spend"
    __table_args__ = {"schema": "staging"}
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    channel: Mapped[str] = mapped_column(String, primary_key=True)
    campaign: Mapped[str] = mapped_column(String, primary_key=True)
    impressions: Mapped[int] = mapped_column(Integer)
    clicks: Mapped[int] = mapped_column(Integer)
    spend: Mapped[float] = mapped_column(Money)


# --- marts --------------------------------------------------------------------------------


class DimDate(Base):
    __tablename__ = "dim_date"
    __table_args__ = {"schema": "marts"}
    date_key: Mapped[int] = mapped_column(Integer, primary_key=True)  # YYYYMMDD
    full_date: Mapped[date] = mapped_column(Date, unique=True)
    year: Mapped[int] = mapped_column(Integer)
    quarter: Mapped[int] = mapped_column(Integer)
    month: Mapped[int] = mapped_column(Integer)
    month_name: Mapped[str] = mapped_column(String(3))
    month_start: Mapped[date] = mapped_column(Date)
    week_start: Mapped[date] = mapped_column(Date)
    day_of_week: Mapped[int] = mapped_column(Integer)  # 1 = Monday
    is_weekend: Mapped[bool] = mapped_column(Boolean)


class DimChannel(Base):
    __tablename__ = "dim_channel"
    __table_args__ = {"schema": "marts"}
    channel_key: Mapped[int] = mapped_column(Integer, primary_key=True)
    channel_name: Mapped[str] = mapped_column(String, unique=True)
    channel_group: Mapped[str] = mapped_column(String)  # Paid, Sponsored, Unpaid
    is_paid: Mapped[bool] = mapped_column(Boolean)


class DimCampaign(Base):
    __tablename__ = "dim_campaign"
    __table_args__ = {"schema": "marts"}
    campaign_key: Mapped[int] = mapped_column(Integer, primary_key=True)
    channel_key: Mapped[int] = mapped_column(ForeignKey("marts.dim_channel.channel_key"))
    campaign_name: Mapped[str] = mapped_column(String)


class DimCustomer(Base):
    """One row per identified person (anyone who left an email). No names or raw emails."""

    __tablename__ = "dim_customer"
    __table_args__ = {"schema": "marts"}
    person_key: Mapped[int] = mapped_column(Integer, primary_key=True)
    email_hash: Mapped[str] = mapped_column(String(32), unique=True)
    company_size: Mapped[str | None] = mapped_column(String)
    lifecycle_stage: Mapped[str] = mapped_column(String)
    crm_source: Mapped[str | None] = mapped_column(String)  # hand-entered in the CRM, unreliable
    devices: Mapped[int] = mapped_column(Integer)  # anonymous ids stitched to this person
    first_seen_at: Mapped[datetime | None] = mapped_column(DateTime)
    lead_at: Mapped[datetime | None] = mapped_column(DateTime)
    trial_at: Mapped[datetime | None] = mapped_column(DateTime)
    trial_session_id: Mapped[str | None] = mapped_column(String)
    customer_since: Mapped[datetime | None] = mapped_column(DateTime)
    churned_at: Mapped[datetime | None] = mapped_column(DateTime)
    plan: Mapped[str | None] = mapped_column(String)
    mrr: Mapped[float | None] = mapped_column(Money)
    net_revenue: Mapped[float] = mapped_column(Money)


class FactSession(Base):
    __tablename__ = "fact_sessions"
    __table_args__ = {"schema": "marts"}
    session_id: Mapped[str] = mapped_column(String, primary_key=True)
    anonymous_id: Mapped[str] = mapped_column(String)
    person_key: Mapped[int | None] = mapped_column(
        ForeignKey("marts.dim_customer.person_key"), index=True
    )
    date_key: Mapped[int] = mapped_column(ForeignKey("marts.dim_date.date_key"))
    channel_key: Mapped[int] = mapped_column(ForeignKey("marts.dim_channel.channel_key"))
    campaign_key: Mapped[int | None] = mapped_column(ForeignKey("marts.dim_campaign.campaign_key"))
    session_start: Mapped[datetime] = mapped_column(DateTime)
    session_end: Mapped[datetime] = mapped_column(DateTime)
    landing_url: Mapped[str] = mapped_column(Text)
    pageviews: Mapped[int] = mapped_column(Integer)
    viewed_pricing: Mapped[bool] = mapped_column(Boolean)
    lead_captured: Mapped[bool] = mapped_column(Boolean)
    trial_started: Mapped[bool] = mapped_column(Boolean)


class FactFunnelEvent(Base):
    """One funnel step (lead, trial, customer) reached by one person."""

    __tablename__ = "fact_funnel_events"
    __table_args__ = {"schema": "marts"}
    person_key: Mapped[int] = mapped_column(
        ForeignKey("marts.dim_customer.person_key"), primary_key=True
    )
    step: Mapped[str] = mapped_column(String, primary_key=True)
    step_order: Mapped[int] = mapped_column(Integer)
    event_ts: Mapped[datetime] = mapped_column(DateTime)
    date_key: Mapped[int] = mapped_column(ForeignKey("marts.dim_date.date_key"))


class FactPayment(Base):
    __tablename__ = "fact_payments"
    __table_args__ = {"schema": "marts"}
    event_id: Mapped[str] = mapped_column(String, primary_key=True)
    charge_id: Mapped[str] = mapped_column(String)
    person_key: Mapped[int] = mapped_column(ForeignKey("marts.dim_customer.person_key"))
    date_key: Mapped[int] = mapped_column(ForeignKey("marts.dim_date.date_key"))
    created: Mapped[datetime] = mapped_column(DateTime)
    payment_type: Mapped[str] = mapped_column(String)  # charge or refund
    plan: Mapped[str] = mapped_column(String)
    amount: Mapped[float] = mapped_column(Money)  # refunds are negative


class FactAdSpend(Base):
    __tablename__ = "fact_ad_spend"
    __table_args__ = {"schema": "marts"}
    date_key: Mapped[int] = mapped_column(ForeignKey("marts.dim_date.date_key"), primary_key=True)
    campaign_key: Mapped[int] = mapped_column(
        ForeignKey("marts.dim_campaign.campaign_key"), primary_key=True
    )
    channel_key: Mapped[int] = mapped_column(ForeignKey("marts.dim_channel.channel_key"))
    impressions: Mapped[int] = mapped_column(Integer)
    clicks: Mapped[int] = mapped_column(Integer)
    spend: Mapped[float] = mapped_column(Money)


# Child tables first, so a full refresh can delete in this order and insert in reverse.
MART_TABLES = [
    FactAdSpend,
    FactPayment,
    FactFunnelEvent,
    FactSession,
    DimCustomer,
    DimCampaign,
    DimChannel,
    DimDate,
]


# --- ops ----------------------------------------------------------------------------------


class EtlRun(Base):
    __tablename__ = "etl_runs"
    __table_args__ = {"schema": "ops"}
    run_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    mode: Mapped[str] = mapped_column(String)  # full or incremental
    status: Mapped[str] = mapped_column(String)  # running, success, failed
    started_at: Mapped[datetime] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    seconds: Mapped[float | None] = mapped_column(Numeric(10, 2))
    events_extracted: Mapped[int | None] = mapped_column(BigInteger)
    rows_loaded: Mapped[int | None] = mapped_column(BigInteger)
    rows_rejected: Mapped[int | None] = mapped_column(BigInteger)
    details: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)


class EtlReject(Base):
    __tablename__ = "etl_rejects"
    __table_args__ = {"schema": "ops"}
    reject_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("ops.etl_runs.run_id"))
    source: Mapped[str] = mapped_column(String)
    record_key: Mapped[str | None] = mapped_column(String)
    reason: Mapped[str] = mapped_column(Text)
    payload: Mapped[str] = mapped_column(Text)


class EtlWatermark(Base):
    __tablename__ = "etl_watermarks"
    __table_args__ = {"schema": "ops"}
    source: Mapped[str] = mapped_column(String, primary_key=True)
    high_watermark: Mapped[datetime] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = mapped_column(DateTime)
