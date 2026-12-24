"""KavachX V2 CLI entrypoint for Phase 01 (prepare/validate/smoke) and Phase 02 (train/tune/calibrate/evaluate)."""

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
    parser.add_argument(
        "--task",
        required=True,
        choices=["prepare", "validate", "smoke", "train", "tune", "calibrate", "evaluate", "phase2_all", "phase5_7_unified"],
    )
    parser.add_argument("--config", required=True, help="Path to YAML config")
    parser.add_argument("--data-dir", required=True, help="Mounted dataset input directory")
    parser.add_argument("--output-dir", required=True, help="Output directory for manifests, models, and metrics")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--device", default="cpu", choices=["cpu", "gpu"])
    parser.add_argument("--threads", type=int, default=8)
    parser.add_argument("--resume", action="store_true", help="Resume from completed stages/Optuna trials if present")
    parser.add_argument("--target-task", default="both", choices=["binary", "multiclass", "both"])
    parser.add_argument("--model-family", default=None, help="Specific family for tune/calibrate (e.g. lightgbm)")
    parser.add_argument("--n-trials", type=int, default=None, help="Optuna trial budget override")
    parser.add_argument("--max-train-rows", type=int, default=None, help="Optional cap on training rows")
    parser.add_argument("--max-eval-rows", type=int, default=None, help="Optional cap on eval rows")
    parser.add_argument("--smoke", action="store_true", help="Run fast smoke subsample for Phase 02")
    return parser.parse_args(argv)


def _resolve_dirs(args: argparse.Namespace):
    data_dir = Path(args.data_dir)
    if not data_dir.exists():
        data_dir = Path.cwd()
    else:
        data_dir = data_dir.resolve()

    raw_out = Path(args.output_dir)
    if raw_out.is_absolute() and len(raw_out.parts) > 1 and raw_out.parts[1] != "workspace" and not Path("/" + raw_out.parts[1]).exists():
        rel_parts = raw_out.parts[2:] if len(raw_out.parts) > 2 else ("run",)
        output_dir = (Path.cwd() / "outputs").joinpath(*rel_parts).resolve()
    else:
        output_dir = raw_out.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    return data_dir, output_dir


