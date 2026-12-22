# ADR-002: Phase 01 Canonical Feature Contracts & Dataset Pipeline

- **Status:** Accepted
- **Date:** 2026-12-22
- **Phase:** Phase 01 — Official Datasets and Training Infrastructure

## Context
Legacy KavachX forced 25 mixed features (where 11 were unobservable in the 36-key backend payload and silently defaulted to `0`), lacked dataset provenance/checksums, and had no leakage-safe splitting infrastructure.

## Decisions
1. **Track-Separated Contracts (`contracts/feature_contract.json`):** Separated `network`, `host`, and `sensor` telemetry tracks with explicit units, bounds, offline/live mappings, and missingness policies. Both Python (`ML/kavachx_ml/contracts.py`) and Node (`backend/src/utils/featureContract.js`) validate against shared `contracts/golden_fixtures.json`.
2. **Canonical Label Taxonomy (`contracts/label_map.json`):** Preserves `raw_label`, maps to `binary_label` and `canonical_family` (`Benign`, `DDoS`, `DoS`, `Mirai`, `Reconnaissance`, `Spoofing`, `BruteForce`, `WebInjection`, `Ransomware`, `Backdoor`, `Unsupported`), and never infers unrelated classes (e.g., `Phishing`) from network flows.
3. **Separate Dataset Adapters & Leakage-Safe Splitting:** Implemented separate chunked Arrow/Parquet adapters (`ciciot2023.py`, `ton_iot.py`), global `row_hash` deduplication before splitting, `GroupShuffleSplit` (with explicit fallback disclosure if `< 4` capture groups), and train-only median imputation stats.
4. **No-GPU CPU Execution for miniHPC Phase 01:** Selected `No GPU / CPU` (`28 CPU cores`, `0 GPU`) because Arrow CSV→Parquet ETL, SHA-256 hashing, and splitting are CPU/RAM/I/O bound.
