"""Phase 02 training, Optuna tuning, calibration, and frozen evaluation pipelines."""

import io
import logging
import os
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import joblib
import numpy as np
import optuna
import pandas as pd
import pyarrow.parquet as pq
from lightgbm import LGBMClassifier
from sklearn.calibration import CalibratedClassifierCV
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import LabelEncoder, StandardScaler
from xgboost import XGBClassifier

from kavachx_ml.contracts import load_contracts
from kavachx_ml.manifest import sha256_file, write_json_atomic
from kavachx_ml.metrics import (
    bootstrap_ci,
    check_promotion_gates,
    compute_binary_metrics,
    compute_multiclass_metrics,
    select_threshold_for_fpr,
)

logger = logging.getLogger("kavachx_ml.training")


def _resolve_split_files(data_dir: Path) -> Dict[str, Any]:
    """Locate train/validation/calibration/test parquet files in dir or inside a .zip."""
    needed = ("train.parquet", "validation.parquet", "calibration.parquet", "test.parquet")
    search_roots = [data_dir]
    if Path.cwd().resolve() != data_dir.resolve():
        search_roots.append(Path.cwd())

    # 1. Loose parquet files
    for root in search_roots:
        if not root.exists():
            continue
        found = {}
        for p in root.rglob("*.parquet"):
            if p.name in needed:
                found[p.name] = p
        if "train.parquet" in found and "validation.parquet" in found:
            return {"mode": "dir", "files": found}

    # 2. Zip archive containing splits/*.parquet
    for root in search_roots:
        if not root.exists():
            continue
        for zp in sorted(root.rglob("*.zip")):
            if zp.name.startswith("kavachx_"):
                continue
            if zp.is_symlink() and not zp.exists():
                continue
            with zipfile.ZipFile(zp, "r") as zf:
                members = {Path(m).name: m for m in zf.namelist() if m.endswith(".parquet")}
                if "train.parquet" in members and "validation.parquet" in members:
                    return {"mode": "zip", "zip_path": zp, "members": members}

    raise FileNotFoundError(f"Could not locate train/validation parquet splits under {data_dir} or workspace")


def _read_split_df(
    locator: Dict[str, Any],
    split_name: str,
    columns: List[str],
    max_rows: Optional[int] = None,
    seed: int = 42,
) -> pd.DataFrame:
    fname = f"{split_name}.parquet"
    if locator["mode"] == "dir":
        tbl = pq.read_table(locator["files"][fname], columns=columns)
    else:
        with zipfile.ZipFile(locator["zip_path"], "r") as zf:
            raw_bytes = zf.read(locator["members"][fname])
        tbl = pq.read_table(io.BytesIO(raw_bytes), columns=columns)

    df = tbl.to_pandas()
    del tbl
    if max_rows is not None and len(df) > max_rows:
        df = df.sample(n=max_rows, random_state=seed).reset_index(drop=True)
    return df


def prepare_training_matrices(
    data_dir: Path,
    target_task: str,
    max_train_rows: Optional[int] = None,
    max_eval_rows: Optional[int] = None,
    seed: int = 42,
) -> Dict[str, Any]:
    """Load train/val splits, drop 100%-missing columns, and fit train-only median imputer."""
    feature_contract, _ = load_contracts()
    all_net_features = [f["name"] for f in feature_contract["tracks"]["network"]["features"]]
    target_col = "binary_label" if target_task == "binary" else "canonical_family"

    locator = _resolve_split_files(data_dir)
    cols_to_read = all_net_features + [target_col]

    train_df = _read_split_df(locator, "train", cols_to_read, max_rows=max_train_rows, seed=seed)
    val_df = _read_split_df(locator, "validation", cols_to_read, max_rows=max_eval_rows, seed=seed)

    # Drop columns that are 100% missing in train (e.g., flow_duration/srate/drate in CICIoT2023 CSV.zip)
    active_features = [c for c in all_net_features if not train_df[c].isna().all()]
    dropped_empty = [c for c in all_net_features if c not in active_features]
    if dropped_empty:
        logger.info("Dropped 100%%-missing columns: %s", dropped_empty)

    imputer = SimpleImputer(strategy="median")
    X_train = imputer.fit_transform(train_df[active_features].astype("float32"))
    X_val = imputer.transform(val_df[active_features].astype("float32"))

    le = None
    if target_task == "binary":
        y_train = train_df[target_col].astype("int64").to_numpy()
        y_val = val_df[target_col].astype("int64").to_numpy()
        class_names = ["Benign", "Attack"]
    else:
        le = LabelEncoder()
        y_train = le.fit_transform(train_df[target_col].astype(str))
        # Filter validation rows to classes seen in train (defensive guard)
        known_mask = val_df[target_col].astype(str).isin(le.classes_)
        if not known_mask.all():
            X_val = X_val[known_mask.to_numpy()]
            val_df = val_df[known_mask].reset_index(drop=True)
        y_val = le.transform(val_df[target_col].astype(str))
        class_names = le.classes_.tolist()

    del train_df, val_df
    return {
        "locator": locator,
        "active_features": active_features,
        "dropped_empty_features": dropped_empty,
        "imputer": imputer,
        "label_encoder": le,
        "class_names": class_names,
        "X_train": X_train,
        "y_train": y_train,
        "X_val": X_val,
        "y_val": y_val,
    }


