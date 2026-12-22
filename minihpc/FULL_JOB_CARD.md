# miniHPC Submission Card — Phase 01 Full Dataset Preparation

- **Job Name:** `kavachx-p01-ciciot2023-prepare`
- **Package ZIP:** `minihpc/kavachx_phase01_prepare.zip`
- **Dataset ID / Version:** `CICIoT2023` (Official UNB CIC release, staged separately in `$DATA_DIR`)
- **Python Version:** `3.12`
- **Working Directory:** Package root (unpacked `kavachx_phase01_prepare.zip`)
- **Entrypoint:** `run.py`
- **Exact Arguments:**
  ```bash
  python run.py --task prepare --config configs/ciciot2023_prepare.yaml --data-dir "$DATA_DIR" --output-dir "$OUTPUT_DIR/ciciot2023" --seed 42 --device cpu --threads 28 --resume
  ```
- **Execution Mode:** `No GPU`
- **Resource Request:** `28 CPU cores` (full node CPU utilization), `32–48 GiB RAM`, `0 GPU`, `80 GiB scratch storage`
- **Estimated Walltime (Provisional):** `2–4 hours` *(revise using throughput and peak RSS measured in `SMOKE_JOB_CARD.md`)*
- **TON_IoT External Eval Run (Separate Output Directory):**
  ```bash
  python run.py --task prepare --config configs/ton_iot_prepare.yaml --data-dir "$DATA_DIR_TON" --output-dir "$OUTPUT_DIR/ton_iot" --seed 42 --device cpu --threads 28 --resume
  ```
