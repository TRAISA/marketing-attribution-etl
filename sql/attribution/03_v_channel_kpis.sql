-- Channel KPIs under each attribution model.
--   CAC            = spend / customers credited to the channel
--   ROAS           = net revenue to date (charges minus refunds) credited / spend
--   payback_months = CAC / average monthly plan price: months of revenue to win back the cost
CREATE VIEW analytics.v_channel_kpis AS
WITH credited AS (
    SELECT
        a.model,
        a.channel_key,
        SUM(a.credit)                                                       AS trials,
        SUM(a.credit) FILTER (WHERE c.customer_since IS NOT NULL)           AS customers,
        SUM(a.credit * c.net_revenue)                                       AS revenue,
        SUM(a.credit * c.mrr) FILTER (WHERE c.customer_since IS NOT NULL)   AS mrr_credit
    FROM analytics.v_attribution AS a
    JOIN marts.dim_customer AS c USING (person_key)
    GROUP BY a.model, a.channel_key
),
spend AS (
    SELECT channel_key, SUM(spend) AS spend
    FROM marts.fact_ad_spend
    GROUP BY channel_key
),
models AS (
    SELECT DISTINCT model FROM analytics.v_attribution
)
SELECT
    models.model,
    ch.channel_name                                                   AS channel,
    ch.channel_group,
    COALESCE(sp.spend, 0)                                             AS spend,
    ROUND(COALESCE(cr.trials, 0), 1)                                  AS trials,
    ROUND(COALESCE(cr.customers, 0), 1)                               AS customers,
    ROUND(COALESCE(cr.revenue, 0), 2)                                 AS revenue,
    ROUND(sp.spend / NULLIF(cr.customers, 0), 2)                      AS cac,
    ROUND(cr.revenue / NULLIF(sp.spend, 0), 2)                        AS roas,
    ROUND(cr.mrr_credit / NULLIF(cr.customers, 0), 2)                 AS avg_mrr,
    ROUND(sp.spend / NULLIF(cr.mrr_credit, 0), 1)                     AS payback_months
FROM models
CROSS JOIN marts.dim_channel AS ch
LEFT JOIN credited AS cr ON cr.model = models.model AND cr.channel_key = ch.channel_key
LEFT JOIN spend AS sp ON sp.channel_key = ch.channel_key;
