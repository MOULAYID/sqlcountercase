SELECT COUNT({{ '*' if var('count_nulls', true) else 'value' }})
FROM observations
