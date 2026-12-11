-- Attribution: how much credit each touchpoint gets for a person's trial, under three models.
--   First touch: all credit to the session that started the journey.
--   Last touch:  all credit to the session in which the trial started.
--   Linear:      credit shared equally across every session in the journey.
-- Each person's credits add up to 1 under every model.
CREATE VIEW analytics.v_attribution AS
SELECT 'First touch' AS model, person_key, channel_key, campaign_key, 1.0 AS credit
FROM analytics.v_touchpoints
WHERE touch_number = 1
UNION ALL
SELECT 'Last touch', person_key, channel_key, campaign_key, 1.0
FROM analytics.v_touchpoints
WHERE touch_number = touches
UNION ALL
SELECT 'Linear', person_key, channel_key, campaign_key, 1.0 / touches
FROM analytics.v_touchpoints;
