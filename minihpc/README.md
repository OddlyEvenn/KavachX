# KavachX Phase 01 — miniHPC Preprocessing Job Package

## Execution Mode Decision
- **Selected Mode:** **No GPU / CPU** (`0 GPU`, up to `28 CPU cores`).
- **Justification:** Phase 01 performs SHA-256 verification, chunked CSV-to-Parquet Arrow streaming, row-hash deduplication, EDA, and deterministic `GroupShuffleSplit`. These operations are CPU, RAM, and disk-I/O bound; GPU acceleration (4 GB VRAM) provides no benefit for tabular CSV/Parquet ETL.

## Official Dataset Acquisition (Stage Separately via miniHPC Dataset Upload)
1. **CICIoT2023 (Primary):** Download official CSV archive from https://www.unb.ca/cic/datasets/iotdataset-2023.html and stage into `$DATA_DIR`.
2. **TON_IoT Network Track (External Eval):** Download official UNSW CSVs from https://research.unsw.edu.au/projects/toniot-datasets and stage into a separate `$DATA_DIR_TON`.

## Package Contents (`kavachx_phase01_prepare.zip`)
- `kavachx_ml/` — Preprocessing package (`adapters/`, `contracts.py`, `eda.py`, `splits.py`, `manifest.py`, `run.py`)
- `run.py` — Top-level wrapper script
- `configs/` — `ciciot2023_prepare.yaml`, `ton_iot_prepare.yaml`
- `contracts/` — `feature_contract.json`, `label_map.json`, `golden_fixtures.json`
- `tests/test_phase1_pipeline.py` — Offline smoke & parity test suite
- `requirements-minihpc.txt` — Pinned dependencies

## Expected Output Artifacts (`$OUTPUT_DIR`)
- `data_manifest.json` (SHA-256 provenance of every staged input file)
- `parquet/part_*.parquet` (normalized canonical network flow parts)
- `eda_report.json` & `eda_report.md` (class counts, missingness, duplicate rate)
- `splits/{train,validation,calibration,test}.parquet` + `splits/splits_manifest.json` (leakage audit + train-only medians)
- `run_manifest.json` (runtime, seed, args, leakage status)

## Checkpointing & Recovery
- All Parquet and JSON outputs are written atomically via `.tmp` files and renamed on completion.
- Re-running with `--resume` reuses existing `parquet/part_*.parquet` files and resumes from EDA/splitting.
- `SIGTERM` sets a clean stop flag and exits with code `130`.
