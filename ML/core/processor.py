import math
import numpy as np


def _to_finite_float(value, field_name):
    """Coerce a value to a finite float, raising ValueError on None, NaN, Inf, or non-numeric types."""
    if value is None or isinstance(value, bool):
        raise ValueError(f"Invalid value for '{field_name}': must be a finite number.")
    try:
        num = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid numeric value for '{field_name}'.") from exc
    if not math.isfinite(num):
        raise ValueError(f"Non-finite numeric value for '{field_name}'.")
    return num


def _safe_log1p(value):
    """Compute log1p safely without producing NaN or -inf for inputs <= -1."""
    return float(np.log1p(max(float(value), 0.0)))


def safe_div(a, b):
    """Helper to prevent division by zero during live inference."""
    num = _to_finite_float(a, "numerator")
    den = _to_finite_float(b, "denominator")
    denom = den + 1e-6
    if abs(denom) < 1e-12:
        return 0.0
    return float(num / denom)


def _should_compute(data, composite_key, raw_keys):
    """Compute composite feature if missing from input or if any of its raw inputs are provided."""
    return composite_key not in data or any(k in data for k in raw_keys)


def engineer_features_row(data):
    """
    Performs on-the-fly feature engineering for a single incoming JSON request.
    Validates all numeric inputs and matches the 7 composite scores defined in the training pipeline.
    """
    if not isinstance(data, dict):
        raise ValueError("Input payload must be a JSON object.")

    eng_data = {k: _to_finite_float(v, k) for k, v in data.items()}

    # 1. login_failure_rate
    if _should_compute(eng_data, "login_failure_rate", ("failed_login_count", "login_attempts")):
        eng_data["login_failure_rate"] = safe_div(
            eng_data.get("failed_login_count", 0.0),
            eng_data.get("login_attempts", 0.0),
        )

    # 2. bytes_per_packet
    if _should_compute(eng_data, "bytes_per_packet", ("byte_count", "packet_count")):
        eng_data["bytes_per_packet"] = safe_div(
            eng_data.get("byte_count", 0.0),
            eng_data.get("packet_count", 0.0),
        )

    # 3. syn_flood_score
    if _should_compute(eng_data, "syn_flood_score", ("syn_packet_count", "syn_ack_ratio")):
        eng_data["syn_flood_score"] = _safe_log1p(eng_data.get("syn_packet_count", 0.0)) * (
            1.0 - eng_data.get("syn_ack_ratio", 0.0)
        )

    # 4. mitm_risk_score
    if _should_compute(
        eng_data,
        "mitm_risk_score",
        (
            "ssl_certificate_valid",
            "certificate_mismatch",
            "arp_request_rate",
            "mac_change_rate",
            "duplicate_ip_detected",
        ),
    ):
        eng_data["mitm_risk_score"] = (
            (1.0 - eng_data.get("ssl_certificate_valid", 1.0)) * 0.30
            + eng_data.get("certificate_mismatch", 0.0) * 0.25
            + _safe_log1p(eng_data.get("arp_request_rate", 0.0)) * 0.15
            + eng_data.get("mac_change_rate", 0.0) * 0.15
            + eng_data.get("duplicate_ip_detected", 0.0) * 0.15
        )

    # 5. ransomware_risk_score
    if _should_compute(
        eng_data,
        "ransomware_risk_score",
        (
            "file_modification_rate",
            "file_rename_count",
            "file_extension_change",
            "registry_modification_rate",
            "cpu_usage_spike",
            "disk_write_rate",
        ),
    ):
        eng_data["ransomware_risk_score"] = (
            _safe_log1p(eng_data.get("file_modification_rate", 0.0)) * 0.25
            + _safe_log1p(eng_data.get("file_rename_count", 0.0)) * 0.20
            + eng_data.get("file_extension_change", 0.0) * 0.20
            + _safe_log1p(eng_data.get("registry_modification_rate", 0.0)) * 0.15
            + (eng_data.get("cpu_usage_spike", 0.0) / 100.0) * 0.10
            + _safe_log1p(eng_data.get("disk_write_rate", 0.0)) * 0.10
        )

    # 6. network_scan_score
    if _should_compute(eng_data, "network_scan_score", ("unique_destination_ips", "unique_source_ips")):
        eng_data["network_scan_score"] = _safe_log1p(eng_data.get("unique_destination_ips", 0.0)) / (
            _safe_log1p(eng_data.get("unique_source_ips", 0.0)) + 1e-6
        )

    # 7. phishing_risk_score
    if _should_compute(
        eng_data,
        "phishing_risk_score",
        ("url_length", "suspicious_keyword_count", "domain_age", "redirect_count"),
    ):
        domain_age = eng_data.get("domain_age", 0.0)
        domain_age_factor = 1.0 if domain_age <= -1.0 else (1.0 / (domain_age + 1.0))
        eng_data["phishing_risk_score"] = (
            _safe_log1p(eng_data.get("url_length", 0.0)) * 0.25
            + eng_data.get("suspicious_keyword_count", 0.0) * 0.30
            + domain_age_factor * 100.0 * 0.25
            + _safe_log1p(eng_data.get("redirect_count", 0.0)) * 0.20
        )

    return eng_data
