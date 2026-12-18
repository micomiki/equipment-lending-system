"""Sample Docker Compose CPU, memory, network and block I/O into CSV.

Run from the repository root while Docker Compose services are running.
The script does not use or alter application database content.
"""

import argparse
import csv
import json
import re
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

SERVICES = ("equipment", "loan", "web", "gateway", "rabbitmq", "loan_consumer", "jaeger")
COLUMNS = [
    "timestamp_utc", "service", "container", "cpu_percent", "cpu_cores",
    "memory_mib", "memory_percent", "network_rx_mb", "network_tx_mb",
    "block_read_mb", "block_write_mb",
]
UNITS = {"B": 1, "kB": 1000, "MB": 1000**2, "GB": 1000**3,
         "KiB": 1024, "MiB": 1024**2, "GiB": 1024**3,
         "TiB": 1024**4, "TB": 1000**4}


def as_bytes(value):
    value = str(value).strip()
    m = re.match(r"^([\d.]+)\s*([kMGT]?i?B)$", value)
    return float(m.group(1)) * UNITS[m.group(2)] if m else float("nan")


def pair_to_mb(value):
    try:
        left, right = str(value).split("/", 1)
        return round(as_bytes(left) / 1e6, 4), round(as_bytes(right) / 1e6, 4)
    except (ValueError, KeyError):
        return float("nan"), float("nan")


def execute(args):
    return subprocess.run(args, text=True, capture_output=True, check=True, timeout=30).stdout


def compose_containers():
    containers = {}
    for service in SERVICES:
        try:
            ids = execute(["docker", "compose", "ps", "-q", service]).split()
            for cid in ids:
                name = execute(["docker", "inspect", "--format", "{{.Name}}", cid]).strip().lstrip("/")
                containers[name] = (cid, service)
        except (OSError, subprocess.SubprocessError):
            continue
    return containers


def take_snapshot(containers):
    ids = [cid for cid, _service in containers.values()]
    if not ids:
        return []
    raw = execute(["docker", "stats", "--no-stream", "--format", "{{json .}}", *ids])
    stamp = datetime.now(timezone.utc).isoformat()
    rows = []
    for line in raw.splitlines():
        if not line.strip():
            continue
        entry = json.loads(line)
        name = entry.get("Name", "")
        service = containers.get(name, (None, "unknown"))[1]
        # Docker CPU% can exceed 100% on multicore systems.
        cpu = float(str(entry.get("CPUPerc", "0")).strip().rstrip("%"))
        memory_raw = str(entry.get("MemUsage", "0B / 0B")).split("/", 1)[0].strip()
        memory_mib = as_bytes(memory_raw) / (1024**2)
        mem_percent = float(str(entry.get("MemPerc", "0")).strip().rstrip("%"))
        net_rx, net_tx = pair_to_mb(entry.get("NetIO", "0B / 0B"))
        blk_read, blk_write = pair_to_mb(entry.get("BlockIO", "0B / 0B"))
        rows.append({
            "timestamp_utc": stamp, "service": service, "container": name,
            "cpu_percent": cpu, "cpu_cores": cpu / 100,
            "memory_mib": round(memory_mib, 3), "memory_percent": mem_percent,
            "network_rx_mb": net_rx, "network_tx_mb": net_tx,
            "block_read_mb": blk_read, "block_write_mb": blk_write,
        })
    return rows


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", required=True, help="CSV output, e.g. results/resources_10.csv")
    p.add_argument("--interval", type=float, default=5.0, help="Seconds between samples")
    args = p.parse_args()
    path = Path(args.output)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=COLUMNS)
        writer.writeheader()
        while True:
            containers = compose_containers()
            try:
                for row in take_snapshot(containers):
                    writer.writerow(row)
                out.flush()
            except (OSError, subprocess.SubprocessError, ValueError, json.JSONDecodeError) as err:
                print(f"[resource-monitor] Sample failed: {err}", flush=True)
            time.sleep(max(args.interval, 0.5))


if __name__ == "__main__":
    main()