def _build_estimator(
    family: str,
    target_task: str,
    n_classes: int,
    seed: int,
    threads: int,
    device: str,
    params: Optional[Dict[str, Any]] = None,
):
    p = dict(params or {})
    if family == "majority":
        return DummyClassifier(strategy="most_frequent")
    if family == "logreg":
        return Pipeline([
            ("scaler", StandardScaler()),
            ("clf", LogisticRegression(
                max_iter=p.get("max_iter", 300),
                C=p.get("C", 1.0),
                class_weight="balanced",
                random_state=seed,
            )),
        ])
    if family == "rf":
        return RandomForestClassifier(
            n_estimators=p.get("n_estimators", 100),
            max_depth=p.get("max_depth", 16),
            min_samples_leaf=p.get("min_samples_leaf", 5),
            max_samples=p.get("max_samples", 2_000_000),
            class_weight="balanced_subsample",
            n_jobs=min(threads, 8),
            random_state=seed,
        )
    if family == "lightgbm":
        obj = "binary" if target_task == "binary" else "multiclass"
        return LGBMClassifier(
            objective=obj,
            num_class=None if target_task == "binary" else n_classes,
            n_estimators=p.get("n_estimators", 300),
            learning_rate=p.get("learning_rate", 0.08),
            num_leaves=p.get("num_leaves", 63),
            max_depth=p.get("max_depth", -1),
            subsample=p.get("subsample", 0.8),
            colsample_bytree=p.get("colsample_bytree", 0.8),
            class_weight="balanced",
            n_jobs=threads,
            random_state=seed,
            verbose=-1,
        )
    if family == "xgboost":
        obj = "binary:logistic" if target_task == "binary" else "multi:softprob"
        return XGBClassifier(
            objective=obj,
            num_class=None if target_task == "binary" else n_classes,
            tree_method="hist",
            device="cuda" if device == "gpu" else "cpu",
            n_estimators=p.get("n_estimators", 300),
            learning_rate=p.get("learning_rate", 0.08),
            max_depth=p.get("max_depth", 8),
            subsample=p.get("subsample", 0.8),
            colsample_bytree=p.get("colsample_bytree", 0.8),
            n_jobs=threads,
            random_state=seed,
            eval_metric="logloss" if target_task == "binary" else "mlogloss",
        )
    raise ValueError(f"Unsupported model family: {family}")


def _evaluate_on_split(
    model,
    X: np.ndarray,
    y_true: np.ndarray,
    target_task: str,
    class_names: List[str],
    threshold: float = 0.5,
) -> Dict[str, Any]:
    t0 = time.perf_counter()
    if target_task == "binary":
        probas = model.predict_proba(X)[:, 1]
        metrics = compute_binary_metrics(y_true, probas, threshold=threshold)
    else:
        preds = model.predict(X)
        metrics = compute_multiclass_metrics(y_true, preds, class_names)
    infer_ms = ((time.perf_counter() - t0) * 1000.0) / max(len(X), 1)
    metrics["inference_ms_per_row"] = round(infer_ms, 6)
    return metrics


