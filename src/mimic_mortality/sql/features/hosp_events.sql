-- Hospital-wide EHR events in the observation window: prescriptions, eMAR, microbiology, POE.
WITH cohort AS (
    SELECT
        stay_id,
        subject_id,
        hadm_id,
        icu_intime,
        DATETIME_ADD(icu_intime, INTERVAL {{ obs_hours }} HOUR) AS obs_endtime
    FROM {{ cohort_table }}
),

prescription_features AS (
    SELECT
        c.stay_id,
        COUNT(*) AS prescriptions_n,
        COUNT(DISTINCT p.drug) AS prescriptions_unique_drugs,
        COUNT(DISTINCT p.route) AS prescriptions_unique_routes,
        COUNT(DISTINCT p.drug_type) AS prescriptions_unique_drug_types
    FROM cohort c
    INNER JOIN `{{ hosp }}.prescriptions` p
        ON c.subject_id = p.subject_id
       AND c.hadm_id = p.hadm_id
       AND p.starttime < c.obs_endtime
       AND COALESCE(p.stoptime, p.starttime) >= c.icu_intime
    GROUP BY c.stay_id
),

emar_features AS (
    SELECT
        c.stay_id,
        COUNT(*) AS emar_n,
        COUNT(DISTINCT e.medication) AS emar_unique_medications,
        COUNTIF(LOWER(e.event_txt) LIKE '%administered%') AS emar_administered_n
    FROM cohort c
    INNER JOIN `{{ hosp }}.emar` e
        ON c.subject_id = e.subject_id
       AND c.hadm_id = e.hadm_id
       AND e.charttime >= c.icu_intime
       AND e.charttime < c.obs_endtime
    GROUP BY c.stay_id
),

micro_features AS (
    SELECT
        c.stay_id,
        COUNT(*) AS microbiology_n,
        COUNT(DISTINCT m.spec_type_desc) AS microbiology_unique_specimens,
        COUNT(DISTINCT m.test_name) AS microbiology_unique_tests,
        COUNT(DISTINCT m.org_name) AS microbiology_unique_organisms,
        COUNTIF(m.org_name IS NOT NULL) AS microbiology_positive_organism_n,
        COUNTIF(m.interpretation IS NOT NULL) AS microbiology_interpretation_n
    FROM cohort c
    INNER JOIN `{{ hosp }}.microbiologyevents` m
        ON c.subject_id = m.subject_id
       AND c.hadm_id = m.hadm_id
       AND m.charttime >= c.icu_intime
       AND m.charttime < c.obs_endtime
    GROUP BY c.stay_id
),

poe_features AS (
    SELECT
        c.stay_id,
        COUNT(*) AS poe_n,
        COUNT(DISTINCT poe.order_type) AS poe_unique_order_types,
        COUNT(DISTINCT poe.order_subtype) AS poe_unique_order_subtypes
    FROM cohort c
    INNER JOIN `{{ hosp }}.poe` poe
        ON c.subject_id = poe.subject_id
       AND c.hadm_id = poe.hadm_id
       AND poe.ordertime >= c.icu_intime
       AND poe.ordertime < c.obs_endtime
    GROUP BY c.stay_id
)

SELECT
    c.stay_id,
    prescription_features.* EXCEPT(stay_id),
    emar_features.* EXCEPT(stay_id),
    micro_features.* EXCEPT(stay_id),
    poe_features.* EXCEPT(stay_id)
FROM cohort c
LEFT JOIN prescription_features USING(stay_id)
LEFT JOIN emar_features USING(stay_id)
LEFT JOIN micro_features USING(stay_id)
LEFT JOIN poe_features USING(stay_id)
