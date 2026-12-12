# Equipment Lending System

A containerized equipment lending application built with **Python/FastAPI**, **Nginx**, **RabbitMQ**, **SQLite**, **OpenTelemetry**, and **Jaeger**. It was developed for the university Continuous Integration and Delivery course.

The application lets users manage equipment, create and cancel date-based loans, and check availability. Its frontend communicates with two independently packaged backend microservices through an Nginx API gateway. Each microservice owns a separate database. RabbitMQ synchronizes equipment changes asynchronously, while direct HTTP calls are used when the Loan Service must validate equipment. OpenTelemetry and Jaeger provide distributed tracing across these calls.

## Architecture

```mermaid
flowchart LR
    Browser[Browser] --> Web[Web frontend :8000]
    Web --> Gateway[Nginx gateway :8080 internal]
    Gateway --> Equipment[Equipment Service :8001]
    Gateway --> Loan[Loan Service :8002]

    Equipment --> EquipmentDB[(equipment.db / equipment_data)]
    Loan --> LoanDB[(loans.db / loan_data)]
    Loan -->|HTTP equipment validation| Equipment

    Equipment -->|equipment.created / equipment.updated| RabbitMQ[RabbitMQ :5672]
    RabbitMQ --> Consumer[Loan event consumer]
    Consumer -->|upsert equipment_cache| LoanDB

    Loan -.->|OpenTelemetry OTLP| Jaeger[Jaeger :4318]
    Equipment -.->|OpenTelemetry OTLP| Jaeger
```

| Component | Source / configuration | Responsibility |
| --- | --- | --- |
| Web frontend | `web/main.py`, `templates/`, `static/` | Dashboard, HTML forms, equipment and loan views, availability search |
| API gateway | `gateway/nginx.conf` | Routes `/equipment` and `/loans` requests to their respective services |
| Equipment Service | `services/equipment_service/` | Manages equipment and publishes change events |
| Loan Service | `services/loan_service/` | Manages loans, dates, cancellations, and overlap rules |
| Equipment database | `equipment_data` volume | Stores `/data/equipment.db` |
| Loan database | `loan_data` volume | Stores `/data/loans.db`, including `equipment_cache` and deletion guards |
| RabbitMQ | `rabbitmq:4-management` | Transports equipment-change events |
| Loan Consumer | `messaging/consumer.py` | Updates the Loan Service's equipment cache from RabbitMQ events |
| OpenTelemetry | Instrumentation in Equipment and Loan services | Records incoming FastAPI requests, outgoing HTTPX requests, and trace context |
| Jaeger | `jaeger` service in `compose.yaml` | Receives and visualizes distributed traces |

**Docker Compose runs seven services:** `web`, `gateway`, `equipment`, `loan`, `rabbitmq`, `loan_consumer`, and `jaeger`.

The Equipment and Loan services each have their **own Dockerfile and SQLite volume**. The Loan Consumer shares `loan_data` with the Loan Service because it maintains the Loan Service's local cache; it never opens `equipment.db`. The web frontend does not open either database.

### Communication and data ownership

- **Direct HTTP:** The Loan Service calls `http://equipment:8001` to verify equipment during loan creation. If Equipment is unavailable, the request cannot be validated.
- **RabbitMQ:** Equipment creation and updates publish events that the Loan Consumer processes asynchronously into `loans.db`.
- **Tracing:** OpenTelemetry propagates a trace ID through the Loan-to-Equipment HTTP call. Both services export spans to Jaeger at `http://jaeger:4318` inside Docker.

The Equipment Service is the source of truth for equipment data. Its events support a separate loan-side read model; they are not a replacement for the live validation call.

## Domain Concept Map

![Domain Concept Map: Equipment Lending System](images/Equipment_Lending.jpg)

The business domain has two main areas: **Equipment Catalog** and **Loan Management**. A **User** creates, changes, or cancels a **Loan**, and each loan references one **Equipment** item. An **Administrator** manages equipment. These are conceptual roles; the current application does not implement user authentication or role-based authorization.

### Business rules

- Active loans for the same equipment **cannot have overlapping date ranges**, including on the start/end boundaries.
- Dates use ISO `YYYY-MM-DD`; the end date must be on or after the start date.
- Loans can be **active** or **cancelled**. Cancelled loans no longer block availability and cannot be changed.
- The Equipment Service exposes active equipment. The deletion lifecycle and guard table exist, but **equipment deletion is not yet a supported application feature**.
- Loans store an `equipment_id` reference. Because the databases are separate, there is no cross-database foreign key. The Loan Service validates the equipment through HTTP.

