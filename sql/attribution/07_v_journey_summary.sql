-- How people reach a trial: how many sessions, channels and devices their journey used.
CREATE VIEW analytics.v_journey_summary AS
WITH per_person AS (
    SELECT
        t.person_key,
        MAX(t.touches)                    AS touches,
        COUNT(DISTINCT t.channel_key)     AS channels,
        MAX(c.devices)                    AS devices,
        BOOL_OR(c.customer_since IS NOT NULL) AS is_customer
    FROM analytics.v_touchpoints AS t
    JOIN marts.dim_customer AS c USING (person_key)
    GROUP BY t.person_key
)
SELECT
    COUNT(*)                                                         AS people_with_trial,
    ROUND(AVG(touches), 2)                                           AS avg_sessions_to_trial,
    ROUND(100.0 * AVG((touches > 1)::INT), 1)                        AS multi_session_pct,
    ROUND(100.0 * AVG((channels > 1)::INT), 1)                       AS multi_channel_pct,
    ROUND(100.0 * AVG((devices > 1)::INT), 1)                        AS multi_device_pct,
    ROUND(100.0 * AVG((channels > 1)::INT) FILTER (WHERE is_customer), 1) AS customers_multi_channel_pct
FROM per_person;
