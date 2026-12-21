-- Model C catalog: cohort keys + label + every windowed feature table.
-- Parameters: main_label, cohort_table, feature_tables (list of {name, ref}).
SELECT
    c.stay_id, c.subject_id, c.hadm_id, c.{{ main_label }},
{% for t in feature_tables %}
    {{ t.name }}.* EXCEPT(stay_id){{ "," if not loop.last }}
{% endfor %}
FROM {{ cohort_table }} c
{% for t in feature_tables %}
LEFT JOIN {{ t.ref }} AS {{ t.name }} USING(stay_id)
{% endfor %}
WHERE c.{{ main_label }} IS NOT NULL
