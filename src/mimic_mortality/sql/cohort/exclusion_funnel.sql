-- Cohort exclusion funnel: ICU stays remaining after each inclusion criterion, in order.
-- Parameters: hosp, icu, min_age, los_threshold (-1 when no minimum ICU LOS is applied),
-- death_landmark (hours; none when early deaths are not excluded).
WITH base AS (
    SELECT
        i.stay_id,
        i.subject_id,
        p.anchor_age + EXTRACT(YEAR FROM a.admittime) - p.anchor_year AS admission_age,
        ROW_NUMBER() OVER (PARTITION BY i.subject_id ORDER BY i.intime) AS patient_icu_stay_seq,
        DATETIME_DIFF(i.outtime, i.intime, MINUTE) / 60.0 AS icu_los_hours,
        i.intime AS icu_intime,
        a.deathtime
    FROM `{{ icu }}.icustays` i
    INNER JOIN `{{ hosp }}.admissions` a ON i.subject_id = a.subject_id AND i.hadm_id = a.hadm_id
    INNER JOIN `{{ hosp }}.patients` p ON i.subject_id = p.subject_id
)
SELECT
    COUNT(*) AS all_icu_stays,
    COUNTIF(admission_age >= {{ min_age }}) AS after_age_filter,
    COUNTIF(admission_age >= {{ min_age }} AND patient_icu_stay_seq = 1) AS after_first_stay_filter,
    COUNTIF(
        admission_age >= {{ min_age }}
        AND patient_icu_stay_seq = 1
        AND icu_los_hours >= {{ los_threshold }}
    ) AS after_min_los_filter,
    COUNTIF(
        admission_age >= {{ min_age }}
        AND patient_icu_stay_seq = 1
        AND icu_los_hours >= {{ los_threshold }}
{% if death_landmark %}
        AND (deathtime IS NULL OR deathtime >= DATETIME_ADD(icu_intime, INTERVAL {{ death_landmark }} HOUR))
{% endif %}
    ) AS after_death_before_landmark_filter
FROM base
