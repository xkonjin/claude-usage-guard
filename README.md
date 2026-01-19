# Claude Usage Guard

A usage-aware queueing proxy for Claude API that prevents overages on Enterprise plans.

## Features

- **Real-time Usage Tracking**: Monitors tokens across 5-hour, daily, and weekly windows
- **Budget Enforcement**: Automatically rejects or queues requests when limits are approached
- **Job Queue**: Queue non-urgent requests to run when capacity returns
- **Multi-device Support**: Deploy centrally for usage tracking across all devices
- **Prometheus Metrics**: Export metrics for monitoring dashboards
- **Quotio Integration**: Works seamlessly with existing Quotio/CLIProxy setups

## Quick Start

### 1. Install Dependencies

```bash
cd claude-usage-guard
pip install -r requirements.txt
```

### 2. Configure

```bash
cp config/config.example.yaml config.yaml
# Edit config.yaml with your settings
```

### 3. Run

```bash
python -m src.main
```

The service will start on `http://localhost:8318`

## Integration with Droid/Quotio

### Chain with Existing Quotio

```
Droid → Usage Guard (8318) → Quotio (8317) → Anthropic
```

Update `~/.claude/settings.json`:

```json
{
  "env": {
    "ANTHROPIC_BASE_URL": "http://127.0.0.1:8318"
  }
}
```

Your existing Quotio auth setup continues to work - Usage Guard just adds usage tracking and budget enforcement in front.

## API Endpoints

### Proxy (mirrors Anthropic API)

- `POST /v1/messages` - Main chat endpoint

**Headers:**

- `X-Queue-Mode`: `interactive` (default) or `queueable`
- `X-Priority`: 1-10 for queue ordering
- `X-Source`: identifier (e.g., "droid", "cli")

### Status & Monitoring

- `GET /health` - Health check
- `GET /status` - Current usage vs limits
- `GET /usage` - Detailed usage breakdown
- `GET /metrics` - Prometheus format metrics

### Job Queue

- `GET /jobs` - List queued jobs
- `GET /jobs/{job_id}` - Get job status/result
- `DELETE /jobs/{job_id}` - Cancel pending job

### Admin

- `GET /admin/config` - Current config (redacted)
- `GET /admin/stats` - Database statistics

## Usage Examples

### Interactive Request (Default)

```bash
curl -X POST http://localhost:8318/v1/messages \
  -H "Content-Type: application/json" \
  -H "X-Source: cli" \
  -d '{
    "model": "claude-sonnet-4-5",
    "max_tokens": 1024,
    "messages": [{"role": "user", "content": "Hello!"}]
  }'
```

If over budget, returns 429 with clear error:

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
    },
    "suggestion": "Add header 'X-Queue-Mode: queueable' to queue this request"
  }
}
```

### Queueable Request

```bash
curl -X POST http://localhost:8318/v1/messages \
  -H "Content-Type: application/json" \
  -H "X-Queue-Mode: queueable" \
  -H "X-Priority: 3" \
  -d '{...}'
```

If over budget, returns 202 with job info:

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
curl http://localhost:8318/status
```

```json
{
  "status": "healthy",
  "usage": {
    "tokens_5h": 45000,
    "tokens_day": 120000,
    "limit_tokens_5h": 220000,
    "pct_5h": 0.2045,
    "burn_rate_tokens_per_min": 150.5,
    "queue_depth": 2
  },
  "warnings": []
}
```

## Docker Deployment

```bash
# Build and run
docker-compose up -d

# View logs
docker-compose logs -f

# Stop
docker-compose down
```

## Multi-Device Sync

Deploy on a small VPS and point all devices to it:

```bash
# On VPS
docker-compose up -d

# Expose via Tailscale
tailscale serve 8318

# Or via Cloudflare Tunnel
cloudflared tunnel --url http://localhost:8318
```

Then configure all devices to use the tunnel URL as `ANTHROPIC_BASE_URL`.

## Configuration Reference

See `config/config.example.yaml` for all options.

Key settings:

| Setting                        | Description                | Default |
| ------------------------------ | -------------------------- | ------- |
| `plan.limits.tokens_per_5h`    | 5-hour token limit         | 220000  |
| `plan.limits.tokens_per_day`   | Daily token limit          | 500000  |
| `plan.limits.cost_per_day_usd` | Daily cost cap             | 200.00  |
| `plan.warnings.critical`       | Critical warning threshold | 0.95    |
| `policy.pre_estimate_tokens`   | Estimate before request    | true    |
| `queue.max_pending_jobs`       | Max queue size             | 100     |

## License

MIT
