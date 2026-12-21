-- How many raw measurements of one column fall outside its plausible range.
-- Parameters: dataset, table_name, var, lo, hi.
        SELECT
            COUNT(*) AS n_total,
            COUNTIF(SAFE_CAST({{ var }} AS FLOAT64) IS NOT NULL
                    AND NOT (SAFE_CAST({{ var }} AS FLOAT64) BETWEEN {{ lo }} AND {{ hi }})) AS n_out_of_range
        FROM `{{ dataset }}.{{ table_name }}`
        WHERE {{ var }} IS NOT NULL
