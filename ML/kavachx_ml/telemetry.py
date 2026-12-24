"""Zeek conn.log and Suricata eve.json telemetry adapters + safe lab replay CLI."""

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

logger = logging.getLogger("kavachx_ml.telemetry")

PROTO_MAP = {"tcp": 6, "udp": 17, "icmp": 1}


def suricata_eve_to_network_flow(record: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """
    Map a Suricata eve.json flow event into canonical KavachX V2 network features.
    Never fabricates unavailable fields; returns None for non-flow events.
    """
    if record.get("event_type") != "flow":
        return None
    flow = record.get("flow") or {}
    proto_str = str(record.get("proto", "")).lower()
    proto_num = PROTO_MAP.get(proto_str)
    if proto_num is None:
        return None

    pkts_toserver = float(flow.get("pkts_toserver") or 0)
    pkts_toclient = float(flow.get("pkts_toclient") or 0)
    bytes_toserver = float(flow.get("bytes_toserver") or 0)
    bytes_toclient = float(flow.get("bytes_toclient") or 0)
    total_pkts = pkts_toserver + pkts_toclient
    total_bytes = bytes_toserver + bytes_toclient

    age = flow.get("age")
    duration = max(float(age), 1e-6) if age is not None else None
    rate = (total_pkts / duration) if duration is not None else None
    avg_len = (total_bytes / total_pkts) if total_pkts > 0 else 0.0
    iat = (duration / max(total_pkts - 1.0, 1.0)) if duration is not None else None

    tcp_flags = record.get("tcp") or {}
    dst_port = int(record.get("dest_port") or 0)

    out: Dict[str, Any] = {
        "protocol_type": proto_num,
        "tot_sum": total_bytes,
        "avg_pkt_len": avg_len,
        "number_packets": total_pkts,
        "tcp": 1 if proto_num == 6 else 0,
        "udp": 1 if proto_num == 17 else 0,
        "icmp": 1 if proto_num == 1 else 0,
        "http": 1 if dst_port == 80 else 0,
        "https": 1 if dst_port == 443 else 0,
        "dns": 1 if dst_port == 53 else 0,
        "ssh": 1 if dst_port == 22 else 0,
        "arp": 0,
        "fin_flag_number": 1.0 if tcp_flags.get("fin") else 0.0,
        "syn_flag_number": 1.0 if tcp_flags.get("syn") else 0.0,
        "rst_flag_number": 1.0 if tcp_flags.get("rst") else 0.0,
        "psh_flag_number": 1.0 if tcp_flags.get("psh") else 0.0,
        "ack_flag_number": 1.0 if tcp_flags.get("ack") else 0.0,
        "syn_count": 1.0 if tcp_flags.get("syn") else 0.0,
        "ack_count": 1.0 if tcp_flags.get("ack") else 0.0,
    }
    if rate is not None:
        out["rate"] = rate
    if iat is not None:
        out["iat"] = iat
    return out


def zeek_conn_to_network_flow(record: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """
    Map a Zeek conn.log JSON record into canonical KavachX V2 network features.
    Never fabricates unavailable fields.
    """
    proto_str = str(record.get("proto", "")).lower()
    proto_num = PROTO_MAP.get(proto_str)
    if proto_num is None:
        return None

    orig_pkts = float(record.get("orig_pkts") or 0)
    resp_pkts = float(record.get("resp_pkts") or 0)
    orig_bytes = float(record.get("orig_ip_bytes") or record.get("orig_bytes") or 0)
    resp_bytes = float(record.get("resp_ip_bytes") or record.get("resp_bytes") or 0)
    total_pkts = orig_pkts + resp_pkts
    total_bytes = orig_bytes + resp_bytes

    dur = record.get("duration")
    duration = max(float(dur), 1e-6) if dur is not None else None
    history = str(record.get("history") or "")
    service = str(record.get("service") or "").lower()
    dst_port = int(record.get("id.resp_p") or 0)

    out: Dict[str, Any] = {
        "protocol_type": proto_num,
        "tot_sum": total_bytes,
        "avg_pkt_len": (total_bytes / total_pkts) if total_pkts > 0 else 0.0,
        "number_packets": total_pkts,
        "tcp": 1 if proto_num == 6 else 0,
        "udp": 1 if proto_num == 17 else 0,
        "icmp": 1 if proto_num == 1 else 0,
        "http": 1 if (service == "http" or dst_port == 80) else 0,
        "https": 1 if (service == "ssl" or dst_port == 443) else 0,
        "dns": 1 if (service == "dns" or dst_port == 53) else 0,
        "ssh": 1 if (service == "ssh" or dst_port == 22) else 0,
        "arp": 0,
        "syn_flag_number": 1.0 if "S" in history else 0.0,
        "ack_flag_number": 1.0 if "A" in history else 0.0,
        "fin_flag_number": 1.0 if "F" in history else 0.0,
        "rst_flag_number": 1.0 if "R" in history else 0.0,
        "syn_count": float(history.count("S") + history.count("s")),
        "ack_count": float(history.count("A") + history.count("a")),
    }
    if duration is not None:
        out["rate"] = total_pkts / duration
        out["iat"] = duration / max(total_pkts - 1.0, 1.0)
    return out


def iter_telemetry_file(path: Path, fmt: str) -> Iterator[Dict[str, Any]]:
    mapper = suricata_eve_to_network_flow if fmt == "suricata" else zeek_conn_to_network_flow
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            rec = json.loads(line)
            mapped = mapper(rec)
            if mapped is not None:
                yield mapped


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    parser = argparse.ArgumentParser(description="KavachX V2 Zeek/Suricata telemetry adapter & replay CLI")
    parser.add_argument("--format", required=True, choices=["zeek", "suricata"])
    parser.add_argument("--input", required=True, help="Path to conn.log (JSON lines) or eve.json")
    parser.add_argument("--endpoint", default="http://localhost:8000/v2/predict/batch")
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    flows = list(iter_telemetry_file(Path(args.input), args.format))
    logger.info("Parsed %d valid %s flows from %s", len(flows), args.format, args.input)
    if args.dry_run:
        if flows:
            print(json.dumps(flows[0], indent=2))
        return

    import httpx

    with httpx.Client(timeout=10.0) as client:
        for i in range(0, len(flows), args.batch_size):
            batch = flows[i : i + args.batch_size]
            resp = client.post(args.endpoint, json={"flows": batch})
            resp.raise_for_status()
            logger.info("Batch %d-%d -> %d predictions", i, i + len(batch), len(resp.json().get("predictions", [])))


if __name__ == "__main__":
    main()
