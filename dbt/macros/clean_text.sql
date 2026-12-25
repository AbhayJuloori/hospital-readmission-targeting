{% macro clean_text(col) -%}
    case when {{ col }} in ('?', 'None', '') then null else {{ col }} end
{%- endmacro %}
