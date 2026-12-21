-- Full catalog: cohort metadata and labels + every feature block, including severity scores and
-- post-hoc coded fields (prefixed posthoc_). Used for audit, EDA and survival analysis; the
-- prediction-safe tables are derived from it.
-- Parameters: cohort_table, feature_tables (list of {name, ref}).
SELECT
    c.*,
{% for t in feature_tables %}
    {{ t.name }}.* EXCEPT(stay_id){{ "," if not loop.last }}
{% endfor %}
FROM {{ cohort_table }} c
{% for t in feature_tables %}
LEFT JOIN {{ t.ref }} AS {{ t.name }} USING(stay_id)
{% endfor %}
