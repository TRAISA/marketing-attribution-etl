"""Run the ETL: extract -> validate -> load staging -> rebuild marts -> create KPI views.

    --incremental (default)  load only web events newer than the watermark, then rebuild
    --full                   clear staging and the watermark, then load everything

Every run is logged in ops.etl_runs and every rejected record in ops.etl_rejects. The loads, the
mart rebuild and the views commit together, so a failed run leaves the last good warehouse in
place and is logged as failed with its error.

Usage:
    python -m attribution_etl.pipeline --source data/raw [--full]
"""

from __future__ import annotations

import argparse
import time
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import Connection, delete, insert, text, update

from attribution_etl import extract, load, transform
from attribution_etl import models as m
from attribution_etl import validate as v
from attribution_etl.config import SQL_DIR
from attribution_etl.seed_mongo import mongo_db

STAGING = [m.StgWebEvent, m.StgCrmContact, m.StgPayment, m.StgAdSpend]


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def create_views(conn: Connection) -> None:
    """Recreate the analytics views from sql/attribution/*.sql, in file-name order."""
    conn.execute(text("DROP SCHEMA IF EXISTS analytics CASCADE"))
    conn.execute(text("CREATE SCHEMA analytics"))
    for path in sorted((SQL_DIR / "attribution").glob("*.sql")):
        conn.execute(text(path.read_text(encoding="utf-8")))


def _start_run(engine, mode: str) -> int:
    with engine.begin() as conn:
        load.create_schema(conn)
        return conn.execute(
            insert(m.EtlRun)
            .values(mode=mode, status="running", started_at=_now())
            .returning(m.EtlRun.run_id)
        ).scalar_one()


def run(
    source: Path,
    full: bool = False,
    pg_database: str | None = None,
    mongo_database: str | None = None,
    verbose: bool = False,
) -> dict:
    """Run the pipeline once. Returns the run summary (also stored in ops.etl_runs)."""
    log = print if verbose else (lambda *_: None)
    engine = load.engine(pg_database)
    mode = "full" if full else "incremental"
    run_id = _start_run(engine, mode)
    started = time.perf_counter()
    try:
        with engine.begin() as conn:
            # Fail fast (and get logged) if, say, a dashboard query blocks the view rebuild.
            conn.execute(text("SET LOCAL lock_timeout = '30s'"))
            if full:
                for model in STAGING:
                    conn.execute(delete(model))
                conn.execute(delete(m.EtlWatermark))
            since = load.watermark(conn, "web_events")
            raw = {
                "web_events": extract.web_events(mongo_db(mongo_database), since),
                "crm_contacts": extract.crm_contacts(source),
                "payments": extract.payments(source),
                "ad_spend": extract.ad_spend(source),
            }
            contracts = {
                "web_events": (v.WebEvent, "event_id", load.load_web_events),
                "crm_contacts": (v.CrmContact, "contact_id", load.load_crm),
                "payments": (v.PaymentWebhook, "event_id", load.load_payments),
                "ad_spend": (v.AdSpendRow, "campaign", load.load_ad_spend),
            }
            details, loaded, rejected = {}, 0, 0
            for name, (model, key, loader) in contracts.items():
                valid, rejects = v.validate(raw[name], model, name, key)
                n_loaded = loader(conn, valid)
                load.log_rejects(conn, run_id, rejects)
                details[name] = {
                    "read": len(raw[name]),
                    "loaded": n_loaded,
                    "rejected": len(rejects),
                }
                loaded, rejected = loaded + n_loaded, rejected + len(rejects)
                log(
                    f"  {name:<13} read {len(raw[name]):>8,}  loaded {n_loaded:>8,}  "
                    f"rejected {len(rejects):>4,}"
                )
            if raw["web_events"]:
                load.set_watermark(conn, "web_events", max(e["ts"] for e in raw["web_events"]))

            frames = transform.build_marts(*(load.read_table(conn, t) for t in STAGING))
            details["marts"] = load.replace_marts(conn, frames)
            create_views(conn)
            log(f"  marts rebuilt: {details['marts']}")

        seconds = round(time.perf_counter() - started, 2)
        summary = {
            "run_id": run_id,
            "mode": mode,
            "status": "success",
            "seconds": seconds,
            "events_extracted": len(raw["web_events"]),
            "rows_loaded": loaded,
            "rows_rejected": rejected,
            "details": details,
        }
        with engine.begin() as conn:
            conn.execute(
                update(m.EtlRun)
                .where(m.EtlRun.run_id == run_id)
                .values(
                    status="success",
                    finished_at=_now(),
                    seconds=seconds,
                    events_extracted=summary["events_extracted"],
                    rows_loaded=loaded,
                    rows_rejected=rejected,
                    details=details,
                )
            )
        log(f"run {run_id} ({mode}) succeeded in {seconds}s")
        return summary
    except Exception as exc:
        with engine.begin() as conn:
            conn.execute(
                update(m.EtlRun)
                .where(m.EtlRun.run_id == run_id)
                .values(
                    status="failed",
                    finished_at=_now(),
                    seconds=round(time.perf_counter() - started, 2),
                    error=repr(exc)[:2000],
                )
            )
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", type=Path, default=Path("data/raw"))
    parser.add_argument("--full", action="store_true", help="reload everything from scratch")
    args = parser.parse_args()
    run(args.source, full=args.full, verbose=True)


if __name__ == "__main__":
    main()
