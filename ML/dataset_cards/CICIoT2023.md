# Dataset Card — CICIoT2023

- **Publisher:** Canadian Institute for Cybersecurity (CIC), University of New Brunswick (UNB)
- **Official Landing Page:** https://www.unb.ca/cic/datasets/iotdataset-2023.html
- **License / Terms:** Free for academic research and educational use; requires explicit citation.
- **Required Citation:** E. C. P. Neto, S. Dadkhah, R. Ferreira, A. Zohourian, R. Lu, A. A. Ghorbani, *"CICIoT2023: A real-time dataset and benchmark for large-scale attacks in IoT environment,"* Sensors, 2023.
- **Acquisition Status:** `PENDING_OWNER_STAGING` (must be downloaded from official UNB CIC portal and staged into miniHPC `$DATA_DIR`).
- **Scope & Limitations:** Lab testbed of 105 IoT devices; 33 attack types across 7 families (`DDoS`, `DoS`, `Mirai`, `Reconnaissance`, `Spoofing`, `BruteForce`, `WebInjection`). Does **not** represent real operational hospital or municipal production traffic.

## Provenance & Checksums (Verified via `job-2` on miniHPC `2026-12-22`)
- **Archive File:** `CSV.zip` (`1,430,268,604 bytes` / `1.33 GiB`)
- **Archive SHA-256:** `E211E878D2F39226EA3A854683F91AE6175B628807EE96EEECB7A04A36A28DBD`
- **Total Raw Rows:** `46,776,700` across `309` capture files (`628` Parquet parts, `204.44 s` on 28 CPU cores)
- **Exact Duplicate Rows:** `32,366,896` (`69.1945%`) → `14,409,804` unique rows after global deduplication
- **Splits (`65/15/10/10`):** `train` (`9,961,057`), `validation` (`1,363,733`), `calibration` (`1,480,775`), `test` (`1,604,239`); `cross_split_duplicate_hashes: 0`, `cross_split_group_overlaps: 0`
- **Known Schema Observations:** `flow_duration`, `srate`, and `drate` are `100%` missing in `CSV.zip`; 27 remaining canonical network features have `<= 0.0022%` missingness. Rare single-file families (`Backdoor`, `BruteForce`, `Spoofing`) landed only in `train` under file-level group hashing.
- **Preprocessing Adapter:** [ciciot2023.py](file:///c:/Users/evanc/Desktop/Projects/KavachX/ML/kavachx_ml/adapters/ciciot2023.py)
