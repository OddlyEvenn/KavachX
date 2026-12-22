import json
import sys
from pathlib import Path

import pandas as pd
import pytest

ML_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = ML_DIR.parent
if str(ML_DIR) not in sys.path:
    sys.path.insert(0, str(ML_DIR))

from kavachx_ml.contracts import find_contracts_dir, load_contracts, map_raw_label, validate_feature_payload
from kavachx_ml.run import parse_args, run_pipeline


def test_python_node_golden_contract_parity():
    fixtures_path = find_contracts_dir() / "golden_fixtures.json"
    with open(fixtures_path, "r", encoding="utf-8") as f:
        fixtures = json.load(f)

    fc, lm = load_contracts()

    for tc in fixtures["valid_network_events"]:
        res = validate_feature_payload(tc["payload"], track="network", feature_contract=fc)
        assert res["valid"] is tc["expected_valid"], f"Failed valid fixture: {tc['name']}"

    for tc in fixtures["invalid_network_events"]:
        res = validate_feature_payload(tc["payload"], track="network", feature_contract=fc)
        assert res["valid"] is tc["expected_valid"], f"Should fail: {tc['name']}"
        assert res["error_type"] == tc["expected_error_type"]

    for tc in fixtures["label_parity_cases"]:
        mapped = map_raw_label(tc["dataset"], tc["raw"], label_map=lm)
        assert mapped["family"] == tc["expected_family"]
        assert mapped["binary"] == tc["expected_binary"]


def _write_synthetic_ciciot_csv(path: Path, n_rows: int = 20):
    rows = []
    labels = ["BenignTraffic", "DDoS-SYN_Flood", "Mirai-greeth_flood", "Recon-PortScan"]
    for i in range(n_rows):
        rows.append(
            {
                "flow_duration": 0.1 * (i + 1),
                "Header_Length": 64.0,
                "Protocol Type": 6,
                "Rate": 100.0 + i,
                "Srate": 50.0,
                "Drate": 50.0,
                "fin_flag_number": 0,
                "syn_flag_number": 1,
                "rst_flag_number": 0,
                "psh_flag_number": 0,
                "ack_flag_number": 1,
                "ack_count": 2,
                "syn_count": 1,
                "fin_count": 0,
                "rst_count": 0,
                "HTTP": 0,
                "HTTPS": 1,
                "DNS": 0,
                "SSH": 0,
                "TCP": 1,
                "UDP": 0,
                "ARP": 0,
                "ICMP": 0,
                "Tot sum": 512.0 + i,
                "Min": 60.0,
                "Max": 128.0,
                "AVG": 80.0,
                "Std": 10.0,
                "IAT": 0.01,
                "Number": 6,
                "src_ip": "10.0.0.1",  # identifier that MUST be dropped
                "label": labels[i % len(labels)],
            }
        )
    # Add 2 exact duplicates to test cross-split deduplication
    rows.append(rows[0].copy())
    rows.append(rows[1].copy())
    pd.DataFrame(rows).to_csv(path, index=False)


def test_ciciot2023_prepare_deterministic_and_leakage_free(tmp_path: Path):
    data_dir = tmp_path / "raw_ciciot"
    data_dir.mkdir()
    # 4 distinct capture files -> GroupShuffleSplit across 4 groups
    for g in range(4):
        _write_synthetic_ciciot_csv(data_dir / f"part_{g:02d}.csv", n_rows=12)

    out1 = tmp_path / "out1"
    out2 = tmp_path / "out2"
    cfg_path = ML_DIR / "configs" / "ciciot2023_prepare.yaml"

    args1 = parse_args([
        "--task", "prepare",
        "--config", str(cfg_path),
        "--data-dir", str(data_dir),
        "--output-dir", str(out1),
        "--seed", "42",
        "--threads", "2",
    ])
    assert run_pipeline(args1) == 0

    args2 = parse_args([
        "--task", "prepare",
        "--config", str(cfg_path),
        "--data-dir", str(data_dir),
        "--output-dir", str(out2),
        "--seed", "42",
        "--threads", "2",
    ])
    assert run_pipeline(args2) == 0

    m1 = json.loads((out1 / "splits" / "splits_manifest.json").read_text(encoding="utf-8"))
    m2 = json.loads((out2 / "splits" / "splits_manifest.json").read_text(encoding="utf-8"))

    assert m1["leakage_audit"]["passed"] is True
    assert m1["leakage_audit"]["cross_split_duplicate_hashes"] == 0
    assert m1["leakage_audit"]["cross_split_group_overlaps"] == 0

    # Deterministic rerun produces identical split SHA-256 hashes
    for split_name in ["train", "validation", "calibration", "test"]:
        assert m1["splits"][split_name]["sha256"] == m2["splits"][split_name]["sha256"]

    # Ensure identifier src_ip was dropped from parquet output
    train_df = pd.read_parquet(out1 / "splits" / "train.parquet")
    assert "src_ip" not in train_df.columns


