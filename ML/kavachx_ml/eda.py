"""Chunked Parquet EDA, missingness, duplicate, and data-quality reporter."""

from collections import Counter
from pathlib import Path
from typing import Any, Dict, List

import pyarrow.parquet as pq

from kavachx_ml.contracts import load_contracts
from kavachx_ml.manifest import write_json_atomic


def run_eda(parquet_dir: Path, output_dir: Path) -> Dict[str, Any]:
    feature_contract, _ = load_contracts()
    feature_cols = [f["name"] for f in feature_contract["tracks"]["network"]["features"]]

    parts = sorted(parquet_dir.glob("*.parquet"))
    if not parts:
        raise FileNotFoundError(f"No Parquet parts found in {parquet_dir}")

    total_rows = 0
    seen_hashes = set()
    family_counts: Counter = Counter()
    raw_label_counts: Counter = Counter()
    binary_counts: Counter = Counter()
    null_counts: Dict[str, int] = {c: 0 for c in feature_cols}

    for part in parts:
        df = pq.read_table(part).to_pandas()
        total_rows += len(df)
        seen_hashes.update(df["row_hash"].astype("uint64").tolist())
        family_counts.update(df["canonical_family"].astype(str).tolist())
        raw_label_counts.update(df["raw_label"].astype(str).tolist())
        binary_counts.update(df["binary_label"].astype(int).tolist())
        for col in feature_cols:
            if col in df.columns:
                null_counts[col] += int(df[col].isna().sum())
            else:
                null_counts[col] += len(df)
        del df

    unique_rows = len(seen_hashes)
    exact_duplicates = max(0, total_rows - unique_rows)
    missingness_pct = {
        col: round((cnt / total_rows) * 100.0, 4) if total_rows > 0 else 0.0
        for col, cnt in null_counts.items()
    }

    report = {
        "total_rows": total_rows,
        "unique_row_hashes": unique_rows,
        "exact_duplicate_rows": exact_duplicates,
        "duplicate_rate_pct": round((exact_duplicates / total_rows) * 100.0, 4) if total_rows > 0 else 0.0,
        "binary_distribution": {str(k): v for k, v in sorted(binary_counts.items())},
        "canonical_family_distribution": dict(family_counts.most_common()),
        "raw_label_distribution": dict(raw_label_counts.most_common()),
        "feature_missingness_pct": missingness_pct,
    }

    write_json_atomic(output_dir / "eda_report.json", report)

    md_lines: List[str] = [
        "# KavachX Phase 01 — EDA & Data Quality Report",
        "",
        f"- **Total Rows:** {total_rows}",
        f"- **Unique Row Hashes:** {unique_rows}",
        f"- **Exact Duplicate Rows:** {exact_duplicates} ({report['duplicate_rate_pct']}%)",
        "",
        "## Canonical Family Distribution",
        "| Family | Count |",
        "| :--- | ---: |",
    ]
    for fam, cnt in family_counts.most_common():
        md_lines.append(f"| {fam} | {cnt} |")

    md_lines.extend(["", "## Feature Missingness (%)", "| Feature | Missing % |", "| :--- | ---: |"])
    for col, pct in missingness_pct.items():
        md_lines.append(f"| `{col}` | {pct}% |")

    md_path = output_dir / "eda_report.md"
    md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    return report
