"""Declared offline workload for P02: latency percentiles and throughput through the HTTP API.

Workload: N generation requests against the fixture provider, at a fixed concurrency, each with a
unique Idempotency-Key. Measures client-observed end-to-end latency for POST /api/v1/generations
and writes eval/results.json. The fixture is deterministic, so these numbers describe the
service's own overhead (auth, persistence, policy), not model latency. Live Azure is refused.

Usage (stack running on the UI port):
    P02_API_KEY=... python3 eval/benchmark.py
"""

import asyncio
import json
import os
import platform
import statistics
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import httpx

BASE_URL = os.environ.get("P02_BASE_URL", "http://127.0.0.1:5202")
REQUESTS = int(os.environ.get("P02_BENCH_REQUESTS", "64"))
CONCURRENCY = int(os.environ.get("P02_BENCH_CONCURRENCY", "4"))
OUTPUT = Path(__file__).with_name("results.json")


def percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, round(pct / 100 * len(ordered) + 0.5) - 1))
    return ordered[index]


async def main() -> None:
    key = os.environ.get("P02_API_KEY")
    if not key:
        raise SystemExit("P02_API_KEY is required")
    session_payload = {}
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=60) as client:
        session = (await client.get("/api/v1/session", headers={"X-API-Key": key})).json()
        session_payload = session
        semaphore = asyncio.Semaphore(CONCURRENCY)
        latencies: list[float] = []
        outcomes: dict[str, int] = {}

        async def one(index: int) -> None:
            body = {
                "tenant_id": session["tenant_id"], "caller_id": session["caller_id"],
                "purpose": "Benchmark fixture workload", "provider": "fixture",
                "prompt": f"Benchmark prompt {index}: explain bounded retries in one sentence.",
                "response_format": "text", "max_output_tokens": 64, "token_budget": 1024,
                "timeout_seconds": 10, "max_retries": 2, "scenario": "none",
            }
            async with semaphore:
                started = time.perf_counter()
                response = await client.post(
                    "/api/v1/generations", json=body,
                    headers={"X-API-Key": key, "Idempotency-Key": uuid.uuid4().hex},
                )
                latencies.append((time.perf_counter() - started) * 1000)
                status = response.json().get("status", f"http_{response.status_code}")
                outcomes[status] = outcomes.get(status, 0) + 1

        started = time.perf_counter()
        await asyncio.gather(*(one(i) for i in range(REQUESTS)))
        wall = time.perf_counter() - started

    result = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "workload": {
            "provider": "fixture", "requests": REQUESTS, "concurrency": CONCURRENCY,
            "scenario": "none", "endpoint": "POST /api/v1/generations", "tenant": session_payload.get("tenant_id"),
        },
        "environment": {
            "host": platform.platform(), "python": platform.python_version(),
            "stack": os.environ.get("P02_BENCH_STACK", "unspecified"),
        },
        "latency_ms": {
            "p50": round(percentile(latencies, 50), 2),
            "p95": round(percentile(latencies, 95), 2),
            "p99": round(percentile(latencies, 99), 2),
            "mean": round(statistics.fmean(latencies), 2),
            "max": round(max(latencies), 2),
        },
        "throughput_per_second": round(REQUESTS / wall, 2),
        "outcomes": outcomes,
        "limits": "Client-side timing on one machine. Fixture results are not model benchmarks.",
    }
    OUTPUT.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result["latency_ms"]), result["throughput_per_second"], outcomes)


if __name__ == "__main__":
    asyncio.run(main())
