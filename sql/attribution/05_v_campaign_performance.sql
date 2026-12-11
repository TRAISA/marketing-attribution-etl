-- Campaign performance for paid and sponsored campaigns (last-touch credit for trials).
CREATE VIEW analytics.v_campaign_performance AS
WITH spend AS (
    SELECT campaign_key, SUM(spend) AS spend, SUM(clicks) AS clicks, SUM(impressions) AS impressions
    FROM marts.fact_ad_spend
    GROUP BY campaign_key
),
results AS (
    SELECT
        a.campaign_key,
        SUM(a.credit)                                                     AS trials,
        SUM(a.credit) FILTER (WHERE c.customer_since IS NOT NULL)         AS customers,
        SUM(a.credit * c.net_revenue)                                     AS revenue
    FROM analytics.v_attribution AS a
    JOIN marts.dim_customer AS c USING (person_key)
    WHERE a.model = 'Last touch' AND a.campaign_key IS NOT NULL
    GROUP BY a.campaign_key
),
visits AS (
    SELECT campaign_key, COUNT(*) AS sessions
    FROM marts.fact_sessions
    WHERE campaign_key IS NOT NULL
    GROUP BY campaign_key
)
SELECT
    ch.channel_name                                                       AS channel,
    cp.campaign_name                                                      AS campaign,
    COALESCE(sp.spend, 0)                                                 AS spend,
    COALESCE(sp.impressions, 0)                                           AS impressions,
    COALESCE(sp.clicks, 0)                                                AS clicks,
    COALESCE(vi.sessions, 0)                                              AS sessions,
    ROUND(COALESCE(r.trials, 0), 1)                                       AS trials,
    ROUND(COALESCE(r.customers, 0), 1)                                    AS customers,
    ROUND(COALESCE(r.revenue, 0), 2)                                      AS revenue,
    ROUND(sp.spend / NULLIF(sp.clicks, 0), 2)                             AS cpc,
    ROUND(sp.spend / NULLIF(r.customers, 0), 2)                           AS cac,
    ROUND(r.revenue / NULLIF(sp.spend, 0), 2)                             AS roas
FROM marts.dim_campaign AS cp
JOIN marts.dim_channel AS ch USING (channel_key)
LEFT JOIN spend AS sp USING (campaign_key)
LEFT JOIN results AS r USING (campaign_key)
LEFT JOIN visits AS vi USING (campaign_key);
