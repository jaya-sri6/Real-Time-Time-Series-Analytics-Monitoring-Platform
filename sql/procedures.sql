-- PL/pgSQL procedures for aggregation refresh and retention/cleanup

-- Force refresh of continuous aggregates for a given window
CREATE OR REPLACE PROCEDURE refresh_cagg_metrics_1m(p_start timestamptz, p_end timestamptz)
LANGUAGE plpgsql
AS $$
BEGIN
	PERFORM refresh_continuous_aggregate('metrics_1m', p_start, p_end);
	-- metrics_1m_with_ma is a view on metrics_1m; refreshes automatically when the CAGG is refreshed.
END;
$$;

-- Cleanup old data beyond a given retention interval
CREATE OR REPLACE PROCEDURE cleanup_old_data(p_keep_interval interval DEFAULT interval '90 days')
LANGUAGE plpgsql
AS $$
DECLARE
	cutoff timestamptz;
BEGIN
	cutoff := now() - p_keep_interval;
	PERFORM drop_chunks(table_name => 'metrics', older_than => cutoff, cascade_to_materializations => TRUE);
END;
$$;

-- Example scheduled call (using pg_cron or external scheduler)
-- CALL refresh_cagg_metrics_1m(now() - interval '2 hours', now());
-- CALL cleanup_old_data(interval '180 days');

