# Claude Usage Guard

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.109+-00a393.svg)](https://fastapi.tiangolo.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

A usage-aware queueing proxy for the Anthropic Claude API that prevents overages on Enterprise plans. It sits between your applications and the Claude API, enforcing budget limits, tracking token usage across multiple time windows, and queueing non-urgent requests when limits are approached.

## 🎯 Key Features

- **Real-time Usage Tracking**: Monitors token consumption across 5-hour, daily, and weekly rolling windows
- **Budget Enforcement**: Automatically rejects or queues requests when approaching configured limits
- **Smart Token Estimation**: Pre-validates requests using tiktoken to prevent overshooting budgets
- **Job Queue System**: Queue non-urgent requests to run automatically when capacity returns
- **Multi-device Support**: Deploy centrally to track usage across all your devices and applications
- **Prometheus Metrics**: Built-in `/metrics` endpoint for monitoring dashboards
- **Flexible Upstream**: Works with direct Anthropic API or existing proxies like Quotio/CLIProxy
- **Streaming Support**: Full support for streaming responses from Claude API
- **Cost Tracking**: Real-time cost calculation based on current Anthropic pricing

## 🏗️ Architecture

### System Overview

```mermaid
flowchart TB
    subgraph Clients["Client Applications"]
        Droid["Droid / Claude CLI"]
        Custom["Custom Apps"]
        Curl["curl / API Clients"]
    end

    subgraph UsageGuard["Claude Usage Guard"]
        API["FastAPI Server<br/>(Port 8318)"]
        
        subgraph Services["Core Services"]
            Budget["Budget Policy<br/>Enforcement"]
            Tracker["Usage Tracker<br/>Rolling Windows"]
            Estimator["Token Estimator<br/>tiktoken"]
            QueueWorker["Queue Worker<br/>Background Jobs"]
        end
        
        subgraph Storage["Storage"]
            SQLite[("SQLite<br/>usage.db")]
        end
        
        subgraph Routers["API Routers"]
            Proxy["/v1/messages<br/>Proxy Endpoint"]
            Status["/status<br/>Monitoring"]
            Jobs["/jobs<br/>Queue Management"]
            Admin["/admin<br/>Configuration"]
        end
    end
    
    subgraph Upstream["Upstream"]
        Quotio["Quotio Proxy<br/>(Optional)"]
        Anthropic["Anthropic API"]
    end

    Droid -->|"ANTHROPIC_BASE_URL"| API
    Custom -->|"ANTHROPIC_BASE_URL"| API
    Curl -->|"HTTP Requests"| API
    
    API --> Proxy
    Proxy --> Budget
    Budget --> Tracker
    Tracker --> SQLite
    Budget --> Estimator
    
    Proxy -->|"Budget OK"| Client["Anthropic Client"]
    Proxy -->|"Over Budget + Queueable"| Queue["Job Queue"]
    Queue --> SQLite
    QueueWorker --> Queue
    QueueWorker --> Client
    
    Client -->|"Forward Request"| UpstreamConn
    
    UpstreamConn -->|"If Configured"| Quotio
    UpstreamConn -->|"Direct"| Anthropic
    
    Status --> Tracker
    Jobs --> Queue
    Admin --> Config[("Config YAML")]
```

### Request Flow

```mermaid
sequenceDiagram
    participant Client as Client App
    participant API as Usage Guard API
    participant Estimator as Token Estimator
    participant Budget as Budget Policy
    participant Tracker as Usage Tracker
    participant Queue as Job Queue
    participant Upstream as Anthropic API

    Client->>API: POST /v1/messages
    Note over Client,API: Headers:<br/>X-Queue-Mode: interactive/queueable<br/>X-Priority: 1-10<br/>X-Source: app identifier

    API->>Estimator: Estimate tokens
    Estimator-->>API: Estimated token count

    API->>Budget: Check budget(estimated_tokens)
    Budget->>Tracker: Get usage summary
    Tracker-->>Budget: Current usage (5h/day/week)

    alt Budget OK
        Budget-->>API: Allowed: true
        API->>Upstream: Forward request
        Upstream-->>API: Response + usage
        API->>Tracker: Record actual usage
        API-->>Client: Return response
    else Budget Exceeded + Interactive
        Budget-->>API: Allowed: false<br/>Reason + Reset ETA
        API-->>Client: 429 + Budget Error
    else Budget Exceeded + Queueable
        Budget-->>API: Allowed: false
        API->>Queue: Create job
        Queue-->>API: Job ID + Position
        API-->>Client: 202 Accepted<br/>Queue status
    end

    Note over Queue: Background Worker
    Queue->>Budget: Check budget periodically
    alt Budget Available
        Budget-->>Queue: Allowed: true
        Queue->>Upstream: Process job
        Upstream-->>Queue: Response
        Queue->>Tracker: Record usage
    end
```

### Budget Window Management

```mermaid
flowchart LR
    subgraph Windows["Time Windows"]
        W5h["5-Hour Window<br/>Rolling<br/>Most Restrictive"]
        Day["Daily Window<br/>UTC Midnight"]
        Week["Weekly Window<br/>Monday Reset"]
    end

    subgraph Checks["Budget Checks"]
        C1["tokens_per_5h<br/>220K default"]
        C2["tokens_per_day<br/>500K default"]
        C3["tokens_per_week<br/>2M default"]
        C4["cost_per_day_usd<br/>$200 default"]
    end

    subgraph Thresholds["Warning Thresholds"]
        Soft["Soft: 70%<br/>Notice"]
        Hard["Hard: 90%<br/>Warning"]
        Critical["Critical: 95%<br/>Alert"]
    end

    W5h --> C1
    Day --> C2
    Day --> C4
    Week --> C3

    C1 --> Thresholds
    C2 --> Thresholds
    C3 --> Thresholds
    C4 --> Thresholds
```

## 🚀 Quick Start

### Prerequisites

- Python 3.11 or higher
- pip or uv for dependency management
- Anthropic API key (or existing Quotio/CLIProxy setup)

### Installation

```bash
# Clone the repository
git clone https://github.com/xkonjin/claude-usage-guard.git
cd claude-usage-guard

# Create virtual environment
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt
# Or with uv:
# uv pip install -r requirements.txt
```

### Configuration

1. Copy the example configuration:

```bash
cp config/config.example.yaml config.yaml
```

2. Edit `config.yaml` with your settings:

```yaml
server:
  host: "0.0.0.0"
  port: 8318

upstream:
  # Option A: Direct to Anthropic
  # base_url: "https://api.anthropic.com"
  
  # Option B: Chain with Quotio proxy
  base_url: "http://127.0.0.1:8317"
  
  # Auth token (optional - can use env var)
  # auth_token: "${ANTHROPIC_AUTH_TOKEN}"

plan:
  name: "enterprise_max"
  limits:
    tokens_per_5h: 220000    # Adjust to your plan
    tokens_per_day: 500000   # Daily soft cap
    tokens_per_week: 2000000 # Weekly budget
    cost_per_day_usd: 200.00 # Cost limit
```

### Running

```bash
# Quick start
./start.sh

# Or manually
python -m src.main

# With custom config
python -m src.main --config /path/to/config.yaml

# For development (with auto-reload)
python -m src.main --reload
```

The service will start on `http://localhost:8318`.

### Docker Deployment

```bash
# Build and run
docker-compose up -d

# View logs
docker-compose logs -f

# Stop
docker-compose down
```

## 🔌 Integration

### Claude CLI / Droid

Update `~/.claude/settings.json`:

```json
{
  "env": {
    "ANTHROPIC_BASE_URL": "http://127.0.0.1:8318",
    "ANTHROPIC_AUTH_TOKEN": "your-token-here"
  }
}
```

### Request Chain

```
┌─────────────┐     ┌─────────────────────┐     ┌──────────────┐     ┌────────────┐
│   Client    │────▶│  Claude Usage Guard │────▶│   Quotio     │────▶│ Anthropic  │
│  (Droid)    │     │   (Port 8318)       │     │  (Port 8317) │     │    API     │
└─────────────┘     └─────────────────────┘     └──────────────┘     └────────────┘
                            │
                            ▼
                    ┌─────────────────────┐
                    │   Budget Control    │
                    │   Usage Tracking    │
                    │   Job Queue         │
                    └─────────────────────┘
```

## 📡 API Reference

### Proxy Endpoints (Anthropic API Compatible)

#### `POST /v1/messages`

Main chat endpoint that proxies to Anthropic with budget enforcement.

**Headers:**

| Header | Description | Default |
|--------|-------------|---------|
| `X-Queue-Mode` | `interactive` (immediate) or `queueable` (defer if over budget) | `interactive` |
| `X-Priority` | Priority 1-10 for queue ordering | `5` |
| `X-Source` | Identifier for the calling tool (e.g., `droid`, `cli`) | `unknown` |
| `Authorization` | Bearer token for Anthropic API | - |

**Request Body:** Standard Anthropic Messages API format

**Responses:**

- `200 OK` - Request successful
- `202 Accepted` - Request queued (queueable mode when over budget)
- `429 Too Many Requests` - Budget exceeded (interactive mode)

### Status & Monitoring

#### `GET /health`
Simple health check.

#### `GET /status`
Current usage vs limits with warnings.

```json
{
  "status": "healthy",
  "usage": {
    "tokens_5h": 45000,
    "tokens_day": 120000,
    "limit_tokens_5h": 220000,
    "pct_5h": 0.2045,
    "burn_rate_tokens_per_min": 150.5,
    "queue_depth": 2,
    "resets_5h_at": "2026-01-19T17:30:00Z"
  },
  "warnings": []
}
```

#### `GET /usage?hours=24&group_by=model`
Detailed usage breakdown with optional grouping.

#### `GET /metrics`
Prometheus-compatible metrics endpoint.

### Job Queue Management

#### `GET /jobs`
List queued jobs with status filtering.

#### `GET /jobs/{job_id}`
Get job status and result.

#### `DELETE /jobs/{job_id}`
Cancel a pending job.

### Admin

#### `GET /admin/config`
Current configuration (sensitive values redacted).

#### `GET /admin/stats`
Database statistics.

## 💡 Usage Examples

### Interactive Request (Default)

```bash
curl -X POST http://localhost:8318/v1/messages \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $ANTHROPIC_AUTH_TOKEN" \
  -H "X-Source: cli" \
  -d '{
    "model": "claude-sonnet-4-5",
    "max_tokens": 1024,
    "messages": [{"role": "user", "content": "Hello!"}]
  }'
```

If over budget, returns clear error with reset time:

```json
{
  "error": {
    "type": "budget_exceeded",
    "message": "5-hour token budget would be exceeded",
    "details": {
      "budget": "tokens_per_5h",
      "limit": 220000,
      "used": 218500,
      "remaining": 1500,
      "resets_at": "2026-01-19T17:30:00Z",
      "resets_in_minutes": 47
    }
  }
}
```

### Queueable Request

```bash
curl -X POST http://localhost:8318/v1/messages \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $ANTHROPIC_AUTH_TOKEN" \
  -H "X-Queue-Mode: queueable" \
  -H "X-Priority: 3" \
  -H "X-Source: batch-processor" \
  -d '{
    "model": "claude-sonnet-4-5",
    "max_tokens": 4096,
    "messages": [{"role": "user", "content": "Analyze this large document..."}]
  }'
```

Returns job info when queued:

```json
{
  "queued": true,
  "job_id": "job_a1b2c3d4",
  "position": 3,
  "estimated_start": "2026-01-19T17:35:00Z",
  "status_url": "/jobs/job_a1b2c3d4"
}
```

### Check Status

```bash
curl http://localhost:8318/status | jq
```

## ⚙️ Configuration Reference

See `config/config.example.yaml` for all available options.

| Setting | Description | Default |
|---------|-------------|---------|
| `server.host` | Server bind address | `0.0.0.0` |
| `server.port` | Server port | `8318` |
| `upstream.base_url` | Upstream API URL | `http://127.0.0.1:8317` |
| `upstream.timeout_seconds` | Request timeout | `300` |
| `plan.limits.tokens_per_5h` | 5-hour token limit | `220000` |
| `plan.limits.tokens_per_day` | Daily token limit | `500000` |
| `plan.limits.tokens_per_week` | Weekly token limit | `2000000` |
| `plan.limits.cost_per_day_usd` | Daily cost cap | `200.00` |
| `plan.warnings.soft` | Soft warning threshold | `0.70` |
| `plan.warnings.hard` | Hard warning threshold | `0.90` |
| `plan.warnings.critical` | Critical warning threshold | `0.95` |
| `policy.pre_estimate_tokens` | Pre-validate token estimates | `true` |
| `queue.max_pending_jobs` | Maximum queue size | `100` |
| `queue.worker_interval_seconds` | Queue poll interval | `30` |

### Environment Variables

| Variable | Description |
|----------|-------------|
| `ANTHROPIC_AUTH_TOKEN` | API key for Anthropic (used in config with `${ANTHROPIC_AUTH_TOKEN}` syntax) |

## 🖥️ System Service (macOS)

Install as a LaunchAgent to run automatically:

```bash
# Copy launch agent plist
cp com.claude-usage-guard.plist ~/Library/LaunchAgents/

# Load it
launchctl load ~/Library/LaunchAgents/com.claude-usage-guard.plist

# Check status
launchctl list | grep claude-usage-guard
```

Edit the plist to match your installation path.

## 🌐 Multi-Device Deployment

Deploy on a VPS for usage tracking across all devices:

```bash
# On VPS
docker-compose up -d

# Expose via Tailscale
tailscale serve 8318

# Or via Cloudflare Tunnel
cloudflared tunnel --url http://localhost:8318
```

Then configure all devices to use the exposed URL as `ANTHROPIC_BASE_URL`.

## 🧪 Development

```bash
# Install dev dependencies
pip install -e ".[dev]"

# Run tests
pytest

# Run with coverage
pytest --cov=src

# Linting
ruff check src/
ruff format src/
```

## 🤝 Contributing

Contributions are welcome! Please feel free to submit a Pull Request.

1. Fork the repository
2. Create your feature branch (`git checkout -b feature/amazing-feature`)
3. Make your changes
4. Run tests and linting
5. Commit your changes (`git commit -m 'feat: add amazing feature'`)
6. Push to the branch (`git push origin feature/amazing-feature`)
7. Open a Pull Request

### Commit Message Convention

We follow conventional commits:
- `feat:` New feature
- `fix:` Bug fix
- `docs:` Documentation
- `refactor:` Code refactoring
- `test:` Tests
- `chore:` Maintenance

## 📄 License

This project is licensed under the MIT License - see below for details:

```
MIT License

Copyright (c) 2026

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## 🆘 Troubleshooting

### Service not starting?

```bash
# Check logs
cat logs/stderr.log

# Try manual start with verbose output
python -m src.main --config config.yaml

# Verify config syntax
python -c "import yaml; yaml.safe_load(open('config.yaml'))"
```

### Upstream not connecting?

```bash
# Test upstream health
curl http://127.0.0.1:8317/health  # If using Quotio
curl https://api.anthropic.com/v1/health  # Direct
```

### Reset usage data

```bash
# Stop service, then:
rm data/usage.db
# Restart service
```

## 📚 Tech Stack

- **[FastAPI](https://fastapi.tiangolo.com/)** - Modern, fast web framework
- **[Pydantic](https://docs.pydantic.dev/)** - Data validation using Python type hints
- **[aiosqlite](https://github.com/omnilib/aiosqlite)** - Async SQLite interface
- **[httpx](https://www.python-httpx.org/)** - Async HTTP client
- **[tiktoken](https://github.com/openai/tiktoken)** - Fast token counting
- **[APScheduler](https://apscheduler.readthedocs.io/)** - Task scheduling
- **[structlog](https://www.structlog.org/)** - Structured logging

---

Built with ❤️ to help manage Claude API usage responsibly.
