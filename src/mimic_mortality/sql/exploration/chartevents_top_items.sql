-- Exploration: most frequent ICU charted items in the observation window.
-- Expensive on chartevents; keep the LIMIT modest.
WITH cohort AS (
    SELECT
        stay_id,
        icu_intime,
        DATETIME_ADD(icu_intime, INTERVAL {{ obs_hours }} HOUR) AS obs_endtime
    FROM {{ cohort_table }}
)

SELECT
    ce.itemid,
    di.label,
    di.category,
    di.unitname,
    COUNT(*) AS n_rows,
    COUNT(DISTINCT ce.stay_id) AS n_stays,
    COUNTIF(ce.valuenum IS NOT NULL) AS n_numeric_rows
FROM cohort c
INNER JOIN `{{ icu }}.chartevents` ce
    ON c.stay_id = ce.stay_id
   AND ce.charttime >= c.icu_intime
   AND ce.charttime < c.obs_endtime
INNER JOIN `{{ icu }}.d_items` di
    ON ce.itemid = di.itemid
GROUP BY ce.itemid, di.label, di.category, di.unitname
ORDER BY n_stays DESC, n_rows DESC
LIMIT 200
