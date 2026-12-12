# Equipment Lending System

A web-based equipment inventory and loan management application built with **FastAPI microservices**, **Nginx**, **RabbitMQ**, and **SQLite**. It supports equipment management, date-based loans, and availability searches. **OpenTelemetry** and **Jaeger** provide visibility into requests across services.

## Features

- **Equipment catalog:** Add, view, and update equipment records.
- **Loan management:** Create, reschedule, view, and cancel loans.
- **Availability search:** Find equipment without overlapping active loans for a selected period.
- **Independent service databases:** Equipment and Loan services own separate SQLite files and Docker volumes.
- **Asynchronous events:** RabbitMQ sends equipment-change notifications to a loan-side cache consumer.
- **Distributed tracing:** Follow a loan request across the Loan and Equipment services in Jaeger.
- **Automated checks:** Unit/API tests, live integration tests, linting, and Docker builds in CI.

## Architecture

```mermaid
flowchart TD
    Browser[Browser] --> Web[Web frontend]
    Web --> Gateway[Nginx API gateway]
    Gateway --> Equipment[Equipment Service]
    Gateway --> Loan[Loan Service]

    Equipment --> EquipmentDB[(equipment.db)]
    Loan --> LoanDB[(loans.db)]
    Loan -->|HTTP equipment validation| Equipment

    Equipment -->|equipment.created / equipment.updated| RabbitMQ[RabbitMQ]
    RabbitMQ --> Consumer[Loan event consumer]
    Consumer -->|update equipment_cache| LoanDB

    Loan -.->|OpenTelemetry spans| Jaeger[Jaeger]
    Equipment -.->|OpenTelemetry spans| Jaeger
```

| Component | Location | Responsibility |
| --- | --- | --- |
| Web frontend | `web/`, `templates/`, `static/` | Provides forms and equipment, loan, and availability pages |
| API gateway | `gateway/nginx.conf` | Routes `/equipment` and `/loans` API requests |
| Equipment Service | `services/equipment_service/` | Owns equipment records and publishes changes |
| Loan Service | `services/loan_service/` | Owns loans, availability rules, and the equipment cache |
| Loan Consumer | `messaging/consumer.py` | Applies equipment events to the Loan Service's cache |
| RabbitMQ | `rabbitmq` container | Delivers equipment-change events |
| Jaeger | `jaeger` container | Receives and displays distributed traces |

The **Equipment Service** stores `/data/equipment.db` in the `equipment_data` volume. The **Loan Service** stores `/data/loans.db` in `loan_data`. The Loan Consumer writes to the Loan Service's database, not to the Equipment Service's database. RabbitMQ has its own persistent volume.

Loan creation checks equipment through an HTTP request to the Equipment Service. Equipment-change events independently update the Loan Service's local `equipment_cache` table. The cache is not currently used as the authority for loan creation.

### Domain model

![Equipment Lending System domain concept map](images/Equipment_Lending.jpg)

A loan references one equipment item, and an item can be loaned multiple times on non-overlapping dates. The conceptual User and Administrator roles in the diagram describe domain responsibilities; authentication and role-based permissions are not implemented.

## Requirements