### Supporting technical models

| Model | Purpose | Location |
| --- | --- | --- |
| `equipment_cache` | Locally stores equipment ID, name, description, and status received from events | `loans.db`, updated by Loan Consumer |
| `equipment_deletion_guards` | Supports an unfinished coordinated deletion workflow | `loans.db` |

## Prerequisites

- Docker Desktop running **Linux containers**, with Docker Compose.
- Git and a terminal (the examples use Windows Git Bash).
- Python and `pip` for running tests locally; **Python 3.13** is used by the CI jobs. Use a project virtual environment.

## Start the application with Docker

From the project root:

```bash
docker compose config --quiet
docker compose up -d --build
docker compose ps
```

The initial launch builds the Python images and starts all seven services. The health checks cover the Equipment Service, Loan Service, and RabbitMQ.

### Local addresses

These addresses reflect the **Checkpoint 7 development configuration** with the Windows host gateway port changed to `18080`. Internal Docker service ports are unchanged.

| Address | Purpose |
| --- | --- |
| `http://localhost:8000` | Web frontend (when mapped to host port 8000) |
| `http://localhost:8000/ui/equipment` | Equipment management |
| `http://localhost:8000/ui/loans` | Loan management |
| `http://localhost:8000/ui/availability` | Availability search |
| `http://localhost:18080/health` | Nginx gateway health check |
| `http://localhost:18080/equipment` | Equipment API via gateway |
| `http://localhost:18080/loans` | Loan API via gateway |
| `http://localhost:15672` | RabbitMQ management UI |
| `http://localhost:16686` | Jaeger trace visualization UI |

**Important:** The gateway listens on **port 8080 inside Docker**, but is published on **host port 18080** in the current setup. Equipment (`8001`) and Loan (`8002`) are reachable by other Docker services without publishing those ports on Windows. Do not expect `localhost:8001` or `localhost:8002` to work when their `ports:` entries are removed. If you also remapped the web frontend to host port `18000`, use `http://localhost:18000` for its URLs above.

For example, the gateway mapping in `compose.yaml` is:

```yaml
  gateway:
    ports:
      - "127.0.0.1:18080:8080"
```

The RabbitMQ credentials configured in `compose.yaml` are for **local development only**. Do not expose the broker or the unauthenticated Jaeger UI to untrusted networks.

Stop containers without deleting data:

```bash
docker compose down
```

**Do not run `docker compose down -v`** unless you intentionally want to delete the equipment, loan, and RabbitMQ Docker volumes.

## Features and API reference

**Equipment:** View, add, and edit equipment records. **Loans:** Create, list, reschedule, and cancel loans for existing equipment. **Availability:** Exclude equipment with overlapping active loans for the requested period.

The gateway preserves the original backend paths; it does not add an `/api` prefix.

| Method | Gateway path | Function |
| --- | --- | --- |
| `GET` | `/equipment` | List active equipment |
| `GET` | `/equipment/{equipment_id}` | Get an active equipment item |
| `POST` | `/equipment` | Create equipment |
| `PATCH` | `/equipment/{equipment_id}` | Update equipment |
| `GET` | `/loans` | List loans |
| `GET` | `/loans/{loan_id}` | Get a loan |
| `POST` | `/loans` | Create a loan |
| `PATCH` | `/loans/{loan_id}` | Change loan dates |
| `POST` | `/loans/{loan_id}/cancel` | Cancel a loan |
| `GET` | `/loans/active/equipment/{equipment_id}` | Check active loans for equipment |

There is no supported equipment `DELETE` endpoint in the current application.

### Example: create equipment and a loan

From Git Bash, create a new item:

```bash
curl -i -X POST http://localhost:18080/equipment \
  -H "Content-Type: application/json" \
  -d '{"name":"Demo Laptop","description":"Equipment Lending demonstration"}'
```

Take the `id` from its response. **Replace `3` below with the returned ID**, and use dates that are not already booked:

```bash
curl -i -X POST http://localhost:18080/loans \
  -H "Content-Type: application/json" \
  -d '{"equipment_id":3,"start_date":"2027-05-01","end_date":"2027-05-02"}'
```

A successful loan creation returns **HTTP 201**. A conflicting active loan for the same dates returns **HTTP 409**.

## RabbitMQ event synchronization

