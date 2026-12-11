"""Delete generated data and tool caches (used by `make clean`)."""

from __future__ import annotations

import shutil

from attribution_etl.config import DATA_DIR, PROJECT_ROOT

TARGETS = [DATA_DIR / "raw", PROJECT_ROOT / ".pytest_cache", PROJECT_ROOT / ".ruff_cache"]


def main() -> None:
    for path in TARGETS:
        if path.exists():
            shutil.rmtree(path)
            print(f"removed {path.relative_to(PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
