# ADR-003: Phase 02 Model Training, Optuna Tuning, Calibration & Frozen Evaluation

- **Status:** Accepted
- **Date:** 2026-12-22
- **Phase:** Phase 02 — Primary Model Training and Evaluation

## Context
Phase 01 produced 14.41M deduplicated CICIoT2023 flow rows across `train`/`validation`/`calibration`/`test` splits, revealing 3 `100%`-missing columns (`flow_duration`, `srate`, `drate`) and 27 populated canonical network features. miniHPC workers cap memory at `16,384 MiB` with `28` CPU cores and `4 GB` VRAM GPUs.

## Decisions
1. **CPU-First 28-Core Execution (`0` GPU):** Selected `No GPU / CPU` (`28` cores, `16 GiB` RAM) for the Phase 02 baseline/tuning/calibration pipeline because `9.96M` rows × 27 float32 features fits comfortably in `16 GiB` host RAM, whereas `4 GB` VRAM GPUs risk CUDA OOM on full-dataset histogram buffers and standard Linux LightGBM pip wheels are CPU-only.
2. **Automatic Empty-Column Pruning & Train-Only Imputation:** `prepare_training_matrices` drops `100%`-missing columns in `train` (`flow_duration`, `srate`, `drate`) and fits `SimpleImputer(strategy="median")` strictly on `train`.
3. **Bounded `RandomForest` Sampling (`max_samples=2_000_000`):** Caps per-tree bootstrap samples at 2M rows so `RandomForest` trains reliably within `16 GiB` RAM.
4. **Strict Split Isolation & Promotion Gates:** Optuna tunes only on `validation`; `CalibratedClassifierCV` fits only on `calibration`; binary FPR threshold selection runs only on `validation`; `test` is evaluated once and checked against target gates (`Binary F1 >= 0.95`, `Family Macro F1 >= 0.90`, `Attack Recall >= 0.95`, `Benign FPR <= 0.01`, `ECE <= 0.05`).
