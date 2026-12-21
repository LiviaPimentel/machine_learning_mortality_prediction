-- QC: our deathtime-based hospital mortality label vs. the raw hospital_expire_flag.
-- A small mismatch is a known MIMIC-IV quirk; report it in the methods.
-- Parameters: cohort_table.
SELECT
    label_hospital_mortality,
    hospital_expire_flag,
    COUNT(*) AS n
FROM {{ cohort_table }}
GROUP BY label_hospital_mortality, hospital_expire_flag
ORDER BY label_hospital_mortality, hospital_expire_flag
