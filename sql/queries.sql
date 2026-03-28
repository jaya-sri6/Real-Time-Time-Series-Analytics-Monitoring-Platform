-- Advanced SQL examples for TimescaleDB

-- 1) CTE + time_bucket aggregation with filter by device_id
WITH base AS (
	SELECT time_bucket(INTERVAL '5 minutes', time) AS bucket,
	       device_id,
	       avg(metric_value) AS avg_value,
	       count(*) AS n
	FROM metrics
	WHERE time >= now() - INTERVAL '1 day'
	GROUP BY bucket, device_id
)
SELECT * FROM base ORDER BY bucket DESC LIMIT 100;

-- 2) Window function: Moving average of 5 buckets on the fly
WITH five_min AS (
	SELECT time_bucket(INTERVAL '1 minute', time) AS bucket,
	       device_id,
	       avg(metric_value) AS avg_value
	FROM metrics
	WHERE time >= now() - INTERVAL '1 hour'
	GROUP BY bucket, device_id
),
with_ma AS (
	SELECT bucket,
	       device_id,
	       avg_value,
	       avg(avg_value) OVER (PARTITION BY device_id ORDER BY bucket
	                            ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS moving_avg_5
	FROM five_min
)
SELECT * FROM with_ma ORDER BY bucket DESC LIMIT 200;

-- 3) Join with reference table
SELECT m.bucket, m.device_id, d.location, d.model, m.avg_value
FROM metrics_1m m
LEFT JOIN devices d ON d.device_id = m.device_id
WHERE m.bucket >= now() - INTERVAL '12 hours'
ORDER BY m.bucket DESC
LIMIT 1000;

-- 4) Using continuous aggregates for faster queries
-- Before (raw):
EXPLAIN ANALYZE
SELECT time_bucket('1 minute', time) AS bucket, device_id, avg(metric_value)
FROM metrics
WHERE time >= now() - INTERVAL '2 hours'
GROUP BY bucket, device_id;

-- After (CAGG):
EXPLAIN ANALYZE
SELECT bucket, device_id, avg_value
FROM metrics_1m
WHERE bucket >= now() - INTERVAL '2 hours';

-- 5) Demonstrate index usage
EXPLAIN ANALYZE
SELECT *
FROM metrics
WHERE device_id = 'device-42'
  AND time >= now() - INTERVAL '1 day'
ORDER BY time DESC
LIMIT 1000;

