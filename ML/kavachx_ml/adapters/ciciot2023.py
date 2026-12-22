"""Chunked Arrow/Parquet adapter for UNB CICIoT2023 CSV or ZIP-archived CSV files."""

import logging
import re
import zipfile
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from kavachx_ml.contracts import load_contracts, map_raw_label

logger = logging.getLogger(__name__)

# Normalized (lowercase, underscores) CICIoT2023 CSV column -> canonical network contract column
CICIOT2023_COLUMN_MAP: Dict[str, str] = {
    "flow_duration": "flow_duration",
    "duration": "flow_duration",
    "header_length": "header_length",
    "protocol_type": "protocol_type",
    "rate": "rate",
    "srate": "srate",
    "drate": "drate",
    "fin_flag_number": "fin_flag_number",
    "syn_flag_number": "syn_flag_number",
    "rst_flag_number": "rst_flag_number",
    "psh_flag_number": "psh_flag_number",
    "ack_flag_number": "ack_flag_number",
    "ack_count": "ack_count",
    "syn_count": "syn_count",
    "fin_count": "fin_count",
    "rst_count": "rst_count",
    "http": "http",
    "https": "https",
    "dns": "dns",
    "ssh": "ssh",
    "tcp": "tcp",
    "udp": "udp",
    "arp": "arp",
    "icmp": "icmp",
    "tot_sum": "tot_sum",
    "min": "min_pkt_len",
    "max": "max_pkt_len",
    "avg": "avg_pkt_len",
    "std": "std_pkt_len",
    "iat": "iat",
    "number": "number_packets",
}


def _infer_label_from_path(rel_path: str, raw_to_canonical: Dict[str, str]) -> str:
    """Derive raw label from CICIoT2023 per-attack filename/folder when no label column exists."""
    p = Path(rel_path)
    if p.parent.name in raw_to_canonical:
        return p.parent.name
    stem = p.name
    for ext in (".csv", ".pcap"):
        if stem.lower().endswith(ext):
            stem = stem[: -len(ext)]
    if stem in raw_to_canonical:
        return stem
    stem_no_digits = re.sub(r"\d+$", "", stem)
    if stem_no_digits in raw_to_canonical:
        return stem_no_digits
    return stem


def compute_row_hashes(df: pd.DataFrame, feature_cols: List[str]) -> pd.Series:
    """Deterministic SHA-256 hash of canonical feature values for cross-split deduplication."""
    rounded = df[feature_cols].fillna(-999999.0).round(6)
    return pd.util.hash_pandas_object(rounded, index=False).astype("uint64").astype(str)


def _find_files(root: Path, ext: str) -> List[Path]:
    import os
    matches: List[Path] = []
    if not root.exists():
        return matches
    for dirpath, _, filenames in os.walk(root, followlinks=True):
        for fname in filenames:
            if fname.lower().endswith(ext):
                matches.append(Path(dirpath) / fname)
    return sorted(matches)


def _iter_csv_chunks(input_dir: Path, chunk_size: int) -> Iterator[Tuple[str, pd.DataFrame]]:
    """Yield (group_id, chunk_df) from loose .csv files or .csv entries inside .zip archives."""
    csv_files = _find_files(input_dir, ".csv")
    zip_files = [z for z in _find_files(input_dir, ".zip") if not z.name.startswith("kavachx_")]

    # Fallback: miniHPC links dataset files into the job workspace (/workspace/CSV.zip)
    if not csv_files and not zip_files:
        cwd = Path.cwd()
        if cwd.exists():
            for p in sorted(cwd.iterdir()):
                name_l = p.name.lower()
                if name_l.startswith("kavachx_"):
                    continue
                if p.is_dir():
                    csv_files.extend(_find_files(p, ".csv"))
                    zip_files.extend(_find_files(p, ".zip"))
                elif p.is_file():
                    if name_l.endswith(".csv"):
                        csv_files.append(p)
                    elif name_l.endswith(".zip"):
                        zip_files.append(p)

    if csv_files:
        for csv_path in csv_files:
            group_id = str(csv_path)
            for chunk in pd.read_csv(csv_path, chunksize=chunk_size, low_memory=True):
                yield group_id, chunk
        return

    if not zip_files:
        import os
        cwd_details = {}
        for p in sorted(Path.cwd().iterdir()):
            if "csv" in p.name.lower() or "zip" in p.name.lower():
                cwd_details[p.name] = {
                    "exists": p.exists(),
                    "is_file": p.is_file(),
                    "is_dir": p.is_dir(),
                    "is_symlink": p.is_symlink(),
                    "readlink": os.readlink(p) if p.is_symlink() else None,
                }
        diag = {
            str(input_dir): (sorted(p.name for p in input_dir.iterdir()) if input_dir.exists() else "MISSING"),
            "cwd_dataset_entries": cwd_details,
        }
        raise FileNotFoundError(f"No CSV or dataset ZIP files found. Inspected: {diag}")

    found_csv_in_zip = False
    for zpath in zip_files:
        if zpath.is_symlink() and not zpath.exists():
            import os
            target = os.readlink(zpath)
            raise FileNotFoundError(
                f"Dataset '{zpath}' is a broken symlink inside the sandbox pointing to '{target}', "
                f"which is not mounted/accessible inside bubblewrap (bwrap). "
                f"Please contact miniHPC admin or mount the dataset cache path inside bwrap."
            )
        with zipfile.ZipFile(zpath, "r") as zf:
            members = sorted(
                m for m in zf.namelist()
                if m.lower().endswith(".csv") and not m.startswith("__MACOSX/")
            )
            for member in members:
                found_csv_in_zip = True
                group_id = member
                with zf.open(member, "r") as fh:
                    for chunk in pd.read_csv(fh, chunksize=chunk_size, low_memory=True):
                        yield group_id, chunk

    if not found_csv_in_zip:
        raise FileNotFoundError(f"No CSV entries found inside ZIP files under {input_dir}")