def train_baselines(
    data_dir: Path,
    output_dir: Path,
    target_task: str,
    families: List[str],
    seed: int = 42,
    threads: int = 8,
    device: str = "cpu",
    max_train_rows: Optional[int] = None,
    max_eval_rows: Optional[int] = None,
) -> Dict[str, Any]:
    data = prepare_training_matrices(data_dir, target_task, max_train_rows, max_eval_rows, seed)
    results: Dict[str, Any] = {}
    models_dir = output_dir / "models" / target_task
    models_dir.mkdir(parents=True, exist_ok=True)

    for fam in families:
        t0 = time.perf_counter()
        est = _build_estimator(fam, target_task, len(data["class_names"]), seed, threads, device)
        if fam == "rf" and hasattr(est, "max_samples") and isinstance(est.max_samples, int) and est.max_samples >= len(data["X_train"]):
            est.set_params(max_samples=None)
        if fam in ("lightgbm", "xgboost"):
            fit_kw = {"eval_set": [(data["X_val"], data["y_val"])]}
            if fam == "lightgbm":
                import lightgbm as lgb
                fit_kw["callbacks"] = [lgb.early_stopping(30, verbose=False)]
            est.fit(data["X_train"], data["y_train"], **fit_kw)
        else:
            est.fit(data["X_train"], data["y_train"])

        train_sec = round(time.perf_counter() - t0, 3)
        val_metrics = _evaluate_on_split(est, data["X_val"], data["y_val"], target_task, data["class_names"])

        artifact_path = models_dir / f"{fam}_seed{seed}.joblib"
        tmp_art = artifact_path.with_suffix(".joblib.tmp")
        joblib.dump(
            {
                "model": est,
                "imputer": data["imputer"],
                "active_features": data["active_features"],
                "class_names": data["class_names"],
                "label_encoder": data["label_encoder"],
                "target_task": target_task,
                "family": fam,
                "seed": seed,
            },
            tmp_art,
            compress=3,
        )
        tmp_art.replace(artifact_path)

        results[fam] = {
            "train_sec": train_sec,
            "artifact_path": str(artifact_path.name),
            "artifact_sha256": sha256_file(artifact_path),
            "artifact_bytes": artifact_path.stat().st_size,
            "val_metrics": val_metrics,
        }
        logger.info("[%s/%s] train=%.2fs | val=%s", target_task, fam, train_sec, val_metrics)

    summary = {
        "target_task": target_task,
        "seed": seed,
        "device": device,
        "threads": threads,
        "train_rows": int(len(data["y_train"])),
        "val_rows": int(len(data["y_val"])),
        "active_features": data["active_features"],
        "dropped_empty_features": data["dropped_empty_features"],
        "class_names": data["class_names"],
        "candidates": results,
    }
    write_json_atomic(output_dir / f"baseline_metrics_{target_task}.json", summary)
    return summary


def tune_with_optuna(
    data_dir: Path,
    output_dir: Path,
    target_task: str,
    family: str = "lightgbm",
    n_trials: int = 6,
    seed: int = 42,
    threads: int = 8,
    device: str = "cpu",
    max_train_rows: Optional[int] = None,
    max_eval_rows: Optional[int] = None,
) -> Dict[str, Any]:
    # Cap Optuna tuning subsample at 2M rows so each trial finishes in ~1-3 min instead of 90+ min
    tune_train_cap = min(max_train_rows, 2_000_000) if max_train_rows else 2_000_000
    data = prepare_training_matrices(data_dir, target_task, tune_train_cap, max_eval_rows, seed)
    study_db = output_dir / f"optuna_{target_task}_{family}.db"
    study = optuna.create_study(
        study_name=f"kavachx_{target_task}_{family}",
        storage=f"sqlite:///{study_db}",
        load_if_exists=True,
        direction="maximize",
        sampler=optuna.samplers.TPESampler(seed=seed),
    )

    def objective(trial: optuna.Trial) -> float:
        if family == "lightgbm":
            params = {
                "n_estimators": trial.suggest_int("n_estimators", 100, 350, step=50),
                "learning_rate": trial.suggest_float("learning_rate", 0.03, 0.2, log=True),
                "num_leaves": trial.suggest_int("num_leaves", 31, 95),
                "subsample": trial.suggest_float("subsample", 0.6, 1.0),
                "colsample_bytree": trial.suggest_float("colsample_bytree", 0.6, 1.0),
            }
        else:
            params = {
                "n_estimators": trial.suggest_int("n_estimators", 100, 350, step=50),
                "learning_rate": trial.suggest_float("learning_rate", 0.03, 0.2, log=True),
                "max_depth": trial.suggest_int("max_depth", 4, 10),
                "subsample": trial.suggest_float("subsample", 0.6, 1.0),
                "colsample_bytree": trial.suggest_float("colsample_bytree", 0.6, 1.0),
            }
        est = _build_estimator(family, target_task, len(data["class_names"]), seed, threads, device, params)
        if family == "lightgbm":
            import lightgbm as lgb
            est.fit(
                data["X_train"],
                data["y_train"],
                eval_set=[(data["X_val"], data["y_val"])],
                callbacks=[lgb.early_stopping(25, verbose=False)],
            )
        else:
            est.fit(
                data["X_train"],
                data["y_train"],
                eval_set=[(data["X_val"], data["y_val"])],
                verbose=False,
            )
        if target_task == "binary":
            probs = est.predict_proba(data["X_val"])[:, 1]
            preds = (probs >= 0.5).astype(int)
            return float(f1_score(data["y_val"], preds, zero_division=0))
        preds = est.predict(data["X_val"])
        return float(f1_score(data["y_val"], preds, average="macro", zero_division=0))

    remaining = max(0, n_trials - len(study.trials))
    if remaining > 0:
        study.optimize(objective, n_trials=remaining)

    best = {
        "target_task": target_task,
        "family": family,
        "total_trials": len(study.trials),
        "best_value": float(study.best_value),
        "best_params": study.best_params,
    }
    write_json_atomic(output_dir / f"best_params_{target_task}_{family}.json", best)
    return best


