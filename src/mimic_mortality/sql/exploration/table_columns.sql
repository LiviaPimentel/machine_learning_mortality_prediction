-- Columns and types of one table, in declaration order.
-- Parameters: dataset, table_name.
    SELECT
        column_name,
        data_type
    FROM `{{ dataset }}.INFORMATION_SCHEMA.COLUMNS`
    WHERE table_name = '{{ table_name }}'
    ORDER BY ordinal_position
