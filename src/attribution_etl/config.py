"""Project paths and database settings, read from environment variables or a .env file."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SQL_DIR = PROJECT_ROOT / "sql"
DATA_DIR = PROJECT_ROOT / "data"
EXPORT_DIR = PROJECT_ROOT / "dashboards" / "powerbi" / "data"

load_dotenv(PROJECT_ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    """Connection settings for PostgreSQL (warehouse) and MongoDB (raw web events)."""

    pg_host: str
    pg_port: int
    pg_db: str
    pg_user: str
    pg_password: str
    mongo_uri: str
    mongo_db: str

    def sqlalchemy_url(self, database: str | None = None) -> str:
        """SQLAlchemy URL, optionally for another database on the same server."""
        db = database or self.pg_db
        return (
            f"postgresql+psycopg://{self.pg_user}:{self.pg_password}"
            f"@{self.pg_host}:{self.pg_port}/{db}"
        )


def settings() -> Settings:
    """Read settings. The defaults match docker-compose.yml."""
    return Settings(
        pg_host=os.getenv("POSTGRES_HOST", "localhost"),
        pg_port=int(os.getenv("POSTGRES_PORT", "5402")),
        pg_db=os.getenv("POSTGRES_DB", "kolom_marketing"),
        pg_user=os.getenv("POSTGRES_USER", "bi"),
        pg_password=os.getenv("POSTGRES_PASSWORD", "bi_local_only"),
        mongo_uri=os.getenv("MONGO_URI", "mongodb://localhost:27002"),
        mongo_db=os.getenv("MONGO_DB", "kolom_raw"),
    )