- [Docker Engine](https://docs.docker.com/engine/) or Docker Desktop with Linux container support
- [Docker Compose](https://docs.docker.com/compose/) (version 2.24.4 or newer for the CI override file)
- [Git](https://git-scm.com/) to clone the repository
- Python 3.13 and `pip` **only** if you want to run the tests outside Docker

## Quick start

Clone the repository and start the application from its root directory:

```bash
git clone https://github.com/micomiki/equipment-lending-system.git
cd equipment-lending-system

docker compose config --quiet
docker compose up -d --build
docker compose ps
```

Docker Compose builds the Python images and initializes the application databases on startup.

### Local services

The host ports depend on your `compose.yaml` configuration. The following are the usual local addresses when the default mappings are used:

| URL | Description |
| --- | --- |
| `http://localhost:8000` | Web application |
| `http://localhost:8000/ui/equipment` | Equipment management |
| `http://localhost:8000/ui/loans` | Loan management |
| `http://localhost:8000/ui/availability` | Availability search |
| `http://localhost:8080/health` | API gateway health check |
| `http://localhost:8080/equipment` | Equipment API |
| `http://localhost:8080/loans` | Loan API |
| `http://localhost:15672` | RabbitMQ management UI |
| `http://localhost:16686` | Jaeger tracing UI (when enabled) |

**Port configuration:** Docker services communicate using their service names and internal ports (`gateway:8080`, `equipment:8001`, and `loan:8002`), regardless of the host port mappings. If a host port is unavailable, change only its published mapping in `compose.yaml`. For example, `127.0.0.1:18080:8080` makes the gateway available at `http://localhost:18080` without changing internal service URLs. Use the resulting gateway address in the examples and integration tests below.

Equipment and Loan do not need publicly published host ports because the gateway and other containers can reach them on the Docker network.

Stop the application without removing stored data:

```bash
docker compose down
```

**Data persistence:** The `equipment_data`, `loan_data`, and `rabbitmq_data` volumes persist across normal container restarts. Running `docker compose down -v` deletes these volumes and their data.

## API

The Nginx gateway forwards requests using the following paths (without an `/api` prefix):

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/equipment` | List active equipment |
| `GET` | `/equipment/{equipment_id}` | Retrieve equipment |
| `POST` | `/equipment` | Create equipment |
| `PATCH` | `/equipment/{equipment_id}` | Update equipment |
| `GET` | `/loans` | List loans |
| `GET` | `/loans/{loan_id}` | Retrieve a loan |
| `POST` | `/loans` | Create a loan |
| `PATCH` | `/loans/{loan_id}` | Change loan dates |
| `POST` | `/loans/{loan_id}/cancel` | Cancel a loan |
| `GET` | `/loans/active/equipment/{equipment_id}` | List active loans for equipment |

### Create equipment and a loan

These commands use a Bash-compatible terminal. Set `API_BASE_URL` to the gateway address defined by your Compose port mapping:

```bash
export API_BASE_URL="http://localhost:8080"

curl -i -X POST "$API_BASE_URL/equipment" \
  -H "Content-Type: application/json" \
  -d '{"name":"Demo Laptop","description":"Portable computer"}'
```

Copy the returned equipment `id` and use it in the next request, replacing `1` as needed. Choose dates that do not overlap an existing active loan:

```bash
curl -i -X POST "$API_BASE_URL/loans" \
  -H "Content-Type: application/json" \
  -d '{"equipment_id":1,"start_date":"2030-01-10","end_date":"2030-01-12"}'
```

A successful creation returns **HTTP 201**; a conflicting active loan returns **HTTP 409**. Loan date ranges include both their start and end dates. Dates must use `YYYY-MM-DD` and the end date cannot be earlier than the start date. Cancelled loans no longer block availability.

## Event-driven synchronization

The equipment event flow is:

1. Equipment is created or updated in `equipment.db`.
2. `messaging/publisher.py` publishes `equipment.created` or `equipment.updated` to the `equipment.events` RabbitMQ exchange.
3. The Loan Consumer receives events from the `loan.equipment.cache` queue.
4. `messaging/consumer.py` updates the `equipment_cache` table in `loans.db`.

Inspect consumer activity:

```bash
docker compose logs --tail=50 loan_consumer
```

Inspect the cache:

```bash
docker compose exec loan python -c "import sqlite3; c=sqlite3.connect('/data/loans.db'); print(c.execute('SELECT * FROM equipment_cache').fetchall()); c.close()"
```

Events are processed asynchronously, so the cache can briefly lag behind Equipment Service data. Event publication is not coupled to the equipment database commit by a transactional outbox; failed publication can also leave the cache stale.

## Distributed tracing

OpenTelemetry instruments incoming FastAPI requests and outgoing HTTPX requests in the Loan and Equipment services. Trace context is propagated across the HTTP call, and spans are exported over OTLP to Jaeger.

To inspect a request across both services:

1. Start the Docker Compose stack with Jaeger enabled.
2. Create a loan through the gateway using the API example above or the web interface.
3. Open `http://localhost:16686` (or the published Jaeger UI port in your Compose file).
4. Search for recent traces from **`loan-service`** and open the loan-creation trace.
5. Verify that the same trace contains spans from **`loan-service`** and **`equipment-service`**.

![Distributed trace showing Loan Service and Equipment Service](images/jaeger_trace.webp)

The HTTP path is instrumented; RabbitMQ event propagation is not yet included in the same distributed trace. Jaeger in this setup is intended for local development and debugging.

## Development and testing

Create a virtual environment using a compatible Python version and install the application and test tools:

```bash
python -m venv .venv
```

Activate it with the command for your shell:

| Shell | Activate virtual environment |
| --- | --- |
| macOS / Linux (Bash or Zsh) | `source .venv/bin/activate` |
| Windows Git Bash | `source .venv/Scripts/activate` |
| Windows PowerShell | `.venv\Scripts\Activate.ps1` |

Then install dependencies:

```bash
python -m pip install -r requirements.txt pytest ruff
```

### Unit and API tests

```bash
python -m pytest -q
python -m ruff check web/ clients/ services/ messaging/ tests/
```

### Live microservices integration tests

Start the services first. The integration suite makes real API requests and checks gateway access, database isolation, equipment-event processing, and loan creation:

```bash
docker compose up -d --build
GATEWAY_URL=http://localhost:8080 python -m pytest -v tests/integration_microservices.py
```

If you use a different gateway host port, update `GATEWAY_URL` accordingly. These tests create records; run them against a disposable test stack rather than important application data.

CI jobs use a separate Compose project name for isolated data volumes and `compose.ci.yaml` to override published host ports. Validate the combined configuration with:

```bash
docker compose -f compose.yaml -f compose.ci.yaml config --quiet
```

## Continuous integration

The repository includes **GitHub Actions** (`.github/workflows/ci.yml`) and **GitLab CI** (`.gitlab-ci.yml`) configuration for automated quality checks:

- Python unit/API tests and Ruff linting
- Docker Compose configuration validation
- Individual Docker image builds
- Live integration tests against an isolated Compose stack

The GitLab pipeline requires a configured runner with Docker access. The GitHub Actions workflow runs on GitHub-hosted runners.

## Project structure

```text
equipment-lending-system/
├── clients/                   # HTTP clients for service APIs
├── gateway/nginx.conf         # Reverse proxy configuration
├── images/                    # Domain diagram and tracing example
├── messaging/                 # RabbitMQ publisher and consumer
├── services/
│   ├── equipment_service/     # Equipment API and database
│   └── loan_service/          # Loan API and database
├── static/                    # Frontend styles
├── templates/                 # Frontend HTML templates
├── tests/                     # Unit and integration tests
├── web/                       # FastAPI web frontend
├── .github/workflows/ci.yml   # GitHub Actions workflow
├── .gitlab-ci.yml             # GitLab pipeline
├── compose.yaml               # Local application stack
├── compose.ci.yaml            # Isolated CI test overrides
├── Dockerfile                 # Frontend image
├── requirements.txt           # Runtime dependencies
├── requirements-dev.txt       # Development dependency specification
└── README.md
```
