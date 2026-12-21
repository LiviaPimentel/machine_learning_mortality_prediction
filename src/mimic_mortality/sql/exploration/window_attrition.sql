-- Who is still eligible for a prediction made H hours after ICU admission, for several H.
-- Aggregated counts only. Adults, first ICU stay.
-- Parameters: hosp, icu, min_age, windows (list of hours).
WITH base AS (
    SELECT
        i.intime,
        a.deathtime,
        DATETIME_DIFF(i.outtime, i.intime, MINUTE) / 60.0 AS los_hours,
        p.anchor_age + EXTRACT(YEAR FROM a.admittime) - p.anchor_year AS admission_age,
        ROW_NUMBER() OVER (PARTITION BY i.subject_id ORDER BY i.intime) AS stay_seq
    FROM `{{ icu }}.icustays` i
    INNER JOIN `{{ hosp }}.admissions` a ON i.subject_id = a.subject_id AND i.hadm_id = a.hadm_id
    INNER JOIN `{{ hosp }}.patients` p ON i.subject_id = p.subject_id
),
flagged AS (
    SELECT
        window_hours,
        deathtime IS NOT NULL AS died_in_hospital,
        COALESCE(deathtime < DATETIME_ADD(intime, INTERVAL window_hours HOUR), FALSE) AS died_before,
        COALESCE(los_hours < window_hours, FALSE) AS left_icu_before
    FROM base
    CROSS JOIN UNNEST([{{ windows | join(', ') }}]) AS window_hours
    WHERE admission_age >= {{ min_age }} AND stay_seq = 1
)
SELECT
    window_hours,
    COUNT(*) AS n_first_stays,
    COUNTIF(NOT died_before AND NOT left_icu_before) AS n_eligible,
    COUNTIF(NOT died_before AND NOT left_icu_before AND died_in_hospital) AS deaths_eligible,
    COUNTIF(died_before) AS excluded_died_before_window,
    COUNTIF(NOT died_before AND left_icu_before) AS excluded_left_icu_alive_before_window,
    COUNTIF(died_in_hospital) AS deaths_total
FROM flagged
GROUP BY window_hours
ORDER BY window_hours
