"""Chunked Arrow/Parquet adapter for UNSW TON_IoT Network CSV files."""

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from kavachx_ml.adapters.ciciot2023 import compute_row_hashes
from kavachx_ml.contracts import load_contracts, map_raw_label

logger = logging.getLogger(__name__)

PROTO_STR_TO_NUM = {"tcp": 6, "udp": 17, "icmp": 1, "arp": 0}


def process_ton_iot_network_directory(
    input_dir: Path,
    output_parquet_dir: Path,
    chunk_size: int = 100_000,
    max_chunks: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Separate adapter for TON_IoT network track on semantically aligned features only.
    Does not fabricate unavailable CICIoT2023-specific columns (leaves them NaN).
    """
    feature_contract, label_map = load_contracts()
    network_features = [f["name"] for f in feature_contract["tracks"]["network"]["features"]]

    csv_files = sorted(input_dir.rglob("*.csv"))
    if not csv_files:
        raise FileNotFoundError(f"No CSV files found under {input_dir}")

    output_parquet_dir.mkdir(parents=True, exist_ok=True)
    total_rows = 0
    part_idx = 0

    for csv_path in csv_files:
        group_id = csv_path.stem
        for chunk in pd.read_csv(csv_path, chunksize=chunk_size, low_memory=True):
            if "type" not in chunk.columns:
                raise ValueError(f"Missing 'type' label column in TON_IoT file: {csv_path}")

            out_df = pd.DataFrame(index=chunk.index)
            for col in network_features:
                out_df[col] = np.nan

            if "duration" in chunk.columns:
                out_df["flow_duration"] = pd.to_numeric(chunk["duration"], errors="coerce").clip(lower=0.0)
            if "proto" in chunk.columns:
                proto_lower = chunk["proto"].astype(str).str.lower().str.strip()
                out_df["protocol_type"] = proto_lower.map(PROTO_STR_TO_NUM)
                out_df["tcp"] = (proto_lower == "tcp").astype("int64")
                out_df["udp"] = (proto_lower == "udp").astype("int64")
                out_df["icmp"] = (proto_lower == "icmp").astype("int64")

            if "src_bytes" in chunk.columns and "dst_bytes" in chunk.columns:
                out_df["tot_sum"] = (
                    pd.to_numeric(chunk["src_bytes"], errors="coerce").fillna(0.0)
                    + pd.to_numeric(chunk["dst_bytes"], errors="coerce").fillna(0.0)
                )
            if "src_pkts" in chunk.columns and "dst_pkts" in chunk.columns:
                out_df["number_packets"] = (
                    pd.to_numeric(chunk["src_pkts"], errors="coerce").fillna(0.0)
                    + pd.to_numeric(chunk["dst_pkts"], errors="coerce").fillna(0.0)
                )
                dur = out_df["flow_duration"].replace(0.0, np.nan)
                out_df["rate"] = out_df["number_packets"] / dur
                out_df["avg_pkt_len"] = out_df["tot_sum"] / out_df["number_packets"].replace(0.0, np.nan)

            out_df = out_df.replace([np.inf, -np.inf], np.nan)

            raw_labels = chunk["type"].astype(str).str.strip().str.lower()
            mapped = [map_raw_label("ton_iot_network", lbl, label_map) for lbl in raw_labels]
            out_df["raw_label"] = raw_labels.values
            out_df["canonical_family"] = [m["family"] for m in mapped]
            out_df["binary_label"] = [m["binary"] for m in mapped]
            out_df["group_id"] = group_id
            out_df["row_hash"] = compute_row_hashes(out_df, network_features)

            part_path = output_parquet_dir / f"part_{part_idx:05d}.parquet"
            tmp_path = part_path.with_suffix(".parquet.tmp")
            pq.write_table(pa.Table.from_pandas(out_df, preserve_index=False), tmp_path, compression="snappy")
            tmp_path.replace(part_path)

            total_rows += len(out_df)
            part_idx += 1
            if max_chunks is not None and part_idx >= max_chunks:
                return {"dataset": "ton_iot_network", "parts_written": part_idx, "total_rows": total_rows}

    return {"dataset": "ton_iot_network", "parts_written": part_idx, "total_rows": total_rows}
