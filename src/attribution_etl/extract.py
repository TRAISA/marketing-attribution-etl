"""Extract raw records from the four sources.

Web events come from MongoDB, incrementally: only events newer than the last loaded timestamp
(the watermark). The CRM export, payment webhook log and ad-spend file are full file drops, read
whole on every run. Loading them is idempotent, so re-reading costs nothing but time.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pandas as pd
from pymongo.database import Database

from attribution_etl.seed_mongo import COLLECTION


def web_events(db: Database, since: datetime | None) -> list[dict]:
    """Events with `ts` after the watermark, oldest first. All events if there is no watermark."""
    query = {"ts": {"$gt": since}} if since else {}
    return list(db[COLLECTION].find(query, {"_id": 0}).sort([("ts", 1), ("event_id", 1)]))


def _csv_records(path: Path) -> list[dict]:
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    return [{k: (v if v != "" else None) for k, v in row.items()} for row in df.to_dict("records")]


def crm_contacts(source: Path) -> list[dict]:
    return _csv_records(source / "crm_contacts.csv")


def ad_spend(source: Path) -> list[dict]:
    return _csv_records(source / "ad_spend.csv")


def payments(source: Path) -> list[dict]:
    with open(source / "payments.jsonl", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]
