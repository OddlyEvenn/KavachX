# miniHPC Submission Card — Phase 01 Smoke Pilot

- **Job Name:** `kavachx-p01-ciciot2023-smoke`
- **Package ZIP:** `minihpc/kavachx_phase01_prepare.zip`
- **Dataset ID / Version:** `CICIoT2023` (Official UNB CIC release, staged separately in `$DATA_DIR`)
- **Python Version:** `3.12` (compatible with `requirements-minihpc.txt`)
- **Working Directory:** Package root (unpacked `kavachx_phase01_prepare.zip`)
- **Entrypoint:** `run.py` (or `python -m kavachx_ml.run`)
- **Exact Arguments:**
  ```bash
  python run.py --task smoke --config configs/ciciot2023_prepare.yaml --data-dir "$DATA_DIR" --output-dir "$OUTPUT_DIR/smoke" --seed 42 --device cpu --threads 8
  ```
- **Execution Mode:** `No GPU`
- **Resource Request:** `8 CPU cores`, `16 GiB RAM`, `0 GPU`, `20 GiB scratch storage`
- **Estimated Walltime:** `15 minutes` (processes up to 2 chunks = 200,000 rows to measure throughput, peak RSS, and verify checksums/schema)
- **Pre-flight Smoke Check (no dataset needed):**
  ```bash
  python -m pytest tests/test_phase1_pipeline.py -v
  ```
