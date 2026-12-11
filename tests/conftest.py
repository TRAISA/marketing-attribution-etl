"""Shared fixtures. Pipeline tests run on the committed sample in separate test databases, so
they never touch the full-size warehouse that `make run` builds."""

from __future__ import annotations

import os

import psycopg
import pytest
from pymongo import MongoClient
from pymongo.errors import PyMongoError

from attribution_etl import pipeline
from attribution_etl.config import settings
from attribution_etl.load import engine
from attribution_etl.seed_mongo import mongo_db, read_events, seed
from tests.helpers import MONGO_TEST_DB, PG_TEST_DB, SAMPLE_DIR


def _reachable() -> bool:
    s = settings()
    try:
        MongoClient(s.mongo_uri, serverSelectionTimeoutMS=3000).admin.command("ping")
        with psycopg.connect(
            host=s.pg_host,
            port=s.pg_port,
            dbname="postgres",
            user=s.pg_user,
            password=s.pg_password,
            connect_timeout=3,
        ):
            return True
    except (PyMongoError, psycopg.OperationalError):
        return False


@pytest.fixture(scope="session")
def dbs() -> None:
    """Make sure both databases are up and the PostgreSQL test database exists."""
    if not _reachable():
        if os.getenv("REQUIRE_DB") == "1":
            pytest.fail("PostgreSQL and MongoDB are required (REQUIRE_DB=1) but not reachable")
        pytest.skip("PostgreSQL/MongoDB are not running; start them with `make setup`")
    s = settings()
    with psycopg.connect(
        host=s.pg_host,
        port=s.pg_port,
        dbname="postgres",
        user=s.pg_user,
        password=s.pg_password,
        autocommit=True,
    ) as conn:
        if not conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (PG_TEST_DB,)
        ).fetchone():
            conn.execute(f"CREATE DATABASE {PG_TEST_DB}")


def run_sample(full: bool = True) -> dict:
    return pipeline.run(SAMPLE_DIR, full=full, pg_database=PG_TEST_DB, mongo_database=MONGO_TEST_DB)


def seed_sample(keep=lambda doc: True, append: bool = False) -> int:
    events = (doc for doc in read_events(SAMPLE_DIR / "web_events.jsonl.gz") if keep(doc))
    return seed(events, mongo_db(MONGO_TEST_DB), append=append)


@pytest.fixture(scope="session")
def reference_run(dbs) -> dict:
    """Seed MongoDB with the whole sample and run the pipeline once, in full."""
    seed_sample()
    return run_sample(full=True)


@pytest.fixture(scope="session")
def pg(reference_run):
    """A read connection to the test warehouse built by the reference run.

    Autocommit, so its reads never hold locks: an open read transaction would make the next
    pipeline run wait to rebuild the views it had queried.
    """
    with engine(PG_TEST_DB).connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        yield conn
