-- Exploration: most frequent lab items in the observation window.
WITH cohort AS (
    SELECT
        subject_id,
        hadm_id,
        stay_id,
        icu_intime,
        DATETIME_ADD(icu_intime, INTERVAL {{ obs_hours }} HOUR) AS obs_endtime
    FROM {{ cohort_table }}
)

SELECT
    le.itemid,
    dl.label,
    dl.fluid,
    dl.category,
    COUNT(*) AS n_rows,
    COUNT(DISTINCT c.stay_id) AS n_stays,
    COUNTIF(le.valuenum IS NOT NULL) AS n_numeric_rows
FROM cohort c
INNER JOIN `{{ hosp }}.labevents` le
    ON c.subject_id = le.subject_id
   AND c.hadm_id = le.hadm_id
   AND le.charttime >= c.icu_intime
   AND le.charttime < c.obs_endtime
INNER JOIN `{{ hosp }}.d_labitems` dl
    ON le.itemid = dl.itemid
GROUP BY le.itemid, dl.label, dl.fluid, dl.category
ORDER BY n_stays DESC, n_rows DESC
LIMIT 200
