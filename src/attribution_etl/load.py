"""Load validated records into PostgreSQL with SQLAlchemy.

Staging loads are upserts keyed on each source's natural key, so loading the same file twice, or
receiving the same webhook twice, never creates duplicates. Marts are replaced in one
transaction, so readers never see a half-built model.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from typing import Any

import pandas as pd
from sqlalchemy import Connection, Engine, create_engine, delete, select, text
from sqlalchemy.dialects.postgresql import insert

from attribution_etl import models as m
from attribution_etl.config import settings
from attribution_etl.validate import AdSpendRow, CrmContact, PaymentWebhook, Reject, WebEvent

BATCH = 5_000


def engine(database: str | None = None) -> Engine:
    return create_engine(settings().sqlalchemy_url(database))


def create_schema(conn: Connection) -> None:
    """Create the schemas and every table that does not exist yet."""
    for schema in m.SCHEMAS:
        conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {schema}"))
    m.Base.metadata.create_all(conn)


def utc_naive(ts: datetime | None) -> datetime | None:
    """Store every timestamp as naive UTC, whatever offset the source used."""
    if ts is None or ts.tzinfo is None:
        return ts
    return ts.astimezone(UTC).replace(tzinfo=None)


def _batches(rows: Sequence[dict], size: int = BATCH) -> Iterable[Sequence[dict]]:
    for i in range(0, len(rows), size):
        yield rows[i : i + size]


def upsert(
    conn: Connection, model: type[m.Base], rows: Sequence[dict[str, Any]], update: bool = True
) -> int:
    """Insert rows; on a key conflict, update the row (or skip it if update=False)."""
    if not rows:
        return 0
    table = model.__table__
    keys = [c.name for c in table.primary_key.columns]
    stmt = insert(table)
    if update:
        cols = {c: stmt.excluded[c] for c in rows[0] if c not in keys}
        stmt = stmt.on_conflict_do_update(index_elements=keys, set_=cols)
    else:
        stmt = stmt.on_conflict_do_nothing(index_elements=keys)
    # One prepared statement with the rows as parameters: SQLAlchemy batches them efficiently.
    for chunk in _batches(rows):
        conn.execute(stmt, list(chunk))
    return len(rows)


# --- staging: one function per source ------------------------------------------------------


def load_web_events(conn: Connection, events: list[WebEvent]) -> int:
    rows = [
        {
            "event_id": e.event_id,
            "anonymous_id": e.anonymous_id,
            "event_type": e.event_type,
            "ts": utc_naive(e.ts),
            "url": e.url,
            "referrer": e.referrer,
            "utm_source": e.utm.source if e.utm else None,
            "utm_medium": e.utm.medium if e.utm else None,
            "utm_campaign": e.utm.campaign if e.utm else None,
            "email": e.email.lower() if e.email else None,
        }
        for e in events
    ]
    return upsert(conn, m.StgWebEvent, rows, update=False)  # events never change


def load_crm(conn: Connection, contacts: list[CrmContact]) -> int:
    rows = []
    for c in contacts:
        row = c.model_dump()
        row["email"] = row["email"].lower()
        for col in ("created_at", "trial_started_at", "customer_since", "churned_at"):
            row[col] = utc_naive(row[col])
        rows.append(row)
    return upsert(conn, m.StgCrmContact, rows)  # the latest export wins


def load_payments(conn: Connection, hooks: list[PaymentWebhook]) -> int:
    # Repeat deliveries share an event_id; keep the first and skip the rest.
    unique = {h.event_id: h for h in reversed(hooks)}
    rows = [
        {
            "event_id": h.event_id,
            "type": h.type,
            "created": utc_naive(h.created),
            "charge_id": h.data.charge_id,
            "customer_email": h.data.customer_email.lower(),
            "amount": h.data.amount,
            "currency": h.data.currency,
            "plan": h.data.plan,
        }
        for h in unique.values()
    ]
    return upsert(conn, m.StgPayment, rows, update=False)


def load_ad_spend(conn: Connection, rows_in: list[AdSpendRow]) -> int:
    return upsert(conn, m.StgAdSpend, [r.model_dump() for r in rows_in])


# --- marts ----------------------------------------------------------------------------------


def replace_marts(conn: Connection, frames: dict[type[m.Base], pd.DataFrame]) -> dict[str, int]:
    """Delete every mart table's rows and insert the new ones, in foreign-key order."""
    for model in m.MART_TABLES:
        conn.execute(delete(model))
    counts = {}
    for model in reversed(m.MART_TABLES):
        df = frames[model]
        rows = df.astype(object).where(df.notna(), None).to_dict("records")
        for chunk in _batches(rows):
            conn.execute(model.__table__.insert(), list(chunk))
        counts[model.__tablename__] = len(rows)
    return counts


def read_table(conn: Connection, model: type[m.Base]) -> pd.DataFrame:
    return pd.read_sql(select(model.__table__), conn)


# --- ops ------------------------------------------------------------------------------------


def watermark(conn: Connection, source: str) -> datetime | None:
    row = conn.execute(
        select(m.EtlWatermark.high_watermark).where(m.EtlWatermark.source == source)
    ).first()
    return row[0] if row else None


def set_watermark(conn: Connection, source: str, value: datetime) -> None:
    upsert(
        conn,
        m.EtlWatermark,
        [
            {
                "source": source,
                "high_watermark": utc_naive(value),
                "updated_at": datetime.now(UTC).replace(tzinfo=None),
            }
        ],
    )


def log_rejects(conn: Connection, run_id: int, rejects: list[Reject]) -> int:
    rows = [
        {
            "run_id": run_id,
            "source": r.source,
            "record_key": r.record_key,
            "reason": r.reason,
            "payload": r.payload,
        }
        for r in rejects
    ]
    for chunk in _batches(rows):
        conn.execute(m.EtlReject.__table__.insert(), list(chunk))
    return len(rows)
