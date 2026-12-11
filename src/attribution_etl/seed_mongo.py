"""Load the generated web events into MongoDB, the way the site's tracking system would.

Timestamps are stored as real dates, so the pipeline can extract "everything newer than the last
run" with an indexed range query.

Usage:
    python -m attribution_etl.seed_mongo --source data/raw            # replace all events
    python -m attribution_etl.seed_mongo --source data/raw --append   # add without clearing
"""

from __future__ import annotations

import argparse
import gzip
import json
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

from pymongo import ASCENDING, MongoClient
from pymongo.database import Database

from attribution_etl.config import settings

COLLECTION = "web_events"
BATCH = 5_000


def mongo_db(database: str | None = None) -> Database:
    s = settings()
    return MongoClient(s.mongo_uri, serverSelectionTimeoutMS=5000)[database or s.mongo_db]


def read_events(path: Path) -> Iterator[dict]:
    """Yield events from a .jsonl.gz file, with `ts` parsed into a datetime."""
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            doc = json.loads(line)
            doc["ts"] = datetime.strptime(doc["ts"], "%Y-%m-%dT%H:%M:%SZ")
            yield doc


def seed(events: Iterator[dict], db: Database, append: bool = False) -> int:
    """Insert events into the web_events collection. Returns the number inserted."""
    coll = db[COLLECTION]
    if not append:
        coll.drop()
    coll.create_index([("ts", ASCENDING)])
    coll.create_index("event_id", unique=True)
    inserted, batch = 0, []
    for doc in events:
        batch.append(doc)
        if len(batch) == BATCH:
            inserted += len(coll.insert_many(batch, ordered=False).inserted_ids)
            batch = []
    if batch:
        inserted += len(coll.insert_many(batch, ordered=False).inserted_ids)
    return inserted


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", type=Path, default=Path("data/raw"))
    parser.add_argument("--append", action="store_true", help="keep existing events")
    args = parser.parse_args()
    n = seed(read_events(args.source / "web_events.jsonl.gz"), mongo_db(), append=args.append)
    print(f"inserted {n:,} web events into MongoDB ({settings().mongo_db}.{COLLECTION})")


if __name__ == "__main__":
    main()
