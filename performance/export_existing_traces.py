"""Retry Jaeger v3 exports for already completed Locust stages.

This does NOT rerun load tests, change databases, or rewrite Locust CSV/HTML.
It uses run_manifest.json time windows to recover trace data from Jaeger,
subject to Jaeger's retention window and available trace history.
"""

import argparse
import json
from datetime import datetime
from pathlib import Path

from jaeger_export import export_jaeger


def seconds(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="results")
    parser.add_argument("--jaeger-url", default="http://127.0.0.1:16686")
    parser.add_argument("--limit", type=int, default=500)
    args = parser.parse_args()

    base = Path(args.output)
    manifest_path = base / "run_manifest.json"
    if not manifest_path.exists():
        parser.error(f"Cannot find {manifest_path}; run_suite.py must finish a stage first")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for stage in manifest.get("stages", []):
        users = int(stage["users"])
        print(f"Recovering Jaeger traces for {users} users...")
        count = export_jaeger(args.jaeger_url, seconds(stage["started_at"]),
                              seconds(stage["ended_at"]), args.limit,
                              base / f"jaeger_{users}.json")
        stage["jaeger_trace_count_sampled"] = count
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print("Export recovery complete. Review jaeger_*.json and run the notebook.")


if __name__ == "__main__":
    main()
