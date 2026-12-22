# KavachX — Domain Research & Innovation Opportunities

**Audit Date:** 2026-12-22 | **Commit:** `7c358d2` | **Back to:** [00 Executive Summary](./00_EXECUTIVE_SUMMARY.md) • [01 Codebase Audit](./01_CODEBASE_AUDIT.md)

---

## 1. Domain Context & Competitive Landscape

KavachX targets **multi-sector Cyber-Physical Systems (CPS) security** across Healthcare (IoMT), Smart Agriculture (sensor/irrigation grids), and Urban Municipal Systems (smart grids/water actuators). In real-world OT/ICS/CPS security (e.g., Claroty, Nozomi Networks, Dragos, Wazuh + Suricata/Zeek), three technical realities dominate:
1. **Protocol & Telemetry Heterogeneity:** CPS networks mix IT traffic (HTTP/TLS) with OT/IoT protocols (MQTT, Modbus/TCP, CoAP, OPC-UA) and host telemetry.
2. **Low False-Positive Tolerance:** Automated `BLOCK_IP` on a medical device or water actuator without high-confidence uncertainty bounds can cause physical safety incidents.
3. **Standard Benchmark Datasets:** Modern CPS/IoT IDS research evaluates against **CICIoT2023** (UNB, 105 real IoT devices, 33 attacks across 7 classes — [UNB CIC](https://www.unb.ca/cic/datasets/iotdataset-2023.html)), **TON_IoT** (UNSW Canberra, multimodal telemetry + OS logs + network flows), and **Edge-IIoTset** (industrial Modbus/MQTT + federated learning support).

*(Note: Web search confirmed current dataset scopes and ONNX/Conformal Prediction practices as of 2026-12-22.)*

---

## 2. Innovation Opportunities Across Four Horizons

### Horizon 1 — Quick Wins (Low Effort, High Value)
1. **Schema-Unified 25-Feature Pipeline & Single-Pass ML Inference**
   - **Problem:** 11/25 model features default to `0` (`ML/app.py:55`), `predict` + `predict_proba` runs twice, and `Normal` traffic triggers `"Medium"` alerts.
   - **Capability:** Strict Pydantic + Zod schema validation, 25-feature alignment across `processor.py` / `eventProcessor.service.js` / `scripts/*.js`, single `predict_proba` pass, and `"None"`/`0.0` risk for `Normal` traffic.
   - **Why in KavachX:** Fixes the core ML-to-backend contract so existing dashboards and alerts reflect real model predictions.
   - **Difficulty / Effort:** Low / S.

### Horizon 2 — Production-Grade Upgrades
2. **Atomic Redis Sliding Window + Enforced Staged Mitigation (`Flag → Throttle → Block`)**
   - **Problem:** `eventProcessor.service.js:37-54` uses 3 non-atomic Redis calls keyed only by sector; `security:blocked_ips` is written by `response.service.js:78` but never enforced.
   - **Capability:** Atomic Redis Lua script maintaining per-IP and per-sector sliding windows (`ZADD` + `ZREMRANGEBYSCORE` + `ZCARD` + `PFADD` HyperLogLog for `unique_ips_60s`), paired with Express middleware enforcing `security:blocked_ips` (with TTLs and sector-safe allowlists) and BullMQ persistent delayed jobs replacing `setTimeout`.
   - **Alternatives:** Kafka/Flink (overkill for current scale); Redis Lua + BullMQ reuses existing Redis infrastructure.
   - **Difficulty / Effort:** Medium / M.

3. **Async Ingestion Queue & Keyset-Paginated Alert Streaming**
   - **Problem:** Synchronous `ingestEvent` blocks on DB + ML + Brevo (`max: 5` PG pool); `Alerts.jsx` polls `SELECT * FROM alerts` every 2s.
   - **Capability:** `POST /api/events/ingest` validates API key & schema, pushes to a Redis Stream (`XADD`), and returns `202 Accepted`; background workers batch ML inference and bulk-insert PG; frontend switches to SSE alert push + cursor-paginated `GET /api/alerts?cursor=...&limit=50`.
   - **Difficulty / Effort:** Medium / M.

### Horizon 3 — Advanced Engineering
4. **ONNX Runtime + FastAPI Inference Engine with Per-Alert SHAP Explanations**
   - **Problem:** Flask dev server + `joblib.load()` (`4.28s` load, `19.5ms` p50) lacks batching, concurrency safety, and the `"reason"` explainability promised in `ML/README.md`.
   - **Capability:** Export `LGBMClassifier` via `onnxmltools` to ONNX Runtime (`CPUExecutionProvider`) behind FastAPI/Uvicorn with micro-batching (`batch <= 32`) and fast TreeSHAP top-3 feature attributions stored in `alerts.explanation`.
   - **Why in KavachX:** Directly powers `AlertReasonPanel.jsx` with real causal feature attributions instead of static strings.
   - **Difficulty / Effort:** Medium-High / L.

5. **OT/CPS Protocol-Aware Policy Engine & Safe-Mode Autonomous Containment**
   - **Problem:** Blind `BLOCK_IP` on critical infrastructure (e.g., ICU telemetry gateway) can cause downtime worse than the attack.
   - **Capability:** Sector-specific containment policies (`HEALTHCARE`: rate-limit/quarantine VLAN tag; `URBAN`: challenge/sinkhole; `AGRICULTURE`: edge-gateway throttle) with blast-radius guardrails (never block `allowlisted_gateways` or >10% of sector nodes without human approval).
   - **Difficulty / Effort:** High / L.

### Horizon 4 — Frontier Innovation
6. **Split Conformal Prediction & Drift-Aware Retraining Loop**
   - **Problem:** Uncalibrated `LGBMClassifier` probabilities and ad-hoc `fp_prob` cannot distinguish novel zero-day CPS attacks from known classes or concept drift.
   - **Capability:** Wrap the ONNX/LightGBM classifier in Split Conformal Prediction ($\alpha = 0.05$) producing prediction sets $\{c_1, \dots, c_k\}$ (empty set = novel out-of-distribution anomaly; multi-label set = ambiguous escalation to analyst) plus PSI/KS feature-drift telemetry.
   - **Difficulty / Effort:** High / L-XL.

---

## 3. Research & Experimentation Directions

| # | Research Question & Falsifiable Hypothesis | Classification | Datasets / Baselines | Evaluation Protocol |
| :--- | :--- | :--- | :--- | :--- |
| **R1** | **RQ:** Does Split Conformal Prediction ($\alpha=0.05$) over LightGBM reduce false-positive `HIGH` mitigations on unseen attack sub-types without sacrificing recall?<br>**H1:** Conformal ambiguity gating lowers false `BLOCK_IP` triggers by $\ge 30\%$ on held-out attack families vs. argmax + `fp_prob`. | Engineering improvement / Replication | **CICIoT2023** & **TON_IoT**; Baseline: current `engine.py` heuristic | Chronological train/cal/test split; hold out 2 attack sub-types as zero-day; measure empirical coverage, set size, and false-mitigation rate. |
| **R2** | **RQ:** Can ONNX Runtime micro-batching + `TreeSHAP` deliver sub-15ms p95 explainable inference per 32-event batch on CPU?<br>**H2:** ONNX + batched TreeSHAP achieves $\ge 3\times$ throughput over current Flask `app.py` while keeping p95 $\le 15\text{ ms}$. | Engineering improvement | Synthetic + CICIoT2023 flows; Baseline: measured Flask `19.54ms` p50 | 200 warmup + 2,000 requests at batch sizes 1, 8, 32; measure p50/p95/p99, RSS memory, and SHAP fidelity. |
| **R3** | **RQ:** Does multi-modal fusion (network flow + host/sensor telemetry in Redis sliding windows) outperform flow-only classification on stealthy ransomware/MITM?<br>**H3:** Adding 60s per-IP window deltas improves macro-F1 on TON_IoT ransomware/MITM by $\ge 5$ points. | Replication / Feature study | **TON_IoT** (network + telemetry); Baseline: single-event LightGBM | 5-fold stratified/temporal CV; ablation removing window features vs. host features. |

### Adjacent Standalone Project Ideas (Out of Scope for Current Repo)
1. **AstraX-Replay:** A standalone PCAP/NetFlow-to-CPS-telemetry deterministic chaos & attack-replay CLI for testing OT/IoT IDS pipelines.
2. **EdgeShield-FL:** A federated learning benchmark harness for privacy-preserving intrusion detection across hospitals/municipalities using **Edge-IIoTset**.
