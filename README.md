# claude-usage-guard

Budget-enforcing queueing proxy for the Anthropic API. Sits between clients and Anthropic, tracks rolling-window token usage, and queues non-urgent requests when limits are approached.

```mermaid
flowchart LR
    C[Client\nANTHROPIC_BASE_URL] --> API[FastAPI :8318]
    API --> Budget[Budget Policy\nrolling windows]
    Budget -->|OK| Upstream[CLIProxyAPI :8317\nor Anthropic direct]
    Budget -->|over + interactive| E[429 + reset ETA]
    Budget -->|over + queueable| Q[Job Queue\nSQLite]
    Q -->|budget clears| Upstream
    API --> Metrics[/metrics\nPrometheus :8318]
```

## Quick Start

```bash
cp config/config.example.yaml config.yaml
# edit config.yaml: set upstream.base_url and plan.limits
./start.sh
# or: python -m src.main --config config.yaml

# Health check
curl http://localhost:8318/status | jq
```

Point clients at `http://127.0.0.1:8318` via `ANTHROPIC_BASE_URL`.

## Stack

| Component        | Tech                    |
| ---------------- | ----------------------- |
| API server       | Python FastAPI          |
| Storage          | SQLite (aiosqlite)      |
| Token estimation | tiktoken                |
| HTTP client      | httpx (async)           |
| Metrics          | Prometheus (`/metrics`) |
| Scheduling       | APScheduler             |
| Logging          | structlog               |
| macOS service    | LaunchAgent plist       |

## Budget Windows

| Window         | Default limit | Reset        |
| -------------- | ------------- | ------------ |
| 5-hour rolling | 220K tokens   | Continuous   |
| Daily          | 500K tokens   | UTC midnight |
| Weekly         | 2M tokens     | Monday       |
| Daily cost     | $200 USD      | UTC midnight |

Thresholds: soft 70%, hard 90%, critical 95%.

## API

| Endpoint        | Method     | Purpose                                         |
| --------------- | ---------- | ----------------------------------------------- |
| `/v1/messages`  | POST       | Proxy endpoint (Anthropic-compatible)           |
| `/health`       | GET        | Liveness check                                  |
| `/status`       | GET        | Usage vs limits + warnings                      |
| `/usage`        | GET        | Detailed breakdown (`?hours=24&group_by=model`) |
| `/metrics`      | GET        | Prometheus metrics                              |
| `/jobs`         | GET        | List queued jobs                                |
| `/jobs/{id}`    | GET/DELETE | Job status / cancel                             |
| `/admin/config` | GET        | Current config (redacted)                       |

### Queue Mode Headers

```
X-Queue-Mode: interactive  # 429 if over budget (default)
X-Queue-Mode: queueable    # defer to queue if over budget
X-Priority: 1-10           # queue ordering
X-Source: droid            # caller identifier
```