def process_ciciot2023_directory(
    input_dir: Path,
    output_parquet_dir: Path,
    chunk_size: int = 100_000,
    max_chunks: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Streams CICIoT2023 CSV files (loose or inside .zip) in chunks, normalizes to canonical
    network contract, preserves raw labels, maps to canonical families, and writes Parquet parts.
    """
    feature_contract, label_map = load_contracts()
    network_features = [f["name"] for f in feature_contract["tracks"]["network"]["features"]]
    dropped_ids = set(feature_contract["tracks"]["network"]["dropped_identifiers_and_proxies"])

    output_parquet_dir.mkdir(parents=True, exist_ok=True)
    total_rows = 0
    part_idx = 0
    written_parts: List[str] = []
    seen_groups = set()

    raw_to_canonical = label_map.get("datasets", {}).get("ciciot2023", {}).get("raw_to_canonical", {})

    for source_path, chunk in _iter_csv_chunks(input_dir, chunk_size):
        group_id = Path(source_path).stem
        seen_groups.add(group_id)
        # Drop identifiers/proxies if present
        cols_to_drop = [c for c in chunk.columns if c in dropped_ids]
        if cols_to_drop:
            chunk = chunk.drop(columns=cols_to_drop)

        # Extract raw label from column if present, otherwise infer from per-attack filename/folder
        label_col = "label" if "label" in chunk.columns else ("Label" if "Label" in chunk.columns else None)
        if label_col is not None:
            raw_labels = chunk[label_col].astype(str).str.strip()
        else:
            inferred_lbl = _infer_label_from_path(source_path, raw_to_canonical)
            raw_labels = pd.Series([inferred_lbl] * len(chunk), index=chunk.index)

        # Case-insensitive & whitespace/underscore-normalized column matching
        rename_map = {}
        for orig_col in chunk.columns:
            norm_col = str(orig_col).strip().lower().replace(" ", "_")
            if norm_col in CICIOT2023_COLUMN_MAP:
                rename_map[orig_col] = CICIOT2023_COLUMN_MAP[norm_col]
        out_df = chunk[list(rename_map.keys())].rename(columns=rename_map).copy()

        # Ensure all canonical network columns exist as float32 (memory-efficient)
        for col in network_features:
            if col not in out_df.columns:
                out_df[col] = np.nan
            else:
                out_df[col] = pd.to_numeric(out_df[col], errors="coerce").astype("float32")
        out_df = out_df[network_features]

        # Replace +/-inf with NaN for clean downstream imputation on train split only
        out_df = out_df.replace([np.inf, -np.inf], np.nan)

        # Map labels
        mapped = [map_raw_label("ciciot2023", lbl, label_map) for lbl in raw_labels]
        out_df["raw_label"] = raw_labels.values
        out_df["canonical_family"] = [m["family"] for m in mapped]
        out_df["binary_label"] = np.array([m["binary"] for m in mapped], dtype="int8")
        out_df["group_id"] = group_id
        out_df["row_hash"] = pd.util.hash_pandas_object(
            out_df[network_features].fillna(-999999.0).round(5), index=False
        ).astype("uint64")

        part_path = output_parquet_dir / f"part_{part_idx:05d}.parquet"
        tmp_path = part_path.with_suffix(".parquet.tmp")
        table = pa.Table.from_pandas(out_df, preserve_index=False)
        pq.write_table(table, tmp_path, compression="snappy")
        tmp_path.replace(part_path)

        written_parts.append(str(part_path))
        total_rows += len(out_df)
        part_idx += 1

        if max_chunks is not None and part_idx >= max_chunks:
            logger.info("Reached max_chunks=%d; stopping early.", max_chunks)
            return {
                "dataset": "ciciot2023",
                "groups_scanned": len(seen_groups),
                "parts_written": len(written_parts),
                "total_rows": total_rows,
            }

    return {
        "dataset": "ciciot2023",
        "groups_scanned": len(seen_groups),
        "parts_written": len(written_parts),
        "total_rows": total_rows,
    }
