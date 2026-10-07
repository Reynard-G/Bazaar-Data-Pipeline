{#
    gold_product_patterns relabelled from UTC to a time zone (design doc 3.3.12). A week is 168
    hour cells, and a zone with a whole-hour offset maps each UTC cell to exactly one local
    cell, at the zone's offset now: around a daylight-saving change, observations from before
    it sit one hour off until they leave the window. A zone with a half-hour offset returns no
    rows rather than a cell an hour off.
#}
{{ config(materialized='table_function', arguments='time_zone STRING') }}
{%- set weekdays = ['MON', 'TUE', 'WED', 'THU', 'FRI', 'SAT', 'SUN'] %}

WITH zone AS (
  SELECT
    TIMESTAMP_DIFF(
      -- Grafana's ${__timezone} says 'utc', which BigQuery rejects.
      TIMESTAMP(DATETIME(CURRENT_TIMESTAMP(), IF(LOWER({{ pattern_time_zone() }}) = 'utc', 'UTC', {{ pattern_time_zone() }}))),
      CURRENT_TIMESTAMP(),
      MINUTE
    ) AS offset_minutes
),

shifted AS (
  SELECT
    patterns.*,
    DIV(zone.offset_minutes, 60) AS offset_hours,
    -- MOD keeps its first argument's sign, so a week is added before it.
    MOD(
      CASE patterns.day_group
        {%- for weekday in weekdays %}
        WHEN '{{ weekday }}' THEN {{ loop.index0 * 24 }}
        {%- endfor %}
      END + patterns.hour_of_day + DIV(zone.offset_minutes, 60) + 168,
      168
    ) AS local_week_hour
  FROM {{ ref('gold_product_patterns') }} AS patterns
  CROSS JOIN zone
  WHERE MOD(zone.offset_minutes, 60) = 0
)

SELECT
  * EXCEPT (offset_hours, local_week_hour) REPLACE (
    IF(day_group = 'ALL', 'ALL', {{ tojson(weekdays) }}[OFFSET(DIV(local_week_hour, 24))]) AS day_group,
    IF(day_group = 'ALL', MOD(hour_of_day + offset_hours + 24, 24), MOD(local_week_hour, 24)) AS hour_of_day
  )
FROM shifted
