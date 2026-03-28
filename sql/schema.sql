-- Enable TimescaleDB
CREATE EXTENSION IF NOT EXISTS timescaledb;

-- Core table for time-series metrics
CREATE TABLE IF NOT EXISTS metrics (
	time timestamptz NOT NULL,
	device_id text NOT NULL,
	metric_value double precision NOT NULL,
	metadata jsonb NULL DEFAULT '{}'::jsonb
);

-- Optional reference table to demonstrate joins
CREATE TABLE IF NOT EXISTS devices (
	device_id text PRIMARY KEY,
	location text,
	model text,
	created_at timestamptz NOT NULL DEFAULT now()
);

-- Create hypertable
SELECT create_hypertable('metrics', 'time', if_not_exists => TRUE, migrate_data => TRUE);

-- Indexing strategies
-- Optimize lookups by device and recency
CREATE INDEX IF NOT EXISTS idx_metrics_device_time_desc ON metrics (device_id, time DESC);
-- Optimize time range scans
CREATE INDEX IF NOT EXISTS idx_metrics_time ON metrics (time DESC);
-- GIN index for JSONB metadata queries (optional)
CREATE INDEX IF NOT EXISTS idx_metrics_metadata_gin ON metrics USING GIN (metadata);

-- Compression: segment by device, order by time
ALTER TABLE metrics SET (timescaledb.compress, timescaledb.compress_segmentby = 'device_id', timescaledb.compress_orderby = 'time DESC');
-- Add compression policy (compress chunks older than 7 days)
SELECT add_compression_policy('metrics', INTERVAL '7 days', if_not_exists => TRUE);

-- Retention policy: drop data older than 90 days
SELECT add_retention_policy('metrics', INTERVAL '90 days', if_not_exists => TRUE);

-- Continuous aggregate for 1-minute buckets
CREATE MATERIALIZED VIEW IF NOT EXISTS metrics_1m
WITH (timescaledb.continuous) AS
SELECT
	time_bucket(INTERVAL '1 minute', time) AS bucket,
	device_id,
	avg(metric_value) AS avg_value,
	min(metric_value) AS min_value,
	max(metric_value) AS max_value,
	count(*) AS num_points
FROM metrics
GROUP BY bucket, device_id;

-- Refresh policy for continuous aggregate: refresh every 1 minute, lookback 2 hours
SELECT add_continuous_aggregate_policy('metrics_1m',
		start_offset => INTERVAL '2 hours',
		end_offset => INTERVAL '1 minute',
		schedule_interval => INTERVAL '1 minute',
		if_not_exists => TRUE);

-- Moving average over the 1m CAGG (plain view; window functions are not valid in continuous aggregates).
CREATE OR REPLACE VIEW metrics_1m_with_ma AS
SELECT
	bucket,
	device_id,
	avg_value,
	min_value,
	max_value,
	num_points,
	avg(avg_value) OVER (PARTITION BY device_id ORDER BY bucket ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS moving_avg_5
FROM metrics_1m;

-- Join demonstration view with devices
CREATE OR REPLACE VIEW device_metrics_1m AS
SELECT m.bucket, m.device_id, d.location, d.model, m.avg_value, m.min_value, m.max_value, m.num_points
FROM metrics_1m m
LEFT JOIN devices d ON d.device_id = m.device_id;

