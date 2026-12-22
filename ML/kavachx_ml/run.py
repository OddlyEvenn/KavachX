"""KavachX V2 CLI entrypoint for Phase 01 dataset preparation, validation, and smoke tests."""

import argparse
import logging
import os
import signal
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

import yaml

from kavachx_ml.adapters.ciciot2023 import process_ciciot2023_directory
from kavachx_ml.adapters.ton_iot import process_ton_iot_network_directory
from kavachx_ml.contracts import load_contracts
from kavachx_ml.eda import run_eda
from kavachx_ml.manifest import build_data_manifest, write_json_atomic
from kavachx_ml.splits import create_deterministic_splits

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
)
logger = logging.getLogger("kavachx_ml.run")

_STOP_REQUESTED = False


def _handle_sigterm(signum, frame):
    global _STOP_REQUESTED
    _STOP_REQUESTED = True
    logger.warning("Received signal %s; finishing current step and exiting cleanly.", signum)


signal.signal(signal.SIGTERM, _handle_sigterm)


def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="KavachX V2 ML Pipeline Runner")
    parser.add_argument("--task", required=True, choices=["prepare", "validate", "smoke"])
    parser.add_argument("--config", required=True, help="Path to YAML config")
    parser.add_argument("--data-dir", required=True, help="Mounted dataset input directory")
    parser.add_argument("--output-dir", required=True, help="Output directory for manifests, EDA, and splits")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--device", default="cpu", choices=["cpu", "gpu"])
    parser.add_argument("--threads", type=int, default=8)
    parser.add_argument("--resume", action="store_true", help="Resume from completed stages if present")
    return parser.parse_args(argv)


def run_pipeline(args: argparse.Namespace) -> int:
    t_start = time.perf_counter()
    os.environ["OMP_NUM_THREADS"] = str(args.threads)

    with open(args.config, "r", encoding="utf-8") as f:
        cfg: Dict[str, Any] = yaml.safe_load(f)

    data_dir = Path(args.data_dir)
    if not data_dir.exists():
        data_dir = Path.cwd()
    else:
        data_dir = data_dir.resolve()

    raw_out = Path(args.output_dir)
    # If /outputs is not mounted in sandbox, write to ./outputs/... under workspace
    if raw_out.is_absolute() and not raw_out.parts[1] == "workspace" and not Path("/" + raw_out.parts[1]).exists():
        rel_parts = raw_out.parts[2:] if len(raw_out.parts) > 2 else ("run",)
        output_dir = (Path.cwd() / "outputs").joinpath(*rel_parts).resolve()
    else:
        output_dir = raw_out.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    dataset_name = cfg.get("dataset", "ciciot2023")
    parquet_dir = output_dir / "parquet"
    splits_dir = output_dir / "splits"

    if args.task == "validate":
        feature_contract, label_map = load_contracts()
        manifest = build_data_manifest(
            data_dir=data_dir,
            dataset_name=dataset_name,
            source_url=cfg.get("source_url", ""),
            license_name=cfg.get("license", ""),
            expected_checksums=cfg.get("expected_checksums"),
        )
        write_json_atomic(output_dir / "data_manifest.json", manifest)
        logger.info(
            "Validated %d files (%d bytes), mismatches=%d, contract=%s",
            manifest["file_count"],
            manifest["total_bytes"],
            len(manifest["checksum_mismatches"]),
            feature_contract["schema_version"],
        )
        return 1 if manifest["checksum_mismatches"] else 0

    max_chunks = 2 if args.task == "smoke" else cfg.get("max_chunks")
    chunk_size = int(cfg.get("chunk_size", 100_000))

    # Stage 1: Manifest
    manifest = build_data_manifest(
        data_dir=data_dir,
        dataset_name=dataset_name,
        source_url=cfg.get("source_url", ""),
        license_name=cfg.get("license", ""),
        expected_checksums=cfg.get("expected_checksums"),
    )
    write_json_atomic(output_dir / "data_manifest.json", manifest)
    if manifest["checksum_mismatches"]:
        logger.error("Checksum mismatches detected: %s", manifest["checksum_mismatches"])
        return 1

    if _STOP_REQUESTED:
        return 130

    # Stage 2: Chunked Adapter -> Parquet
    if args.resume and parquet_dir.exists() and list(parquet_dir.glob("*.parquet")):
        logger.info("Resume enabled: reusing existing Parquet parts in %s", parquet_dir)
        adapter_stats = {"resumed": True}
    else:
        if dataset_name == "ciciot2023":
            adapter_stats = process_ciciot2023_directory(
                data_dir, parquet_dir, chunk_size=chunk_size, max_chunks=max_chunks
            )
        elif dataset_name == "ton_iot_network":
            adapter_stats = process_ton_iot_network_directory(
                data_dir, parquet_dir, chunk_size=chunk_size, max_chunks=max_chunks
            )
        else:
            raise ValueError(f"Unsupported dataset in Phase 01: {dataset_name}")

    if _STOP_REQUESTED:
        return 130

    # Stage 3: EDA & Quality Report
    eda_report = run_eda(parquet_dir, output_dir)

    if _STOP_REQUESTED:
        return 130

    # Stage 4: Deterministic Splits & Leakage Audit
    splits_manifest = create_deterministic_splits(parquet_dir, splits_dir, seed=args.seed)

    elapsed_sec = round(time.perf_counter() - t_start, 3)
    run_manifest = {
        "task": args.task,
        "dataset": dataset_name,
        "seed": args.seed,
        "device": args.device,
        "threads": args.threads,
        "elapsed_sec": elapsed_sec,
        "completed_at_utc": datetime.now(timezone.utc).isoformat(),
        "adapter_stats": adapter_stats,
        "eda_total_rows": eda_report["total_rows"],
        "leakage_audit_passed": splits_manifest["leakage_audit"]["passed"],
    }
    write_json_atomic(output_dir / "run_manifest.json", run_manifest)
    logger.info("Phase 01 task '%s' completed in %.2fs.", args.task, elapsed_sec)
    return 0 if splits_manifest["leakage_audit"]["passed"] else 1


def main():
    try:
        args = parse_args()
        code = run_pipeline(args)
        sys.exit(code)
    except Exception as exc:
        logger.exception("Pipeline failed: %s", exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
