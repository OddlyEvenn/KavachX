# AstraX V2 Simulation & Classification Guide

This guide explains how **AstraX** (`frontend/src/pages/AstraXfront.jsx`) simulates **CICIoT2023** network flows against the **V2 ONNX** serving engine (`serving.app_v2:app` on `/v2/predict`) and how each payload is classified on `/alerts`.

---

## 1. How V2 ONNX Determines Severity (`HIGH` / `MEDIUM` / `LOW`)

In `ML/serving/app_v2.py` (Phase 00/03 security rule: **no hardcoded or client-supplied severity overrides**), severity is computed exclusively from the V2 ONNX binary + multiclass probabilities:

$$\text{risk\_score} = \text{clip}\big((0.7 \times P_{\text{attack}} + 0.3 \times P_{\text{family}}) \times 100,\ 0,\ 100\big)$$

| V2 Severity Label | `risk_score` Range | Behavior in Backend & `/alerts` |
|---|---|---|
| **`HIGH`** | `>= 70.0` | Creates `ACTIVE` alert under `HIGH_SEVERITY` |
| **`MEDIUM`** | `40.0 – 69.99` | Creates `ACTIVE` alert under `MEDIUM_SEVERITY` |
| **`LOW`** | `< 40.0` (when `P_attack >= 0.41`) | Creates `ACTIVE` alert under `LOW_SEVERITY` |
| **`None` (`Benign`)** | `0.0` (`P_attack < 0.41`) | **Skipped** (`Step 6: Skipping alert creation for Normal`); recorded in `events` only |

---

## 2. AstraX Payload Classification Matrix (Verified Against `serving.app_v2:app`)

| AstraX Class | Sector Examples | Dominant Flow Signature (`ciciot2023_samples.json`) | V2 `High` (`risk >= 70`) | V2 `Medium` (`40 <= risk < 70`) | V2 `Low` (`risk < 40`) | Expected `/alerts` Tab |
|---|---|---|---|---|---|---|
| **DDoS** | `healthcare`, `agriculture`, `urban` | High `rate`, `tcp=1`, `syn_flag_number` / distributed flood | **Verified:** `attack_type="DDoS"`, `conf=0.999`, `risk=99.97` | **Verified (real `test.parquet` boundary flow):** `attack_type="DDoS"`, `risk=63.05` | Rare (`0.41 <= P_attack < ~0.44` narrow band) | **DDoS** |
| **DoS** | `healthcare`, `agriculture`, `urban` | Single-source flood (`test.parquet` DoS flow) | **Verified:** `attack_type="DoS"`, `conf=0.736`, `risk=92.09` | Not observed in `4,000`-row `test.parquet` sample (model `P_attack > 0.98`) | Not observed (`P_attack > 0.98`) | **DoS** |
| **Mirai** | `healthcare`, `agriculture`, `urban` | IoT botnet UDP/ACK flood (`udp=1`, `protocol_type=17`) | **Verified:** `attack_type="Mirai"`, `conf=1.000`, `risk=100.0` | Not observed in `4,000`-row `test.parquet` sample (model `P_attack > 0.99`) | Not observed (`P_attack > 0.99`) | **Mirai** |
| **Spoofing** | `healthcare`, `agriculture`, `urban` | Link/TCP header anomaly (`header_length=108`, `iat=8.33e7`, `rate=5000`) | **Verified:** `attack_type="Spoofing"`, `conf=0.983`, `risk=99.48` | Interpolated boundary (`alpha=0.345`) shifts to `WebInjection` (`risk=47.46`) | Falls below `0.41` threshold (`Benign`) | **Spoofing** |
| **Benign** | `healthcare`, `agriculture`, `urban` | Normal HTTPS/TCP baseline (`https=1`, `ack_flag_number=1`, `psh_flag_number=1`) | `N/A` (`risk=0.0`, `attack_detected=false`) | `N/A` (`risk=0.0`, `attack_detected=false`) | `N/A` (`risk=0.0`, `attack_detected=false`) | **Benign** *(no alerts created)* |

> [!NOTE]
> Why do real CICIoT2023 attacks almost always appear under **`HIGH_SEVERITY`**?
> Calibrated gradient-boosted trees (`LightGBM` + sigmoid calibration) separate attacks from benign flows sharply (`P_attack >= 0.98`), so `risk_score` naturally lands in `[70, 100]`. Only borderline flows near the `0.41` decision boundary fall into `MEDIUM` (`40–69.99`) or `LOW` (`< 40`).

---

## 3. Admin Step-by-Step Verification Checklist

1. **Start all 3 services:**
   - **ML (V2 ONNX):** `.\ML\venv\Scripts\python.exe -m uvicorn serving.app_v2:app --app-dir ML --host 127.0.0.1 --port 5000`
   - **Backend:** `cd backend; npm run dev` (`ASYNC_INGEST=true`, `ML_API_VERSION=v2`, `ML_API_URL=http://127.0.0.1:5000/v2/predict`)
   - **Frontend:** `cd frontend; npm run dev`
2. **Sign in as `ADMIN`** and open `/astraxfront`.
3. **Verify `LOG DOWNLINK: CONNECTED`** (top-right green badge).
4. **Run each class** (`DDoS`, `DoS`, `Mirai`, `Spoofing`, `Benign`) at `10` packets / `20 Hz`:
   - Attack classes log `Step 6: Creating threat alert... Type: ML_<CLASS>, Severity: HIGH` and appear under their matching tab on `/alerts`.
   - `Benign` logs `Step 6: Skipping alert creation for Normal` and increments `events` without creating false alerts.