The existing message flow is:

1. Equipment is created or updated in `equipment.db`.
2. `messaging/publisher.py` publishes `equipment.created` or `equipment.updated` to the topic exchange `equipment.events`.
3. The Loan Consumer listens on the queue `loan.equipment.cache` for `equipment.*` routing keys.
4. `messaging/consumer.py` upserts the equipment data into **`equipment_cache` inside `loans.db`** and acknowledges the event after processing.

Verify the consumer is running:

```bash
docker compose logs --tail=40 loan_consumer
```

After creating an equipment item, inspect the cache:

```bash
docker compose exec loan python -c "import sqlite3; c=sqlite3.connect('/data/loans.db'); print(c.execute('SELECT * FROM equipment_cache').fetchall()); c.close()"
```

RabbitMQ's local dashboard is available at `http://localhost:15672`.

**Consistency limitation:** Event publication occurs after the Equipment Service's database commit, without a transactional outbox. Failed publications can leave the cache behind the authoritative equipment record. The current consumer does not provide complete event-version ordering or end-to-end recovery guarantees. Loan creation still validates equipment synchronously through HTTP.

## Independent databases

Equipment and Loan own **different SQLite files and different Docker volumes**:

| Service or process | Database file | Docker volume |
| --- | --- | --- |
| Equipment Service | `/data/equipment.db` | `equipment_data` |
| Loan Service | `/data/loans.db` | `loan_data` |
| Loan Consumer | `/data/loans.db` | `loan_data` (belongs to Loan Service) |

To inspect the table names in each database:

```bash
docker compose exec equipment python -c "import sqlite3; c=sqlite3.connect('/data/equipment.db'); print(c.execute('SELECT name FROM sqlite_master WHERE type=?', ('table',)).fetchall()); c.close()"

docker compose exec loan python -c "import sqlite3; c=sqlite3.connect('/data/loans.db'); print(c.execute('SELECT name FROM sqlite_master WHERE type=?', ('table',)).fetchall()); c.close()"
```

The Equipment database contains `equipment`. The Loan database contains `loans`, `equipment_cache`, and `equipment_deletion_guards` after initialization. SQLite may also create its internal `sqlite_sequence` table.

These databases are kept across ordinary container restarts. Changing from the earlier shared-database design does **not** automatically migrate historical records.

## Distributed tracing with OpenTelemetry and Jaeger — Checkpoint 7

The project instruments the **Loan Service** and **Equipment Service** with OpenTelemetry. FastAPI instrumentation records incoming HTTP requests; HTTPX instrumentation records outgoing calls and propagates trace context. Both services send spans to **Jaeger** over OTLP HTTP using the Docker-network endpoint `http://jaeger:4318`.

- OpenTelemetry is responsible for instrumentation, trace context, and exporting spans.
- Jaeger receives, searches, and visualizes traces at `http://localhost:16686`.
- The initial demonstration traces the **direct Loan → Equipment HTTP call**. RabbitMQ message propagation is not included in this same trace.

The two services use the following tracing configuration in `compose.yaml` (with distinct service names):

```yaml
OTEL_SERVICE_NAME: loan-service              # equipment-service in the other service
OTEL_TRACES_EXPORTER: otlp
OTEL_METRICS_EXPORTER: none
OTEL_LOGS_EXPORTER: none
OTEL_EXPORTER_OTLP_PROTOCOL: http/protobuf
OTEL_EXPORTER_OTLP_ENDPOINT: http://jaeger:4318
OTEL_TRACES_SAMPLER: always_on
```

Their Docker Compose startup commands invoke `opentelemetry-instrument` before `uvicorn`. The Python dependencies in `requirements.txt` include the OpenTelemetry distribution, OTLP exporter, FastAPI instrumentation, and HTTPX instrumentation.

### Reproduce a two-service trace

1. Start the Docker Compose stack and open `http://localhost:16686`.
2. Create a loan through the gateway at `http://localhost:18080/loans` using an existing active equipment ID and free dates (the example above can be used).
3. In Jaeger, select **`loan-service`** and search for recent traces.
4. Open the **`POST /loans`** trace and verify that it includes both `loan-service` and `equipment-service` spans under one trace ID.

The recorded Checkpoint 7 demonstration on **December 12, 2026** showed:

