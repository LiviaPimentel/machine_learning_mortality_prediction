-- Column inventory of the MIMIC-IV hosp, icu and derived datasets.
SELECT 'hosp' AS module, table_name, column_name, data_type
FROM `{{ hosp }}.INFORMATION_SCHEMA.COLUMNS`

UNION ALL

SELECT 'icu' AS module, table_name, column_name, data_type
FROM `{{ icu }}.INFORMATION_SCHEMA.COLUMNS`

UNION ALL

SELECT 'derived' AS module, table_name, column_name, data_type
FROM `{{ derived }}.INFORMATION_SCHEMA.COLUMNS`

ORDER BY module, table_name, column_name
