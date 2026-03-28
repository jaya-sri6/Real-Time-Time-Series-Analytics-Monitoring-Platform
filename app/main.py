from contextlib import asynccontextmanager
import os
import time
from typing import Any, Dict, List, Optional

import orjson
import structlog
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from prometheus_client import Counter, Histogram, Gauge, make_asgi_app
from psycopg_pool import AsyncConnectionPool
import psycopg

# Logging setup
structlog.configure(
	processors=[
		structlog.processors.TimeStamper(fmt="iso"),
		structlog.processors.add_log_level,
		structlog.processors.JSONRenderer(),
	],
)
log = structlog.get_logger()


def get_env(name: str, default: Optional[str] = None) -> str:
	val = os.getenv(name, default)
	if val is None:
		raise RuntimeError(f"Missing required environment variable: {name}")
	return val


DB_DSN = (
	f"postgresql://{get_env('POSTGRES_USER', 'metrics_user')}:"
	f"{get_env('POSTGRES_PASSWORD', 'metrics_pass')}@"
	f"{get_env('POSTGRES_HOST', 'db')}:"
	f"{get_env('POSTGRES_PORT', '5432')}/"
	f"{get_env('POSTGRES_DB', 'metrics')}"
)
POOL_MIN = int(get_env("POSTGRES_POOL_MIN", "5"))
POOL_MAX = int(get_env("POSTGRES_POOL_MAX", "20"))

REQUEST_COUNTER = Counter("api_requests_total", "Total API requests", ["path", "method", "status"])
REQUEST_LATENCY = Histogram("api_request_latency_seconds", "API request latency", ["path", "method"])
INGEST_BATCH_SIZE = Gauge("api_ingest_batch_size", "Number of rows per ingest call")


pool: Optional[AsyncConnectionPool] = None


@asynccontextmanager
async def lifespan(_: FastAPI):
	global pool
	log.info("app_starting", phase="lifespan_start")
	pool = AsyncConnectionPool(
		conninfo=DB_DSN,
		min_size=POOL_MIN,
		max_size=POOL_MAX,
		open=False,
	)
	await pool.open()
	log.info("db_pool_opened", min_size=POOL_MIN, max_size=POOL_MAX)
	yield
	if pool:
		await pool.close()
		log.info("db_pool_closed")


app = FastAPI(title="Real-Time Time-Series Analytics & Monitoring Platform", version="1.0.0", lifespan=lifespan)
metrics_app = make_asgi_app()
app.mount("/metrics/prometheus", metrics_app)


def orjson_dumps(v: Any, *, default: Any) -> str:
	return orjson.dumps(v, default=default).decode()


@app.middleware("http")
async def metrics_and_logging(request: Request, call_next):
	start = time.perf_counter()
	try:
		response = await call_next(request)
		status_code = response.status_code
	except Exception as exc:  # noqa: BLE001
		status_code = 500
		log.error("request_failed", path=str(request.url), method=request.method, error=str(exc))
		raise
	finally:
		elapsed = time.perf_counter() - start
		REQUEST_COUNTER.labels(str(request.url.path), request.method, str(status_code)).inc()
		REQUEST_LATENCY.labels(str(request.url.path), request.method).observe(elapsed)
	return response


@app.get("/healthz")
async def healthz():
	return {"status": "ok"}


@app.post("/ingest")
async def ingest(payload: Dict[str, Any]):
	"""
	Expected payload:
	{
		"rows": [
			{"timestamp": "2026-01-01T00:00:00Z", "device_id": "d1", "metric_value": 12.3},
			...
		]
	}
	"""
	rows = payload.get("rows")
	if not isinstance(rows, list) or not rows:
		raise HTTPException(status_code=400, detail="rows must be a non-empty list")
	INGEST_BATCH_SIZE.set(len(rows))
	stmt = "insert into metrics (time, device_id, metric_value) values (%s, %s, %s)"
	args: List[tuple] = []
	for r in rows:
		try:
			ts = r["timestamp"]
			device_id = r["device_id"]
			value = float(r["metric_value"])
		except Exception as exc:  # noqa: BLE001
			raise HTTPException(status_code=400, detail=f"Invalid row: {r}. Error: {exc}") from exc
		args.append((ts, device_id, value))
	try:
		assert pool is not None
		async with pool.connection() as conn:
			await conn.executemany(stmt, args)
	except Exception as exc:  # noqa: BLE001
		log.error("ingest_failed", error=str(exc))
		raise HTTPException(status_code=500, detail="Failed to ingest data") from exc
	return JSONResponse({"ingested": len(args)})


@app.get("/metrics")
async def get_metrics(device_id: Optional[str] = None, bucket: str = "1 minute", limit: int = 100):
	"""
	Returns aggregated metrics using time_bucket and moving average window.
	If device_id provided, filters to that device.
	"""
	where = "where device_id = %s" if device_id else ""
	params: List[Any] = [device_id] if device_id else []
	sql = f"""
		with base as (
			select time_bucket(%s, time) as bucket,
				   device_id,
				   avg(metric_value) as avg_value,
				   min(metric_value) as min_value,
				   max(metric_value) as max_value,
				   count(*) as num_points
			from metrics
			{where}
			group by bucket, device_id
			order by bucket desc
			limit %s
		),
		with_ma as (
			select
				bucket,
				device_id,
				avg_value,
				min_value,
				max_value,
				num_points,
				avg(avg_value) over (partition by device_id order by bucket rows between 4 preceding and current row) as moving_avg_5
			from base
		)
		select * from with_ma order by bucket asc
	"""
	params = [bucket] + params + [limit]
	try:
		assert pool is not None
		async with pool.connection() as conn:
			rows = (await conn.execute(sql, params)).fetchall()
			result = [
				{
					"bucket": r[0].isoformat() if hasattr(r[0], "isoformat") else r[0],
					"device_id": r[1],
					"avg_value": float(r[2]),
					"min_value": float(r[3]),
					"max_value": float(r[4]),
					"num_points": int(r[5]),
					"moving_avg_5": float(r[6]) if r[6] is not None else None,
				}
				for r in rows
			]
			return JSONResponse(result)
	except Exception as exc:  # noqa: BLE001
		log.error("metrics_query_failed", error=str(exc))
		raise HTTPException(status_code=500, detail="Failed to fetch metrics") from exc


