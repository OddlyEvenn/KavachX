# ADR-006: Unified Trustworthy AI, Sector Policy Engine, and 3-Seed/ONNX Validation (Phases 05, 06, 07)

- **Status:** Accepted (Phase 05 & 07 miniHPC run ready; Phase 06 local engine active)
- **Date:** 2026-12-24

## Context
1. **Trustworthy AI (Phase 05):** Point predictions without uncertainty quantification or drift telemetry risk high false-positive rates and silent degradation in production.
2. **Sector Policy & Containment (Phase 06):** Automated blocking of critical healthcare, agriculture, or urban infrastructure can cause physical harm or clinical downtime.
3. **Deployment & Reproducibility (Phase 07):** Research claims require multi-seed replication (`42, 43, 44`), ONNX parity/latency benchmarks, and conformal vs. argmax ablation (`E4`).

## Decisions
1. **Unified miniHPC Execution:** Combined Phase 05 and Phase 07 into a single self-contained job (`--task phase5_7_unified`) reading only `splits.zip` on 28 CPU cores / 16 GiB RAM / 0 GPU.
2. **Native LightGBM `pred_contrib=True` TreeSHAP:** Computes exact TreeSHAP values in C++ without heavy `shap`/`numba` dependencies on Python 3.10 Linux workers.
3. **Shadow-Mode Policy Engine (Phase 06):** `CONTAINMENT_SHADOW_MODE` defaults to `true`. Critical assets (`CRITICAL`), allowlisted hosts, conformal uncertain sets (`UNCERTAIN_REVIEW`), and blast-radius exceedances (`ESCALATE_BLAST_RADIUS`) never auto-execute containment.
