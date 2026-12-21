-- Raw ICU events in the observation window: inputs, outputs and procedures.
-- Counts and sums per stay (not the 9-statistic temporal builder).
-- Intervals that cross the window edges are clipped: only the share of an amount (assuming a
-- constant rate) and of a duration that falls inside the window is counted.
WITH cohort AS (
    SELECT
        stay_id,
        subject_id,
        hadm_id,
        icu_intime,
        DATETIME_ADD(icu_intime, INTERVAL {{ obs_hours }} HOUR) AS obs_endtime
    FROM {{ cohort_table }}
),

input_features AS (
    SELECT
        c.stay_id,
        COUNT(*) AS inputevents_n,
        COUNT(DISTINCT ie.itemid) AS inputevents_unique_itemids,
        SUM(SAFE_CAST(ie.amount AS FLOAT64) * IF(ie.endtime IS NULL OR ie.endtime <= ie.starttime, 1.0,
                SAFE_DIVIDE(DATETIME_DIFF(LEAST(ie.endtime, c.obs_endtime), GREATEST(ie.starttime, c.icu_intime), MINUTE),
                            DATETIME_DIFF(ie.endtime, ie.starttime, MINUTE)))) AS inputevents_amount_sum,
        AVG(SAFE_CAST(ie.rate AS FLOAT64)) AS inputevents_rate_mean,
        MAX(SAFE_CAST(ie.rate AS FLOAT64)) AS inputevents_rate_max,
        COUNT(DISTINCT ie.ordercategoryname) AS inputevents_unique_order_categories,
        AVG(SAFE_CAST(ie.patientweight AS FLOAT64)) AS inputevents_patientweight_mean
    FROM cohort c
    INNER JOIN `{{ icu }}.inputevents` ie
        ON c.stay_id = ie.stay_id
       AND ie.starttime < c.obs_endtime
       AND COALESCE(ie.endtime, ie.starttime) >= c.icu_intime
    GROUP BY c.stay_id
),

output_features AS (
    SELECT
        c.stay_id,
        COUNT(*) AS outputevents_n,
        COUNT(DISTINCT oe.itemid) AS outputevents_unique_itemids,
        SUM(SAFE_CAST(oe.value AS FLOAT64)) AS outputevents_value_sum,
        AVG(SAFE_CAST(oe.value AS FLOAT64)) AS outputevents_value_mean,
        MAX(SAFE_CAST(oe.value AS FLOAT64)) AS outputevents_value_max
    FROM cohort c
    INNER JOIN `{{ icu }}.outputevents` oe
        ON c.stay_id = oe.stay_id
       AND oe.charttime >= c.icu_intime
       AND oe.charttime < c.obs_endtime
    GROUP BY c.stay_id
),

procedure_features AS (
    SELECT
        c.stay_id,
        COUNT(*) AS procedureevents_n,
        COUNT(DISTINCT pe.itemid) AS procedureevents_unique_itemids,
        SUM(
            CASE
                WHEN pe.starttime IS NOT NULL AND pe.endtime IS NOT NULL
                THEN DATETIME_DIFF(LEAST(pe.endtime, c.obs_endtime), GREATEST(pe.starttime, c.icu_intime), MINUTE) / 60.0
                ELSE NULL
            END
        ) AS procedureevents_duration_hours_sum,
        MAX(
            CASE
                WHEN pe.starttime IS NOT NULL AND pe.endtime IS NOT NULL
                THEN DATETIME_DIFF(LEAST(pe.endtime, c.obs_endtime), GREATEST(pe.starttime, c.icu_intime), MINUTE) / 60.0
                ELSE NULL
            END
        ) AS procedureevents_duration_hours_max,
        COUNT(DISTINCT pe.ordercategoryname) AS procedureevents_unique_order_categories
    FROM cohort c
    INNER JOIN `{{ icu }}.procedureevents` pe
        ON c.stay_id = pe.stay_id
       AND pe.starttime < c.obs_endtime
       AND COALESCE(pe.endtime, pe.starttime) >= c.icu_intime
    GROUP BY c.stay_id
)

SELECT
    c.stay_id,
    input_features.* EXCEPT(stay_id),
    output_features.* EXCEPT(stay_id),
    procedure_features.* EXCEPT(stay_id)
FROM cohort c
LEFT JOIN input_features USING(stay_id)
LEFT JOIN output_features USING(stay_id)
LEFT JOIN procedure_features USING(stay_id)
