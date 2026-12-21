-- Post-hoc coded features (Charlson, ICD diagnoses/procedures, DRG).
-- Finalized after discharge: NOT valid predictors for a first-24h model. Audit/reference only.
WITH cohort AS (
    SELECT
        stay_id,
        subject_id,
        hadm_id
    FROM {{ cohort_table }}
),

charlson AS (
    SELECT
        subject_id,
        hadm_id,
        age_score AS posthoc_charlson_age_score,
        myocardial_infarct AS posthoc_charlson_myocardial_infarct,
        congestive_heart_failure AS posthoc_charlson_congestive_heart_failure,
        peripheral_vascular_disease AS posthoc_charlson_peripheral_vascular_disease,
        cerebrovascular_disease AS posthoc_charlson_cerebrovascular_disease,
        dementia AS posthoc_charlson_dementia,
        chronic_pulmonary_disease AS posthoc_charlson_chronic_pulmonary_disease,
        rheumatic_disease AS posthoc_charlson_rheumatic_disease,
        peptic_ulcer_disease AS posthoc_charlson_peptic_ulcer_disease,
        mild_liver_disease AS posthoc_charlson_mild_liver_disease,
        diabetes_without_cc AS posthoc_charlson_diabetes_without_cc,
        diabetes_with_cc AS posthoc_charlson_diabetes_with_cc,
        paraplegia AS posthoc_charlson_paraplegia,
        renal_disease AS posthoc_charlson_renal_disease,
        malignant_cancer AS posthoc_charlson_malignant_cancer,
        severe_liver_disease AS posthoc_charlson_severe_liver_disease,
        metastatic_solid_tumor AS posthoc_charlson_metastatic_solid_tumor,
        aids AS posthoc_charlson_aids,
        charlson_comorbidity_index AS posthoc_charlson_comorbidity_index
    FROM `{{ derived }}.charlson`
),

dx AS (
    SELECT
        subject_id,
        hadm_id,
        COUNT(*) AS posthoc_diagnoses_n,
        COUNT(DISTINCT icd_code) AS posthoc_diagnoses_unique_icd_n,
        COUNTIF(icd_version = 9) AS posthoc_diagnoses_icd9_n,
        COUNTIF(icd_version = 10) AS posthoc_diagnoses_icd10_n
    FROM `{{ hosp }}.diagnoses_icd`
    GROUP BY subject_id, hadm_id
),

proc AS (
    SELECT
        subject_id,
        hadm_id,
        COUNT(*) AS posthoc_procedures_icd_n,
        COUNT(DISTINCT icd_code) AS posthoc_procedures_unique_icd_n,
        COUNTIF(icd_version = 9) AS posthoc_procedures_icd9_n,
        COUNTIF(icd_version = 10) AS posthoc_procedures_icd10_n
    FROM `{{ hosp }}.procedures_icd`
    GROUP BY subject_id, hadm_id
),

drg AS (
    SELECT
        subject_id,
        hadm_id,
        COUNT(*) AS posthoc_drg_n,
        COUNT(DISTINCT drg_code) AS posthoc_drg_unique_n,
        MAX(SAFE_CAST(drg_severity AS FLOAT64)) AS posthoc_drg_severity_max,
        MAX(SAFE_CAST(drg_mortality AS FLOAT64)) AS posthoc_drg_mortality_max
    FROM `{{ hosp }}.drgcodes`
    GROUP BY subject_id, hadm_id
)

SELECT
    c.stay_id,
    charlson.* EXCEPT(subject_id, hadm_id),
    dx.* EXCEPT(subject_id, hadm_id),
    proc.* EXCEPT(subject_id, hadm_id),
    drg.* EXCEPT(subject_id, hadm_id)
FROM cohort c
LEFT JOIN charlson
    ON c.subject_id = charlson.subject_id
   AND c.hadm_id = charlson.hadm_id
LEFT JOIN dx
    ON c.subject_id = dx.subject_id
   AND c.hadm_id = dx.hadm_id
LEFT JOIN proc
    ON c.subject_id = proc.subject_id
   AND c.hadm_id = proc.hadm_id
LEFT JOIN drg
    ON c.subject_id = drg.subject_id
   AND c.hadm_id = drg.hadm_id
