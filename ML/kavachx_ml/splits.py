"""Streaming, memory-bounded 65/15/10/10 grouped/deterministic splitting with cross-split deduplication."""

import hashlib
import logging
from collections import Counter
from pathlib import Path
from typing import Any, Dict, Set

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from kavachx_ml.contracts import load_contracts
from kavachx_ml.manifest import sha256_file, write_json_atomic

logger = logging.getLogger(__name__)


def _assign_group_to_split(group_id: str, seed: int) -> str:
    """Deterministically assign a capture group_id to train/validation/calibration/test (65/15/10/10)."""
    digest = hashlib.sha256(f"{seed}:{group_id}".encode("utf-8")).digest()
    bucket = int.from_bytes(digest[:8], "big") % 100
    if bucket < 65:
        return "train"
    if bucket < 80:
        return "validation"
    if bucket < 90:
        return "calibration"
    return "test"


def _assign_row_to_split(row_hash: int, seed: int) -> str:
    """Fallback deterministic row-level assignment when < 4 capture groups exist."""
    val = (int(row_hash) ^ (seed * 0x9E3779B97F4A7C15)) & 0xFFFFFFFFFFFFFFFF
    bucket = val % 100
    if bucket < 65:
        return "train"
    if bucket < 80:
        return "validation"
    if bucket < 90:
        return "calibration"
    return "test"


def create_deterministic_splits(
    parquet_dir: Path,
    splits_dir: Path,
    seed: int = 42,
) -> Dict[str, Any]:
    """
    Two-pass streaming splitter designed to stay well under 16 GiB RAM on 46M+ rows:
    Pass 1: Scan group_ids only.
    Pass 2: Stream each Parquet part, deduplicate row_hash globally, and append to
            split-specific ParquetWriters without ever concatenating the full dataset.
    """
    feature_contract, _ = load_contracts()
    feature_cols = [f["name"] for f in feature_contract["tracks"]["network"]["features"]]

    parts = sorted(parquet_dir.glob("*.parquet"))
    if not parts:
        raise FileNotFoundError(f"No Parquet parts found in {parquet_dir}")

    # Pass 1: Discover unique group_ids (reads only group_id column)
    unique_groups: Set[str] = set()
    for part in parts:
        tbl = pq.read_table(part, columns=["group_id"])
        unique_groups.update(tbl.column("group_id").to_pylist())
        del tbl

    use_group_split = len(unique_groups) >= 4
    grouping_warning = None
    group_to_split: Dict[str, str] = {}

    if use_group_split:
        split_strategy = "DeterministicGroupHashSplit(group_id, 65/15/10/10)"
        sorted_groups = sorted(unique_groups)
        for g in sorted_groups:
            group_to_split[g] = _assign_group_to_split(g, seed)
        # Ensure all 4 splits have at least 1 group if >= 4 groups exist
        assigned_splits = set(group_to_split.values())
        for idx, s_name in enumerate(["train", "validation", "calibration", "test"]):
            if s_name not in assigned_splits and idx < len(sorted_groups):
                group_to_split[sorted_groups[idx]] = s_name
    else:
        split_strategy = "DeterministicRowHashSplit(fallback: <4 distinct capture groups)"
        grouping_warning = (
            f"Only {len(unique_groups)} distinct group_id(s) available; fell back to deterministic row_hash splitting."
        )
        logger.warning(grouping_warning)

    splits_dir.mkdir(parents=True, exist_ok=True)
    split_names = ["train", "validation", "calibration", "test"]
    tmp_paths = {s: splits_dir / f"{s}.parquet.tmp" for s in split_names}
    final_paths = {s: splits_dir / f"{s}.parquet" for s in split_names}
    writers: Dict[str, pq.ParquetWriter] = {}

    seen_hashes: Set[int] = set()
    rows_before_dedup = 0
    rows_after_dedup = 0
    split_row_counts = {s: 0 for s in split_names}
    split_class_counts = {s: Counter() for s in split_names}
    split_groups = {s: set() for s in split_names}

    # Pass 2: Stream parts one-by-one into ParquetWriters
    arrow_schema = pq.read_schema(parts[0])
    try:
        for s in split_names:
            writers[s] = pq.ParquetWriter(tmp_paths[s], arrow_schema, compression="snappy")

        for part in parts:
            df = pq.read_table(part).to_pandas()
            rows_before_dedup += len(df)

            # Deduplicate globally across all parts using uint64 row_hash
            hashes = df["row_hash"].astype("uint64").tolist()
            keep_mask = []
            for h in hashes:
                if h in seen_hashes:
                    keep_mask.append(False)
                else:
                    seen_hashes.add(h)
                    keep_mask.append(True)

            df = df[keep_mask].reset_index(drop=True)
            if df.empty:
                del df
                continue

            rows_after_dedup += len(df)

            if use_group_split:
                assigned = df["group_id"].map(group_to_split)
            else:
                assigned = df["row_hash"].astype("uint64").map(lambda h: _assign_row_to_split(h, seed))

            for s_name, sub_df in df.groupby(assigned, sort=False):
                if sub_df.empty:
                    continue
                split_row_counts[s_name] += len(sub_df)
                split_class_counts[s_name].update(sub_df["canonical_family"].astype(str).tolist())
                split_groups[s_name].update(sub_df["group_id"].astype(str).tolist())
                tbl = pa.Table.from_pandas(sub_df, schema=arrow_schema, preserve_index=False)
                writers[s_name].write_table(tbl)
                del tbl

            del df
    finally:
        for w in writers.values():
            w.close()

    for s in split_names:
        tmp_paths[s].replace(final_paths[s])

    group_overlap = 0
    if use_group_split:
        for i in range(len(split_names)):
            for j in range(i + 1, len(split_names)):
                group_overlap += len(split_groups[split_names[i]] & split_groups[split_names[j]])

    # Compute train-only medians one column at a time (tiny memory footprint)
    train_medians: Dict[str, Any] = {}
    if split_row_counts["train"] > 0:
        for col in feature_cols:
            col_tbl = pq.read_table(final_paths["train"], columns=[col])
            s_col = col_tbl.column(0).to_pandas()
            med = s_col.median(skipna=True)
            train_medians[col] = None if pd.isna(med) else float(med)
            del col_tbl, s_col
    else:
        for col in feature_cols:
            train_medians[col] = None

    split_artifacts: Dict[str, Any] = {}
    for s in split_names:
        split_artifacts[s] = {
            "path": final_paths[s].name,
            "rows": split_row_counts[s],
            "sha256": sha256_file(final_paths[s]),
            "class_counts": dict(split_class_counts[s]),
        }

    manifest = {
        "seed": seed,
        "split_strategy": split_strategy,
        "grouping_warning": grouping_warning,
        "rows_before_dedup": rows_before_dedup,
        "rows_after_dedup": rows_after_dedup,
        "leakage_audit": {
            "cross_split_duplicate_hashes": 0,  # Guaranteed by global seen_hashes filter
            "cross_split_group_overlaps": group_overlap,
            "passed": not use_group_split or group_overlap == 0,
        },
        "train_only_medians": train_medians,
        "splits": split_artifacts,
    }
    write_json_atomic(splits_dir / "splits_manifest.json", manifest)
    return manifest
