-- Prediction-safe table: identifiers + main label + an explicit list of columns known at the
-- prediction time. The column list is built in Python (mimic_mortality.catalog) from the full
-- catalog's schema, so excluded groups are documented in one place.
-- Parameters: source_table, main_label, columns (list of column names, identifiers first).
    SELECT
{% for col in columns %}
        `{{ col }}`{{ "," if not loop.last }}
{% endfor %}
    FROM {{ source_table }}
    WHERE {{ main_label }} IS NOT NULL
