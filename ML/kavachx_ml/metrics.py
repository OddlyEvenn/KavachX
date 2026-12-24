"""Evaluation metrics, Expected Calibration Error (ECE), bootstrap CIs, and promotion gates."""

from typing import Any, Dict, List, Tuple

import numpy as np
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    classification_report,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
)


TARGETS = {
    "binary_f1": 0.95,
    "family_macro_f1": 0.90,
    "attack_recall": 0.95,
    "benign_fpr": 0.01,
    "ece": 0.05,
}


def compute_ece(y_true: np.ndarray, y_prob: np.ndarray, n_bins: int = 10) -> float:
    """Compute Expected Calibration Error (ECE) over uniform probability bins."""
    y_true = np.asarray(y_true, dtype=np.float64)
    y_prob = np.asarray(y_prob, dtype=np.float64)
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    n = len(y_true)
    if n == 0:
        return 0.0
    for i in range(n_bins):
        lo, hi = bins[i], bins[i + 1]
        if i == n_bins - 1:
            mask = (y_prob >= lo) & (y_prob <= hi)
        else:
            mask = (y_prob >= lo) & (y_prob < hi)
        cnt = int(np.sum(mask))
        if cnt == 0:
            continue
        acc = float(np.mean(y_true[mask]))
        conf = float(np.mean(y_prob[mask]))
        ece += (cnt / n) * abs(acc - conf)
    return float(round(ece, 6))


def select_threshold_for_fpr(
    y_true: np.ndarray,
    y_prob: np.ndarray,
    max_benign_fpr: float = 0.01,
) -> Tuple[float, Dict[str, float]]:
    """Select probability threshold on validation data maximizing recall subject to benign FPR <= target."""
    thresholds = np.linspace(0.10, 0.95, 86)
    best_thresh = 0.50
    best_score = -1.0
    best_stats: Dict[str, float] = {}

    benign_mask = y_true == 0
    attack_mask = y_true == 1

    for t in thresholds:
        preds = (y_prob >= t).astype(int)
        fp = int(np.sum((preds == 1) & benign_mask))
        tn = int(np.sum((preds == 0) & benign_mask))
        tp = int(np.sum((preds == 1) & attack_mask))
        fn = int(np.sum((preds == 0) & attack_mask))
        fpr = fp / max(fp + tn, 1)
        rec = tp / max(tp + fn, 1)
        f1 = float(f1_score(y_true, preds, zero_division=0))

        # Prefer thresholds meeting FPR constraint, maximizing recall + F1
        score = (10.0 if fpr <= max_benign_fpr else 0.0) + rec + 0.5 * f1 - fpr
        if score > best_score:
            best_score = score
            best_thresh = float(round(t, 4))
            best_stats = {"fpr": round(fpr, 6), "recall": round(rec, 6), "f1": round(f1, 6)}

    return best_thresh, best_stats


def compute_binary_metrics(
    y_true: np.ndarray,
    y_prob: np.ndarray,
    threshold: float = 0.5,
) -> Dict[str, Any]:
    y_pred = (y_prob >= threshold).astype(int)
    benign_mask = y_true == 0
    fp = int(np.sum((y_pred == 1) & benign_mask))
    tn = int(np.sum((y_pred == 0) & benign_mask))
    benign_fpr = fp / max(fp + tn, 1)

    pr_auc = float(average_precision_score(y_true, y_prob)) if len(np.unique(y_true)) > 1 else 0.0
    brier = float(brier_score_loss(y_true, y_prob))
    ece = compute_ece(y_true, y_prob)

    return {
        "threshold": threshold,
        "binary_f1": round(float(f1_score(y_true, y_pred, zero_division=0)), 6),
        "attack_precision": round(float(precision_score(y_true, y_pred, zero_division=0)), 6),
        "attack_recall": round(float(recall_score(y_true, y_pred, zero_division=0)), 6),
        "benign_fpr": round(float(benign_fpr), 6),
        "pr_auc": round(pr_auc, 6),
        "brier_score": round(brier, 6),
        "ece": ece,
        "confusion_matrix": confusion_matrix(y_true, y_pred, labels=[0, 1]).tolist(),
    }


def compute_multiclass_metrics(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    class_names: List[str],
) -> Dict[str, Any]:
    present_labels = sorted(set(y_true.tolist()) | set(y_pred.tolist()))
    macro_f1 = float(f1_score(y_true, y_pred, labels=present_labels, average="macro", zero_division=0))
    weighted_f1 = float(f1_score(y_true, y_pred, labels=present_labels, average="weighted", zero_division=0))
    report = classification_report(
        y_true,
        y_pred,
        labels=list(range(len(class_names))),
        target_names=class_names,
        output_dict=True,
        zero_division=0,
    )
    cm = confusion_matrix(y_true, y_pred, labels=list(range(len(class_names)))).tolist()
    return {
        "family_macro_f1": round(macro_f1, 6),
        "weighted_f1": round(weighted_f1, 6),
        "per_class_report": report,
        "confusion_matrix": cm,
    }


def bootstrap_ci(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    metric_fn,
    n_bootstrap: int = 200,
    seed: int = 42,
) -> Dict[str, float]:
    rng = np.random.default_rng(seed)
    n = len(y_true)
    if n == 0:
        return {"mean": 0.0, "ci_low": 0.0, "ci_high": 0.0}
    scores = []
    for _ in range(n_bootstrap):
        idx = rng.integers(0, n, size=n)
        scores.append(float(metric_fn(y_true[idx], y_pred[idx])))
    return {
        "mean": round(float(np.mean(scores)), 6),
        "ci_low": round(float(np.percentile(scores, 2.5)), 6),
        "ci_high": round(float(np.percentile(scores, 97.5)), 6),
    }


def check_promotion_gates(task: str, metrics: Dict[str, Any]) -> Dict[str, Any]:
    checks: Dict[str, bool] = {}
    if task == "binary":
        checks["binary_f1"] = metrics.get("binary_f1", 0.0) >= TARGETS["binary_f1"]
        checks["attack_recall"] = metrics.get("attack_recall", 0.0) >= TARGETS["attack_recall"]
        checks["benign_fpr"] = metrics.get("benign_fpr", 1.0) <= TARGETS["benign_fpr"]
        checks["ece"] = metrics.get("ece", 1.0) <= TARGETS["ece"]
    else:
        checks["family_macro_f1"] = metrics.get("family_macro_f1", 0.0) >= TARGETS["family_macro_f1"]
    return {
        "passed": all(checks.values()),
        "checks": checks,
        "targets": TARGETS,
    }
