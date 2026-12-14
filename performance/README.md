# Performance and monitoring test suite

This suite compares the Equipment Lending System at **10, 20, 50, and 100 concurrent users**, using **Locust + Docker Stats + Jaeger**. The Jupyter Notebook contains **no fabricated measurements**; charts appear after real test runs.

## Setup

1. Copy the files into the repository preserving paths: `locustfile.py` and `requirements-performance.txt` at the project root; `performance/` with the scripts and notebook.
2. Use a Python virtual environment (Python 3.13 recommended) and install:

   ```bash
   python -m pip install -r requirements-performance.txt
   ```
3. Run Docker Compose and confirm the gateway and Jaeger respond. Change the host URLs if yours differ:

   ```bash
   docker compose ps
   curl http://localhost:18080/health
   curl http://localhost:16686/api/services
   ```

4. Run all four load levels automatically **from the repository root**:

   ```bash
   python performance/run_suite.py --host http://localhost:18080 --users 10 20 50 100 --duration 3m --spawn-rate 10
   ```

   You may preview commands without running them:

   ```bash
   python performance/run_suite.py --dry-run
   ```

   Each stage collects Locust endpoint CSVs and HTML reports, Docker CPU/memory samples, and up to 500 Jaeger traces for the same time window. `results/run_manifest.json` records run times and exit codes. A nonzero Locust exit code often means requests failed and is valuable **result data**, not a reason to suppress failures.

5. Launch Jupyter and run all notebook cells:

   ```bash
   python -m notebook performance/Performance_Analysis.ipynb
   ```

   The notebook displays throughput, failure rate, response-time, CPU, memory, and per-service Jaeger span comparisons. Save or export the notebook **after** real measurements are present; do not present the provided synthetic example charts as application data.

## Workload

`MixedWorkloadUser` generates `GET /equipment`, `GET /loans`, `POST /equipment`, `POST /loans`, and `POST /loans/{id}/cancel`. Each workflow uses a unique equipment ID to avoid artificial loan conflicts. The load test **creates persistent test records**; use only a disposable development environment. The `ReadOnlyUser` variant avoids writes if needed:

```bash
python performance/run_suite.py --user-class ReadOnlyUser --users 10 20 50 100
```

**Fair-comparison note:** Running 10→100 users sequentially while creating records makes the database larger in later stages. Restoring an identical disposable dataset for each stage is more rigorous; otherwise document that limitation in the notebook.

## Measurement interpretation

- **Locust:** API request throughput (RPS), P95 HTTP response time, failure rate, and endpoint summaries. It measures **external API latency**.
- **Docker Stats:** per-container CPU (% and estimated cores), memory (MiB), cumulative network and block I/O. CPU can exceed 100% on multicore hosts; the example 1-core limit is not assumed to be configured.
- **Jaeger:** the exporter queries Jaeger 2.23's internal UI JSON endpoint for traces during each stage, then the notebook matches `POST /loans` server spans and `GET /equipment/{equipment_id}` server spans in the **same trace**. Server spans are inclusive: the Loan span includes the Equipment HTTP request and must not be added to it.
- **Sampling:** Jaeger exports are limited to 500 traces per stage by default, so results are based on a trace *sample*, not the entire request population. Increase `--jaeger-limit` if the sample contains too few loan-creation traces. Jaeger's query JSON endpoint is internal and may change between versions; if export fails, export JSON via the Jaeger UI into `results/jaeger_<users>.json`.
- **Failures:** At high load, SQLite write contention may increase latency or cause errors. Do not hide these failures; include them in the assessment.

## Final quality assessment

For **observability**, capture a Jaeger view showing both Loan and Equipment services in one trace. For **resilience**, separately stop Equipment using `docker compose stop equipment`, test unaffected reads and equipment-dependent operations, then restore it with `docker compose start equipment` and retest. For **modularity**, document service-owned databases and separate Docker images. Record the observed results in notebook Section 6.

### Notes

The scripts should be run on your own machine while Docker Compose is running. They do **not** delete or reset any Docker volume. `results/` is gitignored within the included folder; explicitly share the real output files for your professor if required. The `resource_monitor.py` relies on Docker CLI `docker stats` and needs Docker Desktop in Linux container mode.
