# KavachX Phase 05 & Phase 07 Unified Report

- **Elapsed:** 539.898s
- **Rows:** train=1500000, val=500000, cal=500000, test=500000

## Phase 05 — Conformal Prediction (alpha=0.05)
- **Binary:** coverage=0.846036, avg_set_size=0.853634, abstention=0.146366
- **E4 False HIGH Reduction:** argmax_fpr=0.026215 -> conformal_fpr=0.01378 (-47.43%)
- **Multiclass:** coverage=0.997364, avg_set_size=7.651804, abstention=1.0

## Phase 05 — IsolationForest, TreeSHAP & Drift
- **IsolationForest:** pr_auc=0.969259, roc_auc=0.921774, benign_fpr=0.188772, attack_det=0.855603
- **TreeSHAP Latency:** p50=5.076ms, p95=5.2454ms
- **Drift Telemetry:** significant_drift=1, moderate_drift=4

## Phase 07 — 3-Seed Replication & ONNX Parity
- **Binary F1 (mean±std):** 0.960814 ± 0.000269
- **Multiclass Macro F1 (mean±std):** 0.387544 ± 0.021666
- **ONNX Binary Parity:** max_abs_diff=1.142e-07 (pass=True)
- **ONNX Multiclass Parity:** max_abs_diff=1.868e-07 (pass=True)
