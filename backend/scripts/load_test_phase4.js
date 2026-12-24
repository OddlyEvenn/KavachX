/**
 * Phase 04 Load Test Harness for Docker Compose / Staging (10/50/100/200 req/s bursts).
 * Usage: $env:API_KEY="kx_..."; node backend/scripts/load_test_phase4.js
 */
import axios from 'axios';

const TARGET_URL = process.env.INGEST_URL || 'http://localhost:5001/api/events/ingest';
const API_KEY = process.env.API_KEY || '';
const RATE_PER_SEC = parseInt(process.env.RATE_PER_SEC || '200', 10);
const DURATION_SEC = parseInt(process.env.DURATION_SEC || '15', 10);

async function main() {
    if (!API_KEY) {
        console.error('Set API_KEY environment variable before running load test.');
        process.exit(1);
    }
    const latencies = [];
    let ok = 0;
    let err5xx = 0;
    let other = 0;

    for (let s = 0; s < DURATION_SEC; s++) {
        const batch = Array.from({ length: RATE_PER_SEC }, (_, i) => {
            const t0 = performance.now();
            return axios
                .post(
                    TARGET_URL,
                    { sector: 'HEALTHCARE', type: 'FLOW', metadata: { seq: s * RATE_PER_SEC + i } },
                    { headers: { 'X-API-Key': API_KEY }, timeout: 5000, validateStatus: () => true }
                )
                .then((res) => {
                    latencies.push(performance.now() - t0);
                    if (res.status >= 200 && res.status < 300) ok++;
                    else if (res.status >= 500) err5xx++;
                    else other++;
                })
                .catch(() => {
                    err5xx++;
                });
        });
        await Promise.all(batch);
        await new Promise((r) => setTimeout(r, 1000));
    }

    latencies.sort((a, b) => a - b);
    const p50 = latencies[Math.floor(latencies.length * 0.5)] || 0;
    const p95 = latencies[Math.floor(latencies.length * 0.95)] || 0;
    console.log(JSON.stringify({ rate_per_sec: RATE_PER_SEC, duration_sec: DURATION_SEC, ok, err5xx, other, p50_ms: +p50.toFixed(2), p95_ms: +p95.toFixed(2) }, null, 2));
}

main();
