# CLAUDE.md

claude-usage-guard: FastAPI proxy that enforces token budgets via rolling time windows, pre-estimates tokens before forwarding, and queues non-urgent requests when over budget.

## Commands

```bash
# Start (reads config.yaml in cwd)
./start.sh
python -m src.main
python -m src.main --config /path/to/config.yaml --reload  # dev mode

# Check status
curl http://localhost:8318/status | jq
curl http://localhost:8318/health
curl http://localhost:8318/metrics

# List queued jobs
curl http://localhost:8318/jobs | jq

# Tests
pytest --tb=short -q
pytest --cov=src

# Linting
ruff check src/
ruff format src/

# macOS service
cp com.claude-usage-guard.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.claude-usage-guard.plist
launchctl list | grep claude-usage-guard

# Reset usage data (requires service stop)
rm data/usage.db
```

## Architecture

```
src/
  main.py                   → FastAPI app factory + lifespan (DB init, queue worker start/stop)
  config.py                 → AppConfig Pydantic model + load_config() (supports ${ENV_VAR} interpolation)
  database.py               → aiosqlite init/close, schema migrations
  models.py                 → Shared Pydantic models (UsageSummary, JobStatus, BudgetResult)
  api/
    proxy.py                → POST /v1/messages — main budget check + upstream forward
    status.py               → GET /status, /health, /usage, /metrics
    jobs.py                 → GET/DELETE /jobs, /jobs/{id}
    admin.py                → GET /admin/config, /admin/stats
  services/
    anthropic_client.py     → Shared httpx async client (streaming + non-streaming)
    budget_policy.py        → BudgetPolicy — checks all windows, returns allowed/reason/reset_eta
    queue_worker.py         → Background worker — polls SQLite queue, retries when budget clears
    token_estimator.py      → Pre-request token estimation via tiktoken (cl100k_base)
    usage_tracker.py        → Rolling window queries against SQLite usage_events table
config/
  config.example.yaml       → Annotated reference config
  config.max.yaml           → Max limits variant
data/usage.db               → SQLite DB (auto-created)
migrations/                 → SQL schema files
```

### Request Flow

```
POST /v1/messages
  → token_estimator: estimate tokens from request body
  → budget_policy: check all 4 windows (5h/day/week/cost)
  → if OK: forward via anthropic_client → record actual usage
  → if over + interactive: return 429 with reset ETA
  → if over + queueable: insert job to SQLite queue → return 202
  → queue_worker (background): polls every 30s, re-checks budget, processes pending jobs
```

### DB Schema (key tables)

```sql
usage_events(id, timestamp, model, input_tokens, output_tokens, cost_usd, source)
jobs(id, created_at, priority, status, request_json, response_json, error, processed_at)
```

## Key Files

| File                              | Purpose                                             |
| --------------------------------- | --------------------------------------------------- |
| `src/main.py`                     | App entry point, lifespan, router registration      |
| `src/config.py`                   | Config loading with env var interpolation           |
| `src/services/budget_policy.py`   | Core budget enforcement logic                       |
| `src/services/usage_tracker.py`   | Rolling window SQL queries                          |
| `src/services/token_estimator.py` | Pre-request token count (prevents budget overshoot) |
| `src/services/queue_worker.py`    | Background job processor                            |
| `src/api/proxy.py`                | Main proxy endpoint                                 |
| `config/config.example.yaml`      | Config reference                                    |
| `com.claude-usage-guard.plist`    | macOS LaunchAgent                                   |

## Configuration

Key `config.yaml` fields:

```yaml
server:
  host: "0.0.0.0"
  port: 8318

upstream:
  base_url: "http://127.0.0.1:8317" # CLIProxyAPI or direct Anthropic
  timeout_seconds: 300

plan:
  name: "enterprise_max"
  limits:
    tokens_per_5h: 220000
    tokens_per_day: 500000
    tokens_per_week: 2000000
    cost_per_day_usd: 200.00
  warnings:
    soft: 0.70
    hard: 0.90
    critical: 0.95

policy:
  pre_estimate_tokens: true # estimate before forwarding

queue:
  max_pending_jobs: 100
  worker_interval_seconds: 30
```

`ANTHROPIC_AUTH_TOKEN` env var can be referenced as `${ANTHROPIC_AUTH_TOKEN}` in config.

## Anti-Patterns

- Do not set `upstream.base_url` to a remote URL without auth — it proxies your API key
- Do not disable `pre_estimate_tokens` — without it, requests can overshoot the 5h window before being blocked
- Do not delete `data/usage.db` while the service is running — causes job loss
- Do not set `worker_interval_seconds` below 10 — creates thundering herd on budget reset
- Do not use `X-Queue-Mode: queueable` for interactive user sessions — they will get 202 instead of a response