class TemperatureScaledModel:
    """Post-hoc temperature scaling wrapper safe when calibration split has fewer classes than train."""

    def __init__(self, base_estimator, temperature: float = 1.0):
        self.base_estimator = base_estimator
        self.temperature = float(temperature)

    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        probs = np.clip(self.base_estimator.predict_proba(X), 1e-12, 1.0)
        logits = np.log(probs) / self.temperature
        logits -= np.max(logits, axis=1, keepdims=True)
        exp_l = np.exp(logits)
        return exp_l / np.sum(exp_l, axis=1, keepdims=True)

    def predict(self, X: np.ndarray) -> np.ndarray:
        return np.argmax(self.predict_proba(X), axis=1)


def _fit_temperature_scaler(est, X_cal: np.ndarray, y_cal: np.ndarray) -> TemperatureScaledModel:
    probs = np.clip(est.predict_proba(X_cal), 1e-12, 1.0)
    log_probs = np.log(probs)
    best_t = 1.0
    best_nll = float("inf")
    idx = np.arange(len(y_cal))
    for t in np.linspace(0.5, 3.0, 26):
        scaled = log_probs / t
        scaled -= np.max(scaled, axis=1, keepdims=True)
        exp_s = np.exp(scaled)
        p = exp_s / np.sum(exp_s, axis=1, keepdims=True)
        nll = -float(np.mean(np.log(np.clip(p[idx, y_cal], 1e-12, 1.0))))
        if nll < best_nll:
            best_nll = nll
            best_t = float(t)
    return TemperatureScaledModel(est, temperature=best_t)


