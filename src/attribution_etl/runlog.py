"""Print the most recent pipeline runs from ops.etl_runs as a Markdown table.

Used by the scheduled GitHub Actions workflow to publish the run log as its job summary.

Usage:
    python -m attribution_etl.runlog [--limit 10]
"""

from __future__ import annotations

import argparse

import pandas as pd

from attribution_etl.load import engine


def recent_runs(limit: int = 10, database: str | None = None) -> pd.DataFrame:
    sql = f"""
        SELECT run_id, mode, status, started_at, seconds, events_extracted, rows_loaded,
               rows_rejected
        FROM ops.etl_runs ORDER BY run_id DESC LIMIT {int(limit)}
    """
    return pd.read_sql(sql, engine(database))


def to_markdown(df: pd.DataFrame) -> str:
    header = "| " + " | ".join(df.columns) + " |"
    rule = "|" + "---|" * len(df.columns)
    rows = [
        "| " + " | ".join("" if pd.isna(v) else str(v) for v in row) + " |"
        for row in df.itertuples(index=False)
    ]
    return "\n".join([header, rule, *rows])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--limit", type=int, default=10)
    args = parser.parse_args()
    print("### Pipeline runs (ops.etl_runs)\n")
    print(to_markdown(recent_runs(args.limit)))


if __name__ == "__main__":
    main()
