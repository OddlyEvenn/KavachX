import os
import sys
import warnings
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

ML_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ML_DIR not in sys.path:
    sys.path.insert(0, ML_DIR)

import app as ml_app  # noqa: E402
from core.engine import calculate_risk_score, get_severity_label  # noqa: E402
from core.loader import DEFAULT_MODEL_SHA256, load_bundle  # noqa: E402
from core.processor import engineer_features_row, safe_div  # noqa: E402


GOLDEN_NORMAL_25 = {
    "source_port": 51422,
    "destination_port": 443,
    "protocol_type": 6,
    "flow_duration": 1.25,
    "packet_count": 12,
    "byte_count": 1800,
    "packets_per_second": 9.6,
    "bytes_per_second": 1440.0,
    "bytes_per_packet": 150.0,
    "connection_count_from_ip": 2,
    "unique_source_ips": 1,
    "unique_destination_ips": 1,
    "network_scan_score": 0.1,
    "request_rate": 2.0,
    "syn_flood_score": 0.0,
    "login_attempts": 1,
    "login_failure_rate": 0.0,
    "login_attempt_rate": 0.1,
    "api_request_count": 3,
    "response_code_distribution": 200,
    "phishing_risk_score": 0.0,
    "mitm_risk_score": 0.0,
    "packet_delay_variation": 0.002,
    "ransomware_risk_score": 0.0,
    "suspicious_process_count": 0,
}


@pytest.fixture
def client():
    ml_app.app.config["TESTING"] = True
    with ml_app.app.test_client() as test_client:
        yield test_client


def test_health_returns_200_when_loaded(client):
    assert ml_app.BUNDLE is not None
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["status"] == "healthy"
    assert data["model_loaded"] is True


def test_health_returns_503_when_bundle_is_none(client, monkeypatch):
    monkeypatch.setattr(ml_app, "BUNDLE", None)
    resp = client.get("/health")
    assert resp.status_code == 503
    data = resp.get_json()
    assert data["status"] == "unhealthy"
    assert data["model_loaded"] is False


def test_predict_golden_25_features_no_user_warnings(client):
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", UserWarning)
        resp = client.post("/predict", json=GOLDEN_NORMAL_25)

    user_warnings = [w for w in caught if issubclass(w.category, UserWarning)]
    assert user_warnings == [], f"Unexpected UserWarnings: {[str(w.message) for w in user_warnings]}"

    assert resp.status_code == 200
    data = resp.get_json()
    for key in (
        "attack_detected",
        "anomaly_score",
        "attack_type",
        "attack_category",
        "confidence_score",
        "false_positive_prob",
        "severity_score",
        "risk_score",
        "recommended_action",
    ):
        assert key in data


def test_predict_missing_features_returns_422_without_zero_fill(client):
    incomplete_payload = {
        "source_port": 51422,
        "destination_port": 443,
        "protocol_type": 6,
    }
    resp = client.post("/predict", json=incomplete_payload)
    assert resp.status_code == 422
    data = resp.get_json()
    assert data["error"] == "Missing required features"
    assert isinstance(data["missing_features"], list)
    assert "flow_duration" in data["missing_features"]
    assert "suspicious_process_count" in data["missing_features"]


@pytest.mark.parametrize(
    "bad_value",
    [float("nan"), float("inf"), float("-inf"), None, "not-a-number", True],
)
def test_processor_rejects_invalid_values(bad_value):
    payload = dict(GOLDEN_NORMAL_25)
    payload["flow_duration"] = bad_value
    with pytest.raises(ValueError):
        engineer_features_row(payload)


def test_predict_rejects_non_dict_and_invalid_json_with_400(client):
    # Non-dict JSON list
    resp_list = client.post("/predict", json=[1, 2, 3])
    assert resp_list.status_code == 400

    # Empty dict
    resp_empty = client.post("/predict", json={})
    assert resp_empty.status_code == 400

    # None value inside dict
    bad_payload = dict(GOLDEN_NORMAL_25)
    bad_payload["byte_count"] = None
    resp_none = client.post("/predict", json=bad_payload)
    assert resp_none.status_code == 400

    # NaN / Inf raw JSON string
    resp_nan = client.post(
        "/predict",
        data='{"source_port": NaN}',
        content_type="application/json",
    )
    assert resp_nan.status_code == 400


def test_domain_age_minus_one_and_negative_log1p_safety():
    payload = dict(GOLDEN_NORMAL_25)
    payload.pop("phishing_risk_score", None)
    payload["domain_age"] = -1
    payload["url_length"] = -5
    payload["syn_packet_count"] = -10
    payload["arp_request_rate"] = -2

    eng = engineer_features_row(payload)
    assert np.isfinite(eng["phishing_risk_score"])
    assert np.isfinite(eng["syn_flood_score"])
    assert np.isfinite(eng["mitm_risk_score"])
    assert safe_div(10.0, -1e-6) == 0.0


def test_normal_traffic_returns_zero_risk_and_none_severity(client, monkeypatch):
    assert calculate_risk_score(0.05, 0.99, "Normal", attack_detected=False) == 0.0
    assert get_severity_label(0.0, attack_type="Normal", attack_detected=False) == "None"
    assert get_severity_label(45.0, attack_type="Normal", attack_detected=False) == "None"

    mock_model = MagicMock()
    est0 = MagicMock()
    est0.classes_ = np.array([0, 1])
    est1 = MagicMock()
    est1.classes_ = np.array([0, 1, 2, 3, 4, 5])
    mock_model.estimators_ = [est0, est1]
    mock_model.predict_proba.return_value = [
        np.array([[0.97, 0.03]]),
        np.array([[0.95, 0.01, 0.01, 0.01, 0.01, 0.01]]),
    ]

    patched_bundle = dict(ml_app.BUNDLE)
    patched_bundle["model"] = mock_model
    monkeypatch.setattr(ml_app, "BUNDLE", patched_bundle)

    resp = client.post("/predict", json=GOLDEN_NORMAL_25)
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["attack_detected"] is False
    assert data["attack_type"] == "Normal"
    assert data["risk_score"] == 0.0
    assert data["severity_score"] == "None"
    assert data["recommended_action"] == "Monitor"


def test_single_predict_proba_call_only(client, monkeypatch):
    real_model = ml_app.BUNDLE["model"]
    spy_model = MagicMock(wraps=real_model)
    spy_model.estimators_ = real_model.estimators_

    patched_bundle = dict(ml_app.BUNDLE)
    patched_bundle["model"] = spy_model
    monkeypatch.setattr(ml_app, "BUNDLE", patched_bundle)

    resp = client.post("/predict", json=GOLDEN_NORMAL_25)
    assert resp.status_code == 200
    assert spy_model.predict_proba.call_count == 1
    assert spy_model.predict.call_count == 0


def test_load_bundle_fails_closed_on_checksum_mismatch_and_missing_file(monkeypatch):
    monkeypatch.setenv("MODEL_SHA256", "0" * 64)
    with patch("core.loader.joblib.load") as mock_load:
        result = load_bundle(ml_app.MODEL_PATH)
        assert result is None
        mock_load.assert_not_called()

    assert load_bundle(os.path.join(ML_DIR, "model", "does_not_exist.pkl")) is None

    monkeypatch.setenv("MODEL_SHA256", DEFAULT_MODEL_SHA256.lower())
    loaded = load_bundle(ml_app.MODEL_PATH)
    assert loaded is not None
