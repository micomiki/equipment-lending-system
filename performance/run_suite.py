"""Run Locust at 10/20/50/100 users, sample Docker, and export Jaeger traces.

Run this from the Equipment Lending System repository root. Runs are sequential.
IMPORTANT: MixedWorkloadUser creates persistent equipment/loan test records.
"""

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from jaeger_export import export_jaeger


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--host", default="http://127.0.0.1:18080", help="Gateway host URL")
    p.add_argument("--jaeger-url", default="http://127.0.0.1:16686")
    p.add_argument("--users", type=int, nargs="+", default=[10, 20, 50, 100])
    p.add_argument("--duration", default="3m", help="Locust per-stage duration")
    p.add_argument("--spawn-rate", type=float, default=10.0)
    p.add_argument("--monitor-interval", type=float, default=5.0)
    p.add_argument("--jaeger-limit", type=int, default=500, help="Maximum traces per stage (sample)")
    p.add_argument("--output", default="results")
    p.add_argument("--user-class", default="MixedWorkloadUser", choices=["MixedWorkloadUser", "ReadOnlyUser"])
    p.add_argument("--skip-jaeger", action="store_true")
    p.add_argument("--no-monitor", action="store_true")
    p.add_argument("--dry-run", action="store_true", help="Print commands without executing")
    args = p.parse_args()
    result_dir = Path(args.output)
    result_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = result_dir / "run_manifest.json"
    manifest = {"generated_at": utc_now(), "host": args.host, "user_class": args.user_class,
                "stages": [], "note": "Results are measurements, not synthetic figures."}

    for users in args.users:
        if users < 1:
            p.error("User counts must be >= 1")
        prefix = result_dir / f"load_{users}"
        command = [sys.executable, "-m", "locust", "-f", "locustfile.py", args.user_class,
                   "--headless", "--host", args.host, "--users", str(users),
                   "--spawn-rate", str(args.spawn_rate), "--run-time", args.duration,
                   "--reset-stats", "--stop-timeout", "10",
                   "--csv", str(prefix), "--csv-full-history",
                   "--html", str(prefix) + ".html"]
        print(f"\n=== {users} concurrent users ({args.user_class}) ===", flush=True)
        print(" ".join(command), flush=True)
        if args.dry_run:
            continue
        monitor = None
        monitor_log = None
        if not args.no_monitor:
            monitor_log = (result_dir / f"resource_monitor_{users}.log").open("w", encoding="utf-8")
            monitor = subprocess.Popen(
                [sys.executable, "performance/resource_monitor.py", "--output",
                 str(result_dir / f"resources_{users}.csv"), "--interval", str(args.monitor_interval)],
                stdout=monitor_log, stderr=subprocess.STDOUT,
            )
        started = time.time()
        started_at = utc_now()
        code = -1
        try:
            with (result_dir / f"locust_{users}.log").open("w", encoding="utf-8") as log:
                code = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=False).returncode
        finally:
            ended = time.time()
            ended_at = utc_now()
            if monitor is not None:
                monitor.terminate()
                try:
                    monitor.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    monitor.kill()
                    monitor.wait()
            if monitor_log is not None:
                monitor_log.close()
        print(f"  Locust exit code: {code} (nonzero may mean requests failed)")
        time.sleep(3)  # allow asynchronous span export to finish
        sample_size = 0
        if not args.skip_jaeger:
            sample_size = export_jaeger(args.jaeger_url, started, ended,
                                        args.jaeger_limit, result_dir / f"jaeger_{users}.json")
        manifest["stages"].append({
            "users": users, "started_at": started_at, "ended_at": ended_at,
            "locust_exit_code": code, "jaeger_trace_count_sampled": sample_size,
        })
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    if args.dry_run:
        print("\nDry run only. No tests were executed or data collected.")
    else:
        print(f"\nCompleted. Open performance/Performance_Analysis.ipynb; results in {result_dir}/")


if __name__ == "__main__":
    main()