def test_ciciot2023_streams_directly_from_zip(tmp_path: Path):
    import zipfile

    raw_dir = tmp_path / "zip_input"
    raw_dir.mkdir()
    csv_tmp = tmp_path / "tmp_csvs"
    csv_tmp.mkdir()
    for g in range(4):
        _write_synthetic_ciciot_csv(csv_tmp / f"part_{g:02d}.csv", n_rows=10)

    with zipfile.ZipFile(raw_dir / "CSV.zip", "w") as zf:
        for f in sorted(csv_tmp.glob("*.csv")):
            zf.write(f, arcname=f"CSV/{f.name}")

    out_dir = tmp_path / "zip_out"
    cfg_path = ML_DIR / "configs" / "ciciot2023_prepare.yaml"
    args = parse_args([
        "--task", "smoke",
        "--config", str(cfg_path),
        "--data-dir", str(raw_dir),
        "--output-dir", str(out_dir),
        "--seed", "42",
        "--threads", "2",
    ])
    assert run_pipeline(args) == 0
    m = json.loads((out_dir / "splits" / "splits_manifest.json").read_text(encoding="utf-8"))
    assert m["leakage_audit"]["passed"] is True


def test_ciciot2023_per_attack_csv_without_label_column(tmp_path: Path):
    import zipfile

    raw_dir = tmp_path / "zip_nolabel"
    raw_dir.mkdir()
    csv_tmp = tmp_path / "tmp_nolabel"
    csv_tmp.mkdir()
    for name in ["Backdoor_Malware.pcap.csv", "BenignTraffic.pcap.csv", "DDoS-SYN_Flood1.pcap.csv", "Mirai-greeth_flood.pcap.csv"]:
        df = pd.DataFrame([
            {"flow_duration": 0.1 + i * 0.01, "Header_Length": 64, "Protocol Type": 6, "Rate": 50 + i,
             "fin_flag_number": 0, "syn_flag_number": 1, "rst_flag_number": 0, "ack_flag_number": 1,
             "syn_count": 1, "ack_count": 2, "Tot sum": 256, "AVG": 64, "IAT": 0.01, "Number": 4}
            for i in range(6)
        ])
        df.to_csv(csv_tmp / name, index=False)

    with zipfile.ZipFile(raw_dir / "CSV.zip", "w") as zf:
        for f in sorted(csv_tmp.glob("*.csv")):
            zf.write(f, arcname=f"CSV/{f.name}")

    out_dir = tmp_path / "out_nolabel"
    cfg_path = ML_DIR / "configs" / "ciciot2023_prepare.yaml"
    args = parse_args([
        "--task", "prepare",
        "--config", str(cfg_path),
        "--data-dir", str(raw_dir),
        "--output-dir", str(out_dir),
        "--seed", "42",
        "--threads", "2",
    ])
    assert run_pipeline(args) == 0
    eda = json.loads((out_dir / "eda_report.json").read_text(encoding="utf-8"))
    assert "Backdoor" in eda["canonical_family_distribution"]
    assert "Benign" in eda["canonical_family_distribution"]
    assert "DDoS" in eda["canonical_family_distribution"]


