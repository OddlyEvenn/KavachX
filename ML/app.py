import logging
import os
import numpy as np
import pandas as pd
from flask import Flask, jsonify, request

from core.engine import calculate_risk_score, get_recommended_action, get_severity_label
from core.loader import load_bundle
from core.processor import engineer_features_row

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MODEL_PATH = os.path.join(BASE_DIR, "model", "cybersecurity_model.pkl")

BUNDLE = load_bundle(MODEL_PATH)


@app.route('/health', methods=['GET'])
def health():
    """Health check endpoint to ensure the API and model are ready."""
    if BUNDLE is None:
        return jsonify({
            "status": "unhealthy",
            "model_loaded": False,
            "version": "N/A",
        }), 503

    return jsonify({
        "status": "healthy",
        "model_loaded": True,
        "version": BUNDLE.get("version", "unknown"),
    }), 200


@app.route('/predict', methods=['POST'])
@app.route('/api/ml/analyze', methods=['POST'])
def predict():
    """
    Main prediction endpoint.
    1. Validates JSON object payload.
    2. Performs on-the-fly feature engineering.
    3. Verifies all required model features are present and finite.
    4. Executes single-pass multi-output probability prediction.
    5. Calculates risk and severity.
    """
    if BUNDLE is None:
        logger.error("Prediction attempt failed: Model bundle not loaded.")
        return jsonify({"error": "Model bundle not loaded"}), 503

    raw_data = request.get_json(silent=True)
    if not isinstance(raw_data, dict) or len(raw_data) == 0:
        return jsonify({"error": "Request body must be a non-empty JSON object"}), 400

    try:
        eng_data = engineer_features_row(raw_data)
    except ValueError as exc:
        logger.warning("Invalid prediction input: %s", exc)
        return jsonify({"error": "Invalid input payload"}), 400

    feature_cols = BUNDLE["feature_cols"]
    missing = [f for f in feature_cols if f not in eng_data]
    if missing:
        return jsonify({
            "error": "Missing required features",
            "missing_features": missing,
        }), 422

    ordered_row = {f: eng_data[f] for f in feature_cols}
    if not all(np.isfinite(val) for val in ordered_row.values()):
        return jsonify({"error": "Non-finite feature values are not allowed"}), 400

    try:
        X_df = pd.DataFrame([ordered_row], columns=feature_cols)
        X_sc = BUNDLE["scaler"].transform(X_df)

        model = BUNDLE["model"]
        probas = model.predict_proba(X_sc)

        estimators = getattr(model, "estimators_", [])
        classes0 = list(getattr(estimators[0], "classes_", [0, 1])) if len(estimators) > 0 else [0, 1]
        pos_idx = classes0.index(1) if 1 in classes0 else 1
        anomaly_score = float(probas[0][0][pos_idx])
        pred_detect_idx = int(np.argmax(probas[0][0]))
        attack_detected = bool(classes0[pred_detect_idx] > 0)

        classes1 = (
            list(getattr(estimators[1], "classes_", list(BUNDLE["label_map"].keys())))
            if len(estimators) > 1
            else list(BUNDLE["label_map"].keys())
        )
        pred_type_idx = int(np.argmax(probas[1][0]))
        pred_label_id = int(classes1[pred_type_idx])
        attack_type = BUNDLE["label_map"][pred_label_id]
        confidence = float(np.max(probas[1][0]))
        normal_idx = classes1.index(0) if 0 in classes1 else 0
        prob_normal = float(probas[1][0][normal_idx])

        fp_prob = (1.0 - confidence) * 0.6 + prob_normal * 0.4
        risk_score = calculate_risk_score(
            anomaly_score, confidence, attack_type, attack_detected=attack_detected
        )
        severity = get_severity_label(
            risk_score, attack_type=attack_type, attack_detected=attack_detected
        )
        action = get_recommended_action(attack_type, severity)

        alert = {
            "attack_detected": attack_detected,
            "anomaly_score": round(anomaly_score, 4),
            "attack_type": attack_type,
            "attack_category": BUNDLE["category_map"].get(attack_type, "N/A"),
            "confidence_score": round(confidence, 4),
            "false_positive_prob": round(fp_prob, 4),
            "severity_score": severity,
            "risk_score": risk_score,
            "recommended_action": action,
        }

        logger.info("Prediction: %s | Severity: %s | Risk: %s", attack_type, severity, risk_score)
        return jsonify(alert), 200

    except Exception:
        logger.exception("Internal error during prediction processing.")
        return jsonify({"error": "Internal server error"}), 500


if __name__ == '__main__':
    logger.info("Initializing Cyber-ML Unified API...")
    port = int(os.environ.get("PORT", 5000))
    app.run(host='0.0.0.0', port=port, debug=False)
