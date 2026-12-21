-- Vasoactive agents in the observation window: one block per drug (derived tables) plus
-- norepinephrine-equivalent dose.
-- Amounts of infusions crossing the window edges are prorated to the time inside the window.
-- Parameters: derived, obs_hours, cohort_table, vaso_tables (list of derived table names).
WITH cohort AS (
    SELECT
        stay_id,
        icu_intime,
        DATETIME_ADD(icu_intime, INTERVAL {{ obs_hours }} HOUR) AS obs_endtime
    FROM {{ cohort_table }}
),

{% for vt in vaso_tables %}
    {{ vt }}_features AS (
        SELECT
            c.stay_id,
            COUNT(*) AS {{ vt }}_episode_n,
            AVG(SAFE_CAST(v.vaso_rate AS FLOAT64)) AS {{ vt }}_rate_mean,
            MAX(SAFE_CAST(v.vaso_rate AS FLOAT64)) AS {{ vt }}_rate_max,
            SUM(SAFE_CAST(v.vaso_amount AS FLOAT64) * IF(v.endtime IS NULL OR v.endtime <= v.starttime, 1.0,
                SAFE_DIVIDE(DATETIME_DIFF(LEAST(v.endtime, c.obs_endtime), GREATEST(v.starttime, c.icu_intime), MINUTE),
                            DATETIME_DIFF(v.endtime, v.starttime, MINUTE)))) AS {{ vt }}_amount_sum
        FROM cohort c
        INNER JOIN `{{ derived }}.{{ vt }}` v
            ON c.stay_id = v.stay_id
           AND v.starttime < c.obs_endtime
           AND COALESCE(v.endtime, v.starttime) >= c.icu_intime
        GROUP BY c.stay_id
    ){{ "," if not loop.last }}
{% endfor %},

norepi_equiv_features AS (
    SELECT
        c.stay_id,
        COUNT(*) AS norepinephrine_equivalent_episode_n,
        AVG(SAFE_CAST(n.norepinephrine_equivalent_dose AS FLOAT64)) AS norepinephrine_equivalent_dose_mean,
        MAX(SAFE_CAST(n.norepinephrine_equivalent_dose AS FLOAT64)) AS norepinephrine_equivalent_dose_max
    FROM cohort c
    INNER JOIN `{{ derived }}.norepinephrine_equivalent_dose` n
        ON c.stay_id = n.stay_id
       AND n.starttime < c.obs_endtime
       AND COALESCE(n.endtime, n.starttime) >= c.icu_intime
    GROUP BY c.stay_id
)

SELECT
    c.stay_id,
{% for vt in vaso_tables %}
    {{ vt }}_features.* EXCEPT(stay_id),
{% endfor %}
    norepi_equiv_features.* EXCEPT(stay_id)
FROM cohort c
{% for vt in vaso_tables %}
LEFT JOIN {{ vt }}_features USING(stay_id)
{% endfor %}
LEFT JOIN norepi_equiv_features USING(stay_id)
