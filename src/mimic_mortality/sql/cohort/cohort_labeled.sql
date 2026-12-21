-- ICU cohort with mortality labels. One row per ICU stay (stay_id).
--
-- Labels:
--   label_hospital_mortality               admissions.deathtime is not null
--   label_icu_mortality                    deathtime within [icu_intime, icu_outtime]
--   label_30d_mortality_from_icu_intime    patients.dod within 30 days of ICU admission
--   label_1y_mortality_from_hosp_discharge patients.dod within 365 days of hospital discharge
--
-- Parameters: hosp, icu, obs_hours, filters (list of SQL predicates, built from the config by
-- mimic_mortality.cohort.cohort_filters).
--
-- deathtime, dod, dischtime and hospital_expire_flag are kept for label construction and audit;
-- they are never used as predictors.
WITH base AS (
    SELECT
        i.subject_id,
        i.hadm_id,
        i.stay_id,

        i.first_careunit,
        i.last_careunit,
        i.intime AS icu_intime,
        i.outtime AS icu_outtime,
        i.los AS los_icu,
        DATETIME_DIFF(i.outtime, i.intime, HOUR) AS icu_los_hours,

        a.admittime,
        a.dischtime,
        a.deathtime,
        a.admission_type,
        a.admission_location,
        a.discharge_location,
        a.insurance,
        a.language,
        a.marital_status,
        a.race,
        a.edregtime,
        a.edouttime,
        a.hospital_expire_flag,

        p.gender,
        p.anchor_age,
        p.anchor_year,
        p.anchor_year_group,
        p.dod,

        -- Approximate age at admission using the MIMIC-IV anchor year system.
        p.anchor_age + EXTRACT(YEAR FROM a.admittime) - p.anchor_year AS admission_age,

        ROW_NUMBER() OVER (
            PARTITION BY i.subject_id
            ORDER BY i.intime
        ) AS patient_icu_stay_seq,

        ROW_NUMBER() OVER (
            PARTITION BY i.hadm_id
            ORDER BY i.intime
        ) AS hospital_icu_stay_seq,

        DATETIME_DIFF(i.intime, a.admittime, HOUR) AS hours_from_hosp_admit_to_icu,

        CASE
            WHEN a.edregtime IS NOT NULL AND a.edouttime IS NOT NULL
            THEN DATETIME_DIFF(a.edouttime, a.edregtime, HOUR)
            ELSE NULL
        END AS ed_los_hours

    FROM `{{ icu }}.icustays` i
    INNER JOIN `{{ hosp }}.admissions` a
        ON i.subject_id = a.subject_id
       AND i.hadm_id = a.hadm_id
    INNER JOIN `{{ hosp }}.patients` p
        ON i.subject_id = p.subject_id
),

labeled AS (
    SELECT
        *,
        CASE
            WHEN deathtime IS NOT NULL THEN 1
            ELSE 0
        END AS label_hospital_mortality,

        CASE
            WHEN deathtime IS NOT NULL
             AND deathtime >= icu_intime
             AND deathtime <= icu_outtime
            THEN 1
            ELSE 0
        END AS label_icu_mortality,

        CASE
            WHEN dod IS NOT NULL
             AND DATE_DIFF(dod, DATE(icu_intime), DAY) BETWEEN 0 AND 30
            THEN 1
            ELSE 0
        END AS label_30d_mortality_from_icu_intime,

        CASE
            WHEN dod IS NOT NULL
             AND DATE_DIFF(dod, DATE(dischtime), DAY) BETWEEN 0 AND 365
            THEN 1
            ELSE 0
        END AS label_1y_mortality_from_hosp_discharge,

        CASE
            WHEN DATETIME_DIFF(icu_outtime, icu_intime, HOUR) < {{ obs_hours }} THEN 1
            ELSE 0
        END AS stay_shorter_than_obs_window

    FROM base
)

SELECT *
FROM labeled
WHERE {{ filters | join(' AND ') }}