def calibrate_and_evaluate(
    data_dir: Path,
    output_dir: Path,
    target_task: str,
    model_artifact_path: Path,
    seed: int = 42,
    max_eval_rows: Optional[int] = None,
) -> Dict[str, Any]:
    """Calibrate probabilities on calibration split, pick threshold on val, and evaluate frozen test once."""
    bundle = joblib.load(model_artifact_path)
    est = bundle["model"]
    imputer = bundle["imputer"]
    active_features = bundle["active_features"]
    class_names = bundle["class_names"]
    le = bundle["label_encoder"]
    target_col = "binary_label" if target_task == "binary" else "canonical_family"

    locator = _resolve_split_files(data_dir)
    cols = active_features + [target_col]

    cal_df = _read_split_df(locator, "calibration", cols, max_rows=max_eval_rows, seed=seed)
    val_df = _read_split_df(locator, "validation", cols, max_rows=max_eval_rows, seed=seed)
    test_df = _read_split_df(locator, "test", cols, max_rows=max_eval_rows, seed=seed)

    X_cal = imputer.transform(cal_df[active_features].astype("float32"))
    X_val = imputer.transform(val_df[active_features].astype("float32"))
    X_test = imputer.transform(test_df[active_features].astype("float32"))

    if target_task == "binary":
        y_cal = cal_df[target_col].astype("int64").to_numpy()
        y_val = val_df[target_col].astype("int64").to_numpy()
        y_test = test_df[target_col].astype("int64").to_numpy()
    else:
        for d in (cal_df, val_df, test_df):
            pass
        cal_mask = cal_df[target_col].astype(str).isin(le.classes_)
        val_mask = val_df[target_col].astype(str).isin(le.classes_)
        test_mask = test_df[target_col].astype(str).isin(le.classes_)
        X_cal, y_cal = X_cal[cal_mask.to_numpy()], le.transform(cal_df.loc[cal_mask, target_col].astype(str))
        X_val, y_val = X_val[val_mask.to_numpy()], le.transform(val_df.loc[val_mask, target_col].astype(str))
        X_test, y_test = X_test[test_mask.to_numpy()], le.transform(test_df.loc[test_mask, target_col].astype(str))

    # Calibrate on independent calibration split.
    # If calibration split has fewer classes than train (e.g. CICIoT2023 multiclass group split),
    # use TemperatureScaledModel to avoid sklearn CalibratedClassifierCV class-count IndexError.
    if target_task == "multiclass" and len(np.unique(y_cal)) < len(class_names):
        logger.warning(
            "Calibration split has %d/%d classes; using post-hoc TemperatureScaledModel.",
            len(np.unique(y_cal)),
            len(class_names),
        )
        cal_model = _fit_temperature_scaler(est, X_cal, y_cal)
    else:
        try:
            cal_model = CalibratedClassifierCV(est, cv="prefit", method="sigmoid")
            cal_model.fit(X_cal, y_cal)
        except Exception:
            cal_model = _fit_temperature_scaler(est, X_cal, y_cal)

    threshold = 0.5
    val_thresh_stats = {}
    if target_task == "binary":
        val_probs = cal_model.predict_proba(X_val)[:, 1]
        threshold, val_thresh_stats = select_threshold_for_fpr(y_val, val_probs, max_benign_fpr=0.01)

    # One-time frozen test evaluation
    test_metrics = _evaluate_on_split(cal_model, X_test, y_test, target_task, class_names, threshold=threshold)
    if target_task == "binary":
        test_probs = cal_model.predict_proba(X_test)[:, 1]
        test_preds = (test_probs >= threshold).astype(int)
        ci = bootstrap_ci(y_test, test_preds, lambda yt, yp: f1_score(yt, yp, zero_division=0), seed=seed)
    else:
        test_preds = cal_model.predict(X_test)
        ci = bootstrap_ci(y_test, test_preds, lambda yt, yp: f1_score(yt, yp, average="macro", zero_division=0), seed=seed)

    gates = check_promotion_gates(target_task, test_metrics)

    cal_artifact = output_dir / f"champion_{target_task}_calibrated.joblib"
    tmp_cal = cal_artifact.with_suffix(".joblib.tmp")
    joblib.dump(
        {
            "model": cal_model,
            "imputer": imputer,
            "active_features": active_features,
            "class_names": class_names,
            "label_encoder": le,
            "target_task": target_task,
            "threshold": threshold,
            "promoted": gates["passed"],
        },
        tmp_cal,
        compress=3,
    )
    tmp_cal.replace(cal_artifact)

    report = {
        "target_task": target_task,
        "source_model": str(model_artifact_path.name),
        "calibrated_artifact": cal_artifact.name,
        "calibrated_artifact_sha256": sha256_file(cal_artifact),
        "threshold": threshold,
        "validation_threshold_stats": val_thresh_stats,
        "test_rows": int(len(y_test)),
        "test_metrics": test_metrics,
        "bootstrap_95_ci": ci,
        "promotion_gates": gates,
    }
    write_json_atomic(output_dir / f"evaluation_report_{target_task}.json", report)

    card_lines = [
        f"# KavachX V2 Model Card — {target_task.upper()}",
        "",
        f"- **Artifact:** `{cal_artifact.name}` (`SHA-256: {report['calibrated_artifact_sha256']}`)",
        f"- **Promoted:** `{gates['passed']}`",
        f"- **Active Features ({len(active_features)}):** `{', '.join(active_features)}`",
        f"- **Test Rows:** `{len(y_test)}`",
        f"- **Decision Threshold:** `{threshold}`",
        f"- **95% Bootstrap CI:** `{ci}`",
        f"- **Promotion Checks:** `{gates['checks']}`",
    ]
    (output_dir / f"model_card_{target_task}.md").write_text("\n".join(card_lines) + "\n", encoding="utf-8")
    return report
