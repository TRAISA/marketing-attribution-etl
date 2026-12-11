-- Session funnel by the channel of the session: visit -> pricing page -> email -> trial -> paid.
-- "customers" counts trials started in that channel's sessions that later paid (last touch).
CREATE VIEW analytics.v_funnel_by_channel AS
WITH steps AS (
    SELECT
        ch.channel_name                                                   AS channel,
        COUNT(*)                                                          AS sessions,
        COUNT(*) FILTER (WHERE s.viewed_pricing)                          AS pricing_sessions,
        COUNT(*) FILTER (WHERE s.lead_captured)                           AS lead_sessions,
        COUNT(*) FILTER (WHERE s.trial_started)                           AS trial_sessions,
        COUNT(*) FILTER (WHERE c.customer_since IS NOT NULL)              AS customers
    FROM marts.fact_sessions AS s
    JOIN marts.dim_channel AS ch USING (channel_key)
    LEFT JOIN marts.dim_customer AS c ON c.trial_session_id = s.session_id
    GROUP BY ch.channel_name
)
SELECT
    steps.*,
    ROUND(100.0 * pricing_sessions / sessions, 1)                          AS pricing_rate_pct,
    ROUND(100.0 * trial_sessions / sessions, 2)                            AS trial_rate_pct,
    ROUND(100.0 * customers / NULLIF(trial_sessions, 0), 1)                AS trial_to_paid_pct,
    ROUND(100.0 * customers / sessions, 3)                                 AS visit_to_paid_pct
FROM steps;
