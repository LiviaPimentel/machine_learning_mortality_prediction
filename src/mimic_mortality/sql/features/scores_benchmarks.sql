-- Severity scores (SOFA, SAPS II, OASIS, APS III, LODS, SIRS, Sepsis-3).
-- REFERENCE ARM ONLY: *_prob columns are calibrated mortality probabilities and are excluded
-- from the A/B/C feature-engineering experiments.
WITH cohort AS (
    SELECT stay_id, subject_id, hadm_id
    FROM {{ cohort_table }}
),

first_day_sofa AS (
    SELECT
        stay_id,
        sofa AS score_first_day_sofa,
        respiration AS score_sofa_respiration,
        coagulation AS score_sofa_coagulation,
        liver AS score_sofa_liver,
        cardiovascular AS score_sofa_cardiovascular,
        cns AS score_sofa_cns,
        renal AS score_sofa_renal
    FROM `{{ derived }}.first_day_sofa`
),

sapsii AS (
    SELECT
        stay_id,
        sapsii AS score_sapsii,
        sapsii_prob AS score_sapsii_prob
    FROM `{{ derived }}.sapsii`
),

oasis AS (
    SELECT
        stay_id,
        oasis AS score_oasis,
        oasis_prob AS score_oasis_prob
    FROM `{{ derived }}.oasis`
),

apsiii AS (
    SELECT
        stay_id,
        apsiii AS score_apsiii,
        apsiii_prob AS score_apsiii_prob
    FROM `{{ derived }}.apsiii`
),

lods AS (
    SELECT
        stay_id,
        lods AS score_lods
    FROM `{{ derived }}.lods`
),

sirs AS (
    SELECT
        stay_id,
        sirs AS score_sirs
    FROM `{{ derived }}.sirs`
),

sepsis3 AS (
    SELECT
        stay_id,
        sofa_score AS score_sepsis3_sofa,
        CASE WHEN sepsis3 THEN 1 ELSE 0 END AS sepsis3_flag
    FROM `{{ derived }}.sepsis3`
)

SELECT
    c.stay_id,
    first_day_sofa.* EXCEPT(stay_id),
    sapsii.* EXCEPT(stay_id),
    oasis.* EXCEPT(stay_id),
    apsiii.* EXCEPT(stay_id),
    lods.* EXCEPT(stay_id),
    sirs.* EXCEPT(stay_id),
    sepsis3.* EXCEPT(stay_id)
FROM cohort c
LEFT JOIN first_day_sofa USING(stay_id)
LEFT JOIN sapsii USING(stay_id)
LEFT JOIN oasis USING(stay_id)
LEFT JOIN apsiii USING(stay_id)
LEFT JOIN lods USING(stay_id)
LEFT JOIN sirs USING(stay_id)
LEFT JOIN sepsis3 USING(stay_id)
