"""Phase 03 Reproducible Benchmark: FastAPI ONNX vs FastAPI Native (batch 1, 8, 32)."""

import json
import os
import statistics
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

ML_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = ML_DIR.parent
if str(ML_DIR) not in sys.path:
    sys.path.insert(0, str(ML_DIR))

from serving.app_v2 import MODEL_DIR, ModelRegistryV2, app
import serving.app_v2 as app_v2_mod


def bench_client(client: TestClient, url: str, payload: dict, warmup: int = 200, iters: int = 2000):
    for _ in range(warmup):
        r = client.post(url, json=payload)
        assert r.status_code == 200

    lat_ms = []
    for _ in range(iters):
        t0 = time.perf_counter()
        r = client.post(url, json=payload)
        assert r.status_code == 200
        lat_ms.append((time.perf_counter() - t0) * 1000.0)

    lat_ms.sort()
    return {
        "warmup": warmup,
        "iterations": iters,
        "p50_ms": round(statistics.median(lat_ms), 3),
        "p95_ms": round(lat_ms[int(0.95 * iters)], 3),
        "p99_ms": round(lat_ms[int(0.99 * iters)], 3),
        "mean_ms": round(statistics.mean(lat_ms), 3),
        "throughput_req_per_sec": round(1000.0 / statistics.mean(lat_ms), 2),
    }


def main():
    fixtures = json.loads((REPO_ROOT / "contracts" / "golden_fixtures.json").read_text(encoding="utf-8"))
    flow = fixtures["valid_network_events"][0]["payload"]
    results = {}

    for prefer_onnx in (True, False):
        reg = ModelRegistryV2(MODEL_DIR, prefer_onnx=prefer_onnx)
        app_v2_mod.registry = reg
        client = TestClient(app)
        label = f"fastapi_{reg.runtime}"

        results[label] = {
            "single_batch_1": bench_client(client, "/v2/predict", flow, warmup=200, iters=2000),
            "batch_8": bench_client(client, "/v2/predict/batch", {"flows": [flow] * 8}, warmup=50, iters=500),
            "batch_32": bench_client(client, "/v2/predict/batch", {"flows": [flow] * 32}, warmup=50, iters=500),
        }

    out_path = ML_DIR / "benchmarks" / "phase3_benchmark.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