| Measurement | Observed value |
| --- | --- |
| Microservices in the trace | **2** (`loan-service`, `equipment-service`) |
| Total spans | **8** |
| Trace duration | **25.9 ms** |
| Trace depth | **4** |
| `POST /loans` | **HTTP 201 Created** |
| `GET /equipment/{equipment_id}` | **HTTP 200 OK** |

![Jaeger trace across Loan Service and Equipment Service](images/jaeger_trace.webp)

*The screenshot shows one distributed trace containing spans from both microservices. Trace timings vary between runs.*

**Development note:** `OTEL_TRACES_SAMPLER: always_on` is useful for demonstrating traces but can generate excessive telemetry in production. The current Jaeger setup is for local demonstration, not a production observability deployment.

## Local development and testing

Use a virtual environment when working outside Docker. On Windows Git Bash with Python 3.13 available:

```bash
py -3.13 -m venv .venv
source .venv/Scripts/activate
python -m pip install -r requirements-dev.txt
python -m pip install ruff
```

If `.venv` already exists, just activate it. Confirm that `python` points to `.venv/Scripts/python.exe` rather than a different system installation. On macOS/Linux, use `python3 -m venv .venv` and `source .venv/bin/activate`.

### Unit/API tests and code quality

```bash
python -m pytest -q
python -m ruff check web/ clients/ services/ messaging/ tests/
```

The existing suite contains 26 unit/API tests covering the frontend and both services. The exact pass count depends on your current checked-out revision.

### Live microservices integration tests

Start the Docker services before running integration tests:

```bash
docker compose up -d --build
GATEWAY_URL=http://localhost:18080 python -m pytest -v tests/integration_microservices.py
```

The three integration tests verify gateway access, database isolation, and a real equipment-event-to-loan workflow. **The latest reported live run passed all 3 integration tests** after the Jaeger changes.

Because these tests create real records, use a disposable test stack when possible. The integration suite does **not** automatically assert Jaeger spans; the Jaeger UI screenshot above is the manual verification for Checkpoint 7.

## Continuous integration (GitLab CI and GitHub Actions)

The repository includes `.gitlab-ci.yml` (configured for the local Windows PowerShell runner tagged `windows-local`) and `.github/workflows/ci.yml` (Ubuntu runners). The configured checks cover:

- Unit/API tests with pytest.
- Python code quality with Ruff.
- Docker Compose configuration validation.
- Separate Docker image builds for the web, Equipment, and Loan services.
- Live integration tests against an isolated Docker Compose project with temporary database volumes.

CI uses `compose.ci.yaml` to avoid conflicting with the developer's running containers. With Jaeger added to the main Compose file, **ensure the CI override disables Jaeger's published host UI port**:

```yaml
services:
  jaeger:
    ports: !override []
```

Combine that stanza with the existing service overrides in `compose.ci.yaml` rather than replacing them. The `!override` syntax requires Docker Compose 2.24.4 or newer. Check both local and CI configurations:

```bash
docker compose config --quiet
docker compose -f compose.yaml -f compose.ci.yaml config --quiet
```

After pushing, review the **latest** GitLab and GitHub Actions pipeline runs for the new commit. Previously successful pipelines do not by themselves validate the new Jaeger changes.

## Project structure

```text
equipment_lending/
├── web/                          # FastAPI web frontend
│   └── main.py
├── clients/                      # HTTP clients for backend APIs
│   ├── equipment_client.py
│   └── loan_client.py
├── services/
│   ├── equipment_service/        # API, database, models, Dockerfile
│   └── loan_service/             # API, database, models, Dockerfile
├── messaging/
│   ├── publisher.py              # RabbitMQ equipment events
│   └── consumer.py               # Loan-side cache synchronization
├── gateway/
│   └── nginx.conf                # API gateway routing
├── templates/                    # HTML templates
├── static/                       # CSS
├── tests/
│   ├── test_web_frontend.py
│   ├── test_equipment_service.py
│   ├── test_loan_service.py
│   └── integration_microservices.py
├── images/
│   ├── Equipment_Lending.jpg     # Domain concept map
│   └── jaeger_trace.webp         # Checkpoint 7 trace screenshot
├── .github/workflows/ci.yml     # GitHub Actions
├── .gitlab-ci.yml                # GitLab CI
├── Dockerfile                    # Web frontend image
├── compose.yaml                  # Seven services including Jaeger
├── compose.ci.yaml               # Isolated CI test overrides
├── requirements.txt              # App and tracing dependencies
├── requirements-dev.txt
├── .dockerignore
├── .gitignore
└── README.md
```

