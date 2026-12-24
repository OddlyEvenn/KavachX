import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient

ML_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = ML_DIR.parent
if str(ML_DIR) not in sys.path:
    sys.path.insert(0, str(ML_DIR))

from kavachx_ml.telemetry import suricata_eve_to_network_flow, zeek_conn_to_network_flow
from serving.app_v2 import app, registry


def _golden_flow():
    fixtures = json.loads((REPO_ROOT / "contracts" / "golden_fixtures.json").read_text(encoding="utf-8"))
    return fixtures["valid_network_events"][0]["payload"]


def test_healthz_and_readyz_200_and_503():
    client = TestClient(app)
    assert client.get("/healthz").status_code == 200
    assert client.get("/readyz").status_code == 200

    prev_ready = registry.ready
    try:
        registry.ready = False
        r503 = client.get("/readyz")
        assert r503.status_code == 503
        p503 = client.post("/v2/predict", json=_golden_flow())
        assert p503.status_code == 503
    finally:
        registry.ready = prev_ready


def test_v2_predict_single_and_batch_and_validation():
    client = TestClient(app)
    flow = _golden_flow()

    r_ok = client.post("/v2/predict", json=flow)
    assert r_ok.status_code == 200
    body = r_ok.json()
    assert body["model_version"] == "2.0.0"
    assert body["runtime"] in ("onnx", "native")
    assert "attack_detected" in body
    assert "attack_type" in body

    # Batch 8
    r_batch = client.post("/v2/predict/batch", json={"flows": [flow] * 8})
    assert r_batch.status_code == 200
    assert r_batch.json()["count"] == 8

    # Missing required feature -> 422
    r_422 = client.post("/v2/predict", json={"protocol_type": 6})
    assert r_422.status_code == 422

    # Out-of-bounds / invalid type -> 400
    bad = dict(flow)
    bad["rate"] = -5.0
    r_400 = client.post("/v2/predict", json=bad)
    assert r_400.status_code == 400


def test_zeek_and_suricata_adapters():
    zeek_rec = {
        "proto": "tcp",
        "duration": 0.5,
        "orig_pkts": 5,
        "resp_pkts": 5,
        "orig_ip_bytes": 500,
        "resp_ip_bytes": 1000,
        "history": "ShADaf",
        "service": "ssl",
        "id.resp_p": 443,
    }
    zf = zeek_conn_to_network_flow(zeek_rec)
    assert zf is not None
    assert zf["https"] == 1
    assert zf["tcp"] == 1
    assert zf["number_packets"] == 10.0

    suri_rec = {
        "event_type": "flow",
        "proto": "UDP",
        "dest_port": 53,
        "flow": {"pkts_toserver": 2, "pkts_toclient": 2, "bytes_toserver": 120, "bytes_toclient": 240, "age": 0.1},
    }
    sf = suricata_eve_to_network_flow(suri_rec)
    assert sf is not None
    assert sf["dns"] == 1
    assert sf["udp"] == 1
    assert sf["tot_sum"] == 360.0
