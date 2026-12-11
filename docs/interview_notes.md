# How to explain this project

Notes for Raisa. Lead with the business question: which channel actually brings paying
customers?

- **Problem.** Marketing data lives in three systems: web telemetry, the CRM and the payment
  gateway. Joining them by hand each week was slow, and nobody could say what a customer from
  each channel really costs. This mirrors the attribution pipelines I build at Kolom.AI. Here it
  runs on synthetic data for Kolom.AI's own funnel.

- **Approach.** A Python ETL extracts web events from MongoDB incrementally, using a timestamp
  watermark, and reads the CRM, payment and ad-spend drops. Every record is checked against a
  pydantic data contract. Bad records go to a reject log with a reason rather than disappearing.
  Then I sessionize events (30-minute rule), classify channels (UTM tags, falling back to ad
  click IDs and the referrer), and stitch identities across devices by email. SQLAlchemy upserts
  load PostgreSQL. SQL views compute first-touch, last-touch and linear attribution, then CAC,
  ROAS and payback. Every run is logged, and a GitHub Actions workflow runs it weekly.

- **Key decision.** I made the pipeline idempotent and transactional. Re-running it, or
  receiving a duplicate webhook, never double-counts. A failed run rolls back and is logged, so
  the dashboard never shows half-loaded data. I also report all three attribution models side by
  side instead of picking one, because the choice of model changes the answer.

- **Result.** Last touch gives Direct 254 customers; first touch gives it 124. Meta looks like
  the worst paid channel under last touch (1.2x ROAS), but 4.9x under linear, because it starts
  journeys on phones that only identity stitching connects. Newsletter is the one channel that
  stays efficient under every model (3.0–3.7x). A full load of 235,524 events takes about 26
  seconds; 690 malformed events are caught and 115 duplicate webhooks are dropped.

- **What I'd improve.** Move to an orchestrator (Airflow or Dagster) with alerting. Add a
  data-driven attribution model, such as a Markov chain or Shapley values. Handle late-arriving
  events with a lookback window on the watermark instead of a strict "newer than" cut-off.
