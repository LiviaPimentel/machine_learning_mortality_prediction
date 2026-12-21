-- Respiratory support in the observation window: ventilation status, ventilator settings,
-- oxygen delivery (derived tables).
WITH cohort AS (
    SELECT
        stay_id,
        subject_id,
        hadm_id,
        icu_intime,
        DATETIME_ADD(icu_intime, INTERVAL {{ obs_hours }} HOUR) AS obs_endtime
    FROM {{ cohort_table }}
),

ventilation_features AS (
    SELECT
        c.stay_id,
        COUNT(*) AS ventilation_episode_n,
        COUNTIF(LOWER(v.ventilation_status) LIKE '%invasive%') AS invasive_ventilation_episode_n,
        COUNTIF(LOWER(v.ventilation_status) LIKE '%non%') AS noninvasive_ventilation_episode_n,
        COUNT(DISTINCT v.ventilation_status) AS ventilation_status_unique_n
    FROM cohort c
    INNER JOIN `{{ derived }}.ventilation` v
        ON c.stay_id = v.stay_id
       AND v.starttime < c.obs_endtime
       AND COALESCE(v.endtime, v.starttime) >= c.icu_intime
    GROUP BY c.stay_id
),

ventilator_setting_features AS (
    SELECT
        c.stay_id,
        COUNT(*) AS ventilator_setting_n,
        AVG(SAFE_CAST(vs.fio2 AS FLOAT64)) AS ventilator_fio2_mean,
        MAX(SAFE_CAST(vs.fio2 AS FLOAT64)) AS ventilator_fio2_max,
        AVG(SAFE_CAST(vs.peep AS FLOAT64)) AS ventilator_peep_mean,
        MAX(SAFE_CAST(vs.peep AS FLOAT64)) AS ventilator_peep_max,
        AVG(SAFE_CAST(vs.tidal_volume_observed AS FLOAT64)) AS ventilator_tidal_volume_observed_mean,
        MAX(SAFE_CAST(vs.plateau_pressure AS FLOAT64)) AS ventilator_plateau_pressure_max,
        COUNT(DISTINCT vs.ventilator_mode) AS ventilator_mode_unique_n
    FROM cohort c
    INNER JOIN `{{ derived }}.ventilator_setting` vs
        ON c.subject_id = vs.subject_id
       AND c.stay_id = vs.stay_id
       AND vs.charttime >= c.icu_intime
       AND vs.charttime < c.obs_endtime
    GROUP BY c.stay_id
),

oxygen_delivery_features AS (
    SELECT
        c.stay_id,
        COUNT(*) AS oxygen_delivery_n,
        AVG(SAFE_CAST(o.o2_flow AS FLOAT64)) AS o2_flow_mean,
        MAX(SAFE_CAST(o.o2_flow AS FLOAT64)) AS o2_flow_max,
        COUNT(DISTINCT o.o2_delivery_device_1) AS o2_device_unique_n
    FROM cohort c
    INNER JOIN `{{ derived }}.oxygen_delivery` o
        ON c.subject_id = o.subject_id
       AND c.stay_id = o.stay_id
       AND o.charttime >= c.icu_intime
       AND o.charttime < c.obs_endtime
    GROUP BY c.stay_id
)

SELECT
    c.stay_id,
    ventilation_features.* EXCEPT(stay_id),
    ventilator_setting_features.* EXCEPT(stay_id),
    oxygen_delivery_features.* EXCEPT(stay_id)
FROM cohort c
LEFT JOIN ventilation_features USING(stay_id)
LEFT JOIN ventilator_setting_features USING(stay_id)
LEFT JOIN oxygen_delivery_features USING(stay_id)
