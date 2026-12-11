# Kolom.AI marketing attribution ETL. Run `make help` for the targets.
# Recipes are single commands so they work in both sh (Linux/macOS, CI) and cmd (Windows).

PY = uv run python -m attribution_etl

.PHONY: help setup data sample seed run export report test lint format dashboard down clean

help:
	@echo setup     - install Python dependencies, start PostgreSQL and MongoDB in Docker
	@echo data      - generate the full mock dataset into data/raw
	@echo sample    - regenerate the small committed sample in data/sample
	@echo seed      - load the web events into MongoDB, as the tracking system would
	@echo run       - generate data, seed MongoDB, run the ETL pipeline
	@echo export    - export the marts and KPI views to CSV for Power BI and the dashboard
	@echo report    - build the public case study: site/index.html and its PDF (needs Chrome or Edge)
	@echo test      - run tests, including pipeline and data-quality checks against the databases
	@echo lint      - check code style with ruff
	@echo dashboard - start the Streamlit dashboard
	@echo down      - stop the database containers
	@echo clean     - delete generated data and caches

setup:
	uv sync --all-groups
	docker compose up -d --wait

data:
	$(PY).generate --seed 42 --scale 1.0 --out data/raw

sample:
	$(PY).generate --seed 42 --scale 0.2 --out data/sample

seed:
	$(PY).seed_mongo --source data/raw

run: data seed
	$(PY).pipeline --source data/raw

export:
	$(PY).export

report:
	$(PY).report

test:
	uv run pytest

lint:
	uv run ruff check .
	uv run ruff format --check .

format:
	uv run ruff format .
	uv run ruff check --fix .

dashboard:
	uv run streamlit run app/streamlit_app.py

down:
	docker compose down

clean:
	$(PY).clean
