import hashlib
import hmac
import logging
import os
import joblib

logger = logging.getLogger(__name__)

DEFAULT_MODEL_SHA256 = "E8F2731F8D86379F22CEC318C5227B5AFD6BA4529C69027AE13D1179FE664C1C"


def _compute_sha256(file_path):
    """Compute uppercase SHA-256 hex digest of a file."""
    hasher = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            hasher.update(chunk)
    return hasher.hexdigest().upper()


def load_bundle(model_path):
    """
    Loads the unified machine learning bundle from disk after verifying its SHA-256 checksum.
    Fails closed (returns None) if the file is missing, checksum mismatches, or loading fails.
    """
    if not model_path or not os.path.isfile(model_path):
        logger.error("Model bundle file not found at: %s", model_path)
        return None

    expected_sha256 = os.environ.get("MODEL_SHA256", DEFAULT_MODEL_SHA256).strip().upper()
    if not expected_sha256:
        logger.error("Expected MODEL_SHA256 checksum is empty; refusing to load model.")
        return None

    try:
        actual_sha256 = _compute_sha256(model_path)
    except OSError as exc:
        logger.error("Failed to read model bundle for checksum verification: %s", exc)
        return None

    if not hmac.compare_digest(actual_sha256, expected_sha256):
        logger.error(
            "Model checksum mismatch for %s: expected %s, got %s",
            model_path,
            expected_sha256,
            actual_sha256,
        )
        return None

    try:
        bundle = joblib.load(model_path)
        logger.info("Unified bundle loaded successfully from %s", os.path.basename(model_path))
        return bundle
    except Exception as exc:
        logger.error("Error loading bundle at %s: %s", model_path, exc)
        return None