def run_pipeline(args: argparse.Namespace) -> int:
    t_start = time.perf_counter()
    os.environ["OMP_NUM_THREADS"] = str(args.threads)

    with open(args.config, "r", encoding="utf-8") as f:
        cfg: Dict[str, Any] = yaml.safe_load(f)

    data_dir, output_dir = _resolve_dirs(args)
    dataset_name = cfg.get("dataset", "ciciot2023")

    # ── Phase 01 tasks ─────────────────────────────────────────────────────────
    if args.task == "validate":
        feature_contract, _ = load_contracts()
        manifest = build_data_manifest(
            data_dir=data_dir,
            dataset_name=dataset_name,
            source_url=cfg.get("source_url", ""),
            license_name=cfg.get("license", ""),
            expected_checksums=cfg.get("expected_checksums"),
        )
        write_json_atomic(output_dir / "data_manifest.json", manifest)
        return 1 if manifest["checksum_mismatches"] else 0

    if args.task in ("prepare", "smoke"):
        parquet_dir = output_dir / "parquet"
        splits_dir = output_dir / "splits"
        max_chunks = 2 if args.task == "smoke" else cfg.get("max_chunks")
        chunk_size = int(cfg.get("chunk_size", 100_000))

        manifest = build_data_manifest(
            data_dir=data_dir,
            dataset_name=dataset_name,
            source_url=cfg.get("source_url", ""),
            license_name=cfg.get("license", ""),
            expected_checksums=cfg.get("expected_checksums"),
        )
        write_json_atomic(output_dir / "data_manifest.json", manifest)
        if manifest["checksum_mismatches"]:
            return 1

        if args.resume and parquet_dir.exists() and list(parquet_dir.glob("*.parquet")):
            adapter_stats = {"resumed": True}
        elif dataset_name == "ciciot2023":
            adapter_stats = process_ciciot2023_directory(data_dir, parquet_dir, chunk_size=chunk_size, max_chunks=max_chunks)
        elif dataset_name == "ton_iot_network":
            adapter_stats = process_ton_iot_network_directory(data_dir, parquet_dir, chunk_size=chunk_size, max_chunks=max_chunks)
        else:
            raise ValueError(f"Unsupported dataset: {dataset_name}")

        if _STOP_REQUESTED:
            return 130
        eda_report = run_eda(parquet_dir, output_dir)
        if _STOP_REQUESTED:
            return 130
        splits_manifest = create_deterministic_splits(parquet_dir, splits_dir, seed=args.seed)

        run_manifest = {
            "task": args.task,
            "dataset": dataset_name,
            "seed": args.seed,
            "device": args.device,
            "threads": args.threads,
            "elapsed_sec": round(time.perf_counter() - t_start, 3),
            "completed_at_utc": datetime.now(timezone.utc).isoformat(),
            "adapter_stats": adapter_stats,
            "eda_total_rows": eda_report["total_rows"],
            "leakage_audit_passed": splits_manifest["leakage_audit"]["passed"],
        }
        write_json_atomic(output_dir / "run_manifest.json", run_manifest)
        return 0 if splits_manifest["leakage_audit"]["passed"] else 1

    # ── Phase 02 tasks (imported lazily so Phase 01 doesn't require ML libs) ─
    from kavachx_ml.training import calibrate_and_evaluate, train_baselines, tune_with_optuna

    tasks_to_run = ["binary", "multiclass"] if args.target_task == "both" else [args.target_task]
    max_train = 100_000 if args.smoke else (args.max_train_rows or cfg.get("max_train_rows"))
    max_eval = 50_000 if args.smoke else (args.max_eval_rows or cfg.get("max_eval_rows"))
    families = cfg.get("families", ["majority", "logreg", "rf", "lightgbm", "xgboost"])

    phase2_summary: Dict[str, Any] = {}

    if args.task == "train":
        for t_name in tasks_to_run:
            if _STOP_REQUESTED:
                return 130
            phase2_summary[t_name] = train_baselines(
                data_dir=data_dir,
                output_dir=output_dir,
                target_task=t_name,
                families=families,
                seed=args.seed,
                threads=args.threads,
                device=args.device,
                max_train_rows=max_train,
                max_eval_rows=max_eval,
            )

    elif args.task == "tune":
        tune_families = [args.model_family] if args.model_family else cfg.get("tune_families", ["lightgbm", "xgboost"])
        n_trials = args.n_trials or int(cfg.get("n_trials", 20))
        for t_name in tasks_to_run:
            phase2_summary[t_name] = {}
            for fam in tune_families:
                if _STOP_REQUESTED:
                    return 130
                phase2_summary[t_name][fam] = tune_with_optuna(
                    data_dir=data_dir,
                    output_dir=output_dir,
                    target_task=t_name,
                    family=fam,
                    n_trials=n_trials,
                    seed=args.seed,
                    threads=args.threads,
                    device=args.device,
                    max_train_rows=max_train,
                    max_eval_rows=max_eval,
                )

    elif args.task in ("calibrate", "evaluate"):
        fam = args.model_family or cfg.get("champion_family", "lightgbm")
        for t_name in tasks_to_run:
            art_path = output_dir / "models" / t_name / f"{fam}_seed{args.seed}.joblib"
            if not art_path.exists():
                raise FileNotFoundError(f"Trained model artifact not found: {art_path}")
            phase2_summary[t_name] = calibrate_and_evaluate(
                data_dir=data_dir,
                output_dir=output_dir,
                target_task=t_name,
                model_artifact_path=art_path,
                seed=args.seed,
                max_eval_rows=max_eval,
            )

    elif args.task == "phase5_7_unified":
        from kavachx_ml.phase5_7_unified import run_phase5_7_unified

        run_phase5_7_unified(
            data_dir=data_dir,
            output_dir=output_dir,
            threads=args.threads,
            seed=args.seed,
            max_train_rows=args.max_train_rows or cfg.get("max_train_rows", 1_500_000),
            max_eval_rows=args.max_eval_rows or cfg.get("max_eval_rows", 500_000),
            replication_seeds=cfg.get("replication_seeds", [42, 43, 44]),
            alpha=float(cfg.get("conformal_alpha", 0.05)),
        )

    elif args.task == "phase2_all":
        tune_families = cfg.get("tune_families", ["lightgbm", "xgboost"])
        n_trials = args.n_trials or int(cfg.get("n_trials", 20))
        fam_champ = args.model_family or cfg.get("champion_family", "lightgbm")
        for t_name in tasks_to_run:
            if _STOP_REQUESTED:
                return 130
            train_baselines(
                data_dir=data_dir,
                output_dir=output_dir,
                target_task=t_name,
                families=families,
                seed=args.seed,
                threads=args.threads,
                device=args.device,
                max_train_rows=max_train,
                max_eval_rows=max_eval,
            )
            for tfam in tune_families:
                if _STOP_REQUESTED:
                    return 130
                tune_with_optuna(
                    data_dir=data_dir,
                    output_dir=output_dir,
                    target_task=t_name,
                    family=tfam,
                    n_trials=n_trials,
                    seed=args.seed,
                    threads=args.threads,
                    device=args.device,
                    max_train_rows=max_train,
                    max_eval_rows=max_eval,
                )
            art_path = output_dir / "models" / t_name / f"{fam_champ}_seed{args.seed}.joblib"
            phase2_summary[t_name] = calibrate_and_evaluate(
                data_dir=data_dir,
                output_dir=output_dir,
                target_task=t_name,
                model_artifact_path=art_path,
                seed=args.seed,
                max_eval_rows=max_eval,
            )

    elif args.task == "phase5_7_unified":
        from kavachx_ml.phase5_7_unified import run_phase5_7_unified

        run_phase5_7_unified(
            data_dir=data_dir,
            output_dir=output_dir,
            threads=args.threads,
            seed=args.seed,
            max_train_rows=args.max_train_rows or cfg.get("max_train_rows", 1_500_000),
            max_eval_rows=args.max_eval_rows or cfg.get("max_eval_rows", 500_000),
            replication_seeds=cfg.get("replication_seeds", [42, 43, 44]),
            alpha=float(cfg.get("conformal_alpha", 0.05)),
        )

    run_manifest = {
        "task": args.task,
        "dataset": dataset_name,
        "seed": args.seed,
        "device": args.device,
        "threads": args.threads,
        "smoke": args.smoke,
        "elapsed_sec": round(time.perf_counter() - t_start, 3),
        "completed_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    write_json_atomic(output_dir / "run_manifest.json", run_manifest)
    logger.info("Task '%s' completed in %.2fs.", args.task, run_manifest["elapsed_sec"])
    return 0


def main():
    try:
        args = parse_args()
        sys.exit(run_pipeline(args))
    except Exception as exc:
        logger.exception("Pipeline failed: %s", exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
