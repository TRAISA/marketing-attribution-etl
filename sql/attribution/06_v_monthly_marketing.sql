-- Monthly trend by channel: sessions, spend, and trials and customers credited by last touch.
CREATE VIEW analytics.v_monthly_marketing AS
WITH sessions AS (
    SELECT DATE_TRUNC('month', session_start)::DATE AS month_start, channel_key, COUNT(*) AS sessions
    FROM marts.fact_sessions
    GROUP BY 1, 2
),
spend AS (
    SELECT d.month_start, f.channel_key, SUM(f.spend) AS spend
    FROM marts.fact_ad_spend AS f
    JOIN marts.dim_date AS d USING (date_key)
    GROUP BY 1, 2
),
trials AS (
    SELECT DATE_TRUNC('month', c.trial_at)::DATE AS month_start, a.channel_key,
           SUM(a.credit) AS trials,
           SUM(a.credit) FILTER (WHERE c.customer_since IS NOT NULL) AS customers
    FROM analytics.v_attribution AS a
    JOIN marts.dim_customer AS c USING (person_key)
    WHERE a.model = 'Last touch'
    GROUP BY 1, 2
)
SELECT
    s.month_start,
    ch.channel_name                         AS channel,
    s.sessions,
    COALESCE(sp.spend, 0)                   AS spend,
    ROUND(COALESCE(t.trials, 0), 1)         AS trials,
    ROUND(COALESCE(t.customers, 0), 1)      AS customers
FROM sessions AS s
JOIN marts.dim_channel AS ch USING (channel_key)
LEFT JOIN spend AS sp USING (month_start, channel_key)
LEFT JOIN trials AS t USING (month_start, channel_key);
