import asyncio
import os
import random
from datetime import datetime, timedelta, timezone
from typing import List, Dict, Any

import orjson
from psycopg_pool import AsyncConnectionPool


POSTGRES_HOST = os.getenv("POSTGRES_HOST", "localhost")
POSTGRES_PORT = os.getenv("POSTGRES_PORT", "5432")
POSTGRES_DB = os.getenv("POSTGRES_DB", "metrics")
POSTGRES_USER = os.getenv("POSTGRES_USER", "metrics_user")
POSTGRES_PASSWORD = os.getenv("POSTGRES_PASSWORD", "metrics_pass")

DB_DSN = f"postgresql://{POSTGRES_USER}:{POSTGRES_PASSWORD}@{POSTGRES_HOST}:{POSTGRES_PORT}/{POSTGRES_DB}"


async def insert_devices(pool: AsyncConnectionPool, device_ids: List[str]) -> None:
	async with pool.connection() as conn:
		await conn.executemany(
			"INSERT INTO devices (device_id, location, model) VALUES (%s, %s, %s) ON CONFLICT (device_id) DO NOTHING",
			[(d, f"loc-{random.randint(1,10)}", f"model-{random.randint(1,5)}") for d in device_ids],
		)


async def generate_and_insert(pool: AsyncConnectionPool, num_devices: int, points_per_device: int) -> None:
	now = datetime.now(timezone.utc)
	start = now - timedelta(hours=12)
	device_ids = [f"device-{i}" for i in range(num_devices)]
	await insert_devices(pool, device_ids)
	batch_size = 5000
	payload_rows: List[Dict[str, Any]] = []
	for d in device_ids:
		t = start
		for _ in range(points_per_device):
			value = 50 + 10 * random.random() + 5 * random.sin(t.timestamp() / 300.0)
			payload_rows.append({"timestamp": t.isoformat(), "device_id": d, "metric_value": value})
			t += timedelta(seconds=10)
			if len(payload_rows) >= batch_size:
				await bulk_insert(pool, payload_rows)
				payload_rows = []
	if payload_rows:
		await bulk_insert(pool, payload_rows)


async def bulk_insert(pool: AsyncConnectionPool, rows: List[Dict[str, Any]]) -> None:
	stmt = "INSERT INTO metrics (time, device_id, metric_value) VALUES (%s, %s, %s)"
	args = [(r["timestamp"], r["device_id"], float(r["metric_value"])) for r in rows]
	async with pool.connection() as conn:
		await conn.executemany(stmt, args)


async def main() -> None:
	pool = AsyncConnectionPool(DB_DSN, min_size=5, max_size=20)
	await pool.open()
	try:
		num_devices = int(os.getenv("NUM_DEVICES", "100"))
		points_per_device = int(os.getenv("POINTS_PER_DEVICE", "1000"))
		await generate_and_insert(pool, num_devices=num_devices, points_per_device=points_per_device)
	finally:
		await pool.close()


if __name__ == "__main__":
	asyncio.run(main())

