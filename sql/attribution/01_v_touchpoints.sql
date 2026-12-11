-- Touchpoints: every session a person had in the 90 days up to and including the session in
-- which they started their trial. Sessions on any stitched device count.
CREATE VIEW analytics.v_touchpoints AS
WITH journeys AS (
    SELECT
        c.person_key,
        s.session_id,
        s.session_start,
        s.channel_key,
        s.campaign_key
    FROM marts.dim_customer AS c
    JOIN marts.fact_sessions AS s ON s.person_key = c.person_key
    WHERE c.trial_at IS NOT NULL
      AND s.session_start <= c.trial_at
      AND s.session_start > c.trial_at - INTERVAL '90 days'
)
SELECT
    journeys.*,
    ROW_NUMBER() OVER (PARTITION BY person_key ORDER BY session_start, session_id) AS touch_number,
    COUNT(*) OVER (PARTITION BY person_key)                                       AS touches
FROM journeys;
