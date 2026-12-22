"""Dataset archive/file SHA-256 checksum verification and provenance manifest."""

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


def sha256_file(path: Path, chunk_size: int = 8 * 1024 * 1024) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().upper()


def build_data_manifest(
    data_dir: Path,
    dataset_name: str,
    source_url: str,
    license_name: str,
    expected_checksums: Optional[Dict[str, str]] = None,
    extensions: tuple = (".csv", ".parquet", ".zip", ".tar.gz"),
) -> Dict[str, Any]:
    files_info: List[Dict[str, Any]] = []
    mismatches: List[str] = []

    all_files = sorted(
        p for p in data_dir.rglob("*") if p.is_file() and p.name.lower().endswith(extensions)
    )
    for fpath in all_files:
        rel = str(fpath.relative_to(data_dir)).replace("\\", "/")
        digest = sha256_file(fpath)
        expected = (expected_checksums or {}).get(rel)
        verified = None
        if expected:
            verified = digest == expected.upper()
            if not verified:
                mismatches.append(rel)
        files_info.append(
            {
                "relative_path": rel,
                "size_bytes": fpath.stat().st_size,
                "sha256": digest,
                "expected_sha256": expected,
                "checksum_verified": verified,
            }
        )

    return {
        "dataset": dataset_name,
        "source_url": source_url,
        "license": license_name,
        "verified_at_utc": datetime.now(timezone.utc).isoformat(),
        "file_count": len(files_info),
        "total_bytes": sum(f["size_bytes"] for f in files_info),
        "checksum_mismatches": mismatches,
        "files": files_info,
    }


def write_json_atomic(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    tmp.replace(path)
