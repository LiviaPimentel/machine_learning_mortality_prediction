-- Kidney function in the observation window: urine output, renal replacement therapy,
-- KDIGO AKI stages.
WITH cohort AS (
    SELECT
        stay_id,
        subject_id,
        hadm_id,
        icu_intime,
        DATETIME_ADD(icu_intime, INTERVAL {{ obs_hours }} HOUR) AS obs_endtime
    FROM {{ cohort_table }}
),

urine_features AS (
    SELECT
        c.stay_id,
        COUNT(*) AS urine_output_n,
        SUM(SAFE_CAST(u.urineoutput AS FLOAT64)) AS urine_output_sum,
        AVG(SAFE_CAST(u.urineoutput AS FLOAT64)) AS urine_output_mean,
        MAX(SAFE_CAST(u.urineoutput AS FLOAT64)) AS urine_output_max
    FROM cohort c
    INNER JOIN `{{ derived }}.urine_output` u
        ON c.stay_id = u.stay_id
       AND u.charttime >= c.icu_intime
       AND u.charttime < c.obs_endtime
    GROUP BY c.stay_id
),

rrt_features AS (
    SELECT
        c.stay_id,
        COUNT(*) AS rrt_n,
        MAX(CASE WHEN r.dialysis_present = 1 THEN 1 ELSE 0 END) AS dialysis_present_any,
        MAX(CASE WHEN r.dialysis_active = 1 THEN 1 ELSE 0 END) AS dialysis_active_any,
        COUNT(DISTINCT r.dialysis_type) AS dialysis_type_unique_n
    FROM cohort c
    INNER JOIN `{{ derived }}.rrt` r
        ON c.stay_id = r.stay_id
       AND r.charttime >= c.icu_intime
       AND r.charttime < c.obs_endtime
    GROUP BY c.stay_id
),

kdigo_features AS (
    SELECT
        c.stay_id,
        COUNT(*) AS kdigo_n,
        MAX(SAFE_CAST(k.aki_stage AS FLOAT64)) AS aki_stage_max,
        AVG(SAFE_CAST(k.aki_stage AS FLOAT64)) AS aki_stage_mean,
        MAX(SAFE_CAST(k.aki_stage_creat AS FLOAT64)) AS aki_stage_creat_max,
        MAX(SAFE_CAST(k.aki_stage_uo AS FLOAT64)) AS aki_stage_uo_max,
        MAX(SAFE_CAST(k.aki_stage_crrt AS FLOAT64)) AS aki_stage_crrt_max
    FROM cohort c
    INNER JOIN `{{ derived }}.kdigo_stages` k
        ON c.subject_id = k.subject_id
       AND c.hadm_id = k.hadm_id
       AND c.stay_id = k.stay_id
       AND k.charttime >= c.icu_intime
       AND k.charttime < c.obs_endtime
    GROUP BY c.stay_id
)

SELECT
    c.stay_id,
    urine_features.* EXCEPT(stay_id),
    rrt_features.* EXCEPT(stay_id),
    kdigo_features.* EXCEPT(stay_id)
FROM cohort c
LEFT JOIN urine_features USING(stay_id)
LEFT JOIN rrt_features USING(stay_id)
LEFT JOIN kdigo_features USING(stay_id)
