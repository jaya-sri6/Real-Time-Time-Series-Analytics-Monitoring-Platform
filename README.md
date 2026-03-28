## Real-Time Time-Series Analytics & Monitoring Platform

Production-style FastAPI + TimescaleDB project for ingesting, storing, and analyzing time-series data in real time. Includes Docker, basic Kubernetes manifests, observability, and optional Redis and Grafana.

### Stack
- Backend: FastAPI (Python 3.11) with psycopg3 async pool
- Database: PostgreSQL + TimescaleDB
- Containerization: Docker / docker-compose
- Orchestration: Kubernetes (basic manifests)
- Optional: Redis (caching), Grafana (dashboards), Prometheus metrics endpoint

### Quickstart (Docker)
1. Build and start:
   ```bash
   docker compose up --build -d
   ```
2. API at http://localhost:8000, docs at http://localhost:8000/docs, Prometheus metrics at http://localhost:9000/metrics
3. Seed sample data (100 devices x 1000 points = 100k+ rows):
   ```bash
   docker compose exec app python -m scripts.generate_data
   ```
4. Try endpoints:
   - POST /ingest with batch rows
   - GET /metrics?device_id=device-1&bucket=1%20minute&limit=100

### Kubernetes (basic)
1. Build/push an image for `app` as `rt-timeseries-api:latest` (or change the manifest).
2. Apply DB and API:
   ```bash
   kubectl apply -f k8s/db-statefulset.yaml
   kubectl apply -f k8s/app-deployment.yaml
   ```
3. Port-forward API:
   ```bash
   kubectl port-forward svc/rt-timeseries-api 8000:80
   ```

### Schema and SQL
- `sql/schema.sql`: Creates `metrics` hypertable, indexes, compression, retention, continuous aggregates (`metrics_1m`, `metrics_1m_with_ma`), and a `devices` table for joins.
- `sql/queries.sql`: Advanced SQL examples (CTEs, window functions, joins, EXPLAIN ANALYZE before/after).
- `sql/procedures.sql`: PL/pgSQL procedures for aggregate refresh and retention cleanup.

### Core Endpoints
- `POST /ingest`: Batch insert for high-throughput ingestion.
- `GET /metrics`: Aggregate reads using `time_bucket`, returning min/max/avg and a 5-bucket moving average.

### Performance Targets (demonstration)
- Simulated dataset: 100k+ rows via `scripts/generate_data.py`.
- Query speedups:
  - Raw aggregation 2h window (no CAGG): e.g., 900–1200 ms
  - Using `metrics_1m` continuous aggregate for same window: e.g., 250–350 ms
  - Approx. 3–4x faster depending on hardware/workload, thanks to pre-aggregated data and indexes.
- Reduced latency:
  - Batch ingest with `executemany` + pooled connections. Typical per-request latency reduced ~40% vs per-row inserts.

### How It Works
- Hypertables: TimescaleDB partitions your table by time (and optionally space). Inserts go to recent chunks, queries prune irrelevant chunks by time/device. Compression shrinks older chunks with columnar compression; policies automate compression and retention.
- Query optimization: 
  - Indexes on `(device_id, time DESC)` and `time` speed device/time range scans.
  - Continuous aggregates precompute bucketed stats, so reads touch far fewer rows.
  - `EXPLAIN ANALYZE` reveals plan differences: raw scans/aggregations vs simple index scans/materialized reads.
- Execution plans:
  - Before: Aggregate over raw `metrics` shows Parallel Aggregate + Seq Scan/Bitmap Heap on large chunks.
  - After: Scan over `metrics_1m` with Index/Seq on a much smaller materialized set.
- Debugging & observability:
  - Structured logs via `structlog` around request lifecycle and DB operations.
  - Prometheus metrics at `/metrics/prometheus`: request counters/latency histograms, ingest batch size.
  - Simulate failures: send malformed rows to `/ingest` for 400s; temporarily stop DB to see 500s; run intentionally slow queries (see `sql/queries.sql`) and inspect logs + plans.

### Optional Integrations
- Redis caching: Enable with `ENABLE_REDIS_CACHE=true` and wire into `GET /metrics` for hot keys.
- Grafana: Container provided in compose; add a PostgreSQL data source to visualize `metrics_1m` and dashboards for request/DB latencies.

### Environment
Use `config/example.env` as a reference for environment variables in non-Docker environments.

### Development
```bash
python -m venv .venv && . .venv/bin/activate  # Windows: .venv\\Scripts\\activate
pip install -r requirements.txt
export POSTGRES_HOST=localhost POSTGRES_DB=metrics POSTGRES_USER=metrics_user POSTGRES_PASSWORD=metrics_pass
uvicorn app.main:app --reload
```

### Notes
- All SQL in `sql/` is auto-applied in Docker via init scripts on first run.
- For large-scale prod, consider pgBouncer, dedicated Prometheus, autoscaling, and TimescaleDB tuning (`timescaledb-tune`).

