"""Shared feature and label contract loaders & validators for Python/Node parity."""

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def find_contracts_dir(explicit_dir: Optional[str] = None) -> Path:
    if explicit_dir:
        return Path(explicit_dir)
    # Check relative to ML/kavachx_ml/ -> repo_root/contracts or package_root/contracts
    here = Path(__file__).resolve()
    candidates = [
        here.parent.parent / "contracts",
        here.parent.parent.parent / "contracts",
    ]
    for c in candidates:
        if (c / "feature_contract.json").exists():
            return c
    raise FileNotFoundError("Could not locate contracts/feature_contract.json")


def load_contracts(contracts_dir: Optional[str] = None) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    cdir = find_contracts_dir(contracts_dir)
    with open(cdir / "feature_contract.json", "r", encoding="utf-8") as f:
        feature_contract = json.load(f)
    with open(cdir / "label_map.json", "r", encoding="utf-8") as f:
        label_map = json.load(f)
    return feature_contract, label_map


def validate_feature_payload(
    payload: Any,
    track: str = "network",
    feature_contract: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    if not isinstance(payload, dict):
        return {"valid": False, "error_type": "invalid_type", "message": "Payload must be a dict"}

    if feature_contract is None:
        feature_contract, _ = load_contracts()

    track_spec = feature_contract.get("tracks", {}).get(track)
    if not track_spec:
        return {"valid": False, "error_type": "invalid_track", "message": f"Unknown track: {track}"}

    missing_required: List[str] = []
    normalized: Dict[str, Any] = {}

    for feat in track_spec["features"]:
        name = feat["name"]
        if name not in payload or payload[name] is None:
            if feat.get("required", False):
                missing_required.append(name)
            continue

        raw_val = payload[name]
        if isinstance(raw_val, (bool, str, dict, list)):
            return {
                "valid": False,
                "error_type": "invalid_type",
                "message": f"Feature '{name}' must be a finite number",
            }

        try:
            num = float(raw_val)
        except (TypeError, ValueError):
            return {
                "valid": False,
                "error_type": "invalid_type",
                "message": f"Feature '{name}' must be numeric",
            }

        if not math.isfinite(num):
            return {
                "valid": False,
                "error_type": "invalid_type",
                "message": f"Feature '{name}' must be finite",
            }

        if "min" in feat and num < feat["min"]:
            return {
                "valid": False,
                "error_type": "out_of_bounds",
                "message": f"Feature '{name}' ({num}) < min ({feat['min']})",
            }
        if "max" in feat and num > feat["max"]:
            return {
                "valid": False,
                "error_type": "out_of_bounds",
                "message": f"Feature '{name}' ({num}) > max ({feat['max']})",
            }

        normalized[name] = int(num) if feat.get("type") == "int64" else num

    if missing_required:
        return {
            "valid": False,
            "error_type": "missing_required",
            "missing_required": missing_required,
            "message": f"Missing required features: {', '.join(missing_required)}",
        }

    return {"valid": True, "normalized": normalized}


def map_raw_label(
    dataset: str,
    raw_label: str,
    label_map: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    if label_map is None:
        _, label_map = load_contracts()
    ds_map = label_map.get("datasets", {}).get(dataset, {}).get("raw_to_canonical", {})
    family = ds_map.get(raw_label, "Unsupported")
    binary = label_map.get("binary_map", {}).get(family, 1)
    return {"raw_label": raw_label, "family": family, "binary": binary}
