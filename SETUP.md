# Claude Usage Guard - Setup for Your System

## Quick Setup

### 1. Test Run

```bash
cd /Users/001/CODE_PROJECTS/claude-usage-guard
./start.sh
```

Visit http://localhost:8318/status to verify it's running.

### 2. Install as Launch Agent (Auto-start on boot)

```bash
# Create logs directory
mkdir -p /Users/001/CODE_PROJECTS/claude-usage-guard/logs

# Copy launch agent
cp com.claude-usage-guard.plist ~/Library/LaunchAgents/

# Load it
launchctl load ~/Library/LaunchAgents/com.claude-usage-guard.plist

# Check status
launchctl list | grep claude-usage-guard
```

### 3. Configure Droid/Claude to Use It

Update `~/.claude/settings.json`:

```json
{
  "env": {
    "ANTHROPIC_BASE_URL": "http://127.0.0.1:8318",
    "ANTHROPIC_AUTH_TOKEN": "quotio-local-6734FDEC-7F8F-419D-9D1B-BF17BC68E1A5"
  }
}
```

The chain becomes:

```
Droid → Usage Guard (8318) → Quotio (8317) → Anthropic
```

## Adjusting Limits

Edit `config.yaml`:

```yaml
plan:
  limits:
    tokens_per_5h: 220000 # Adjust to your actual limit
    tokens_per_day: 500000 # Daily soft cap
    cost_per_day_usd: 200.00 # Max daily spend
```

## Monitoring

### Check Status

```bash
curl http://localhost:8318/status | jq
```

### View Usage

```bash
curl "http://localhost:8318/usage?hours=24" | jq
```

### Prometheus Metrics

```bash
curl http://localhost:8318/metrics
```

## Multi-Device Sync

To track usage across all your devices:

### Option A: Deploy on a VPS

1. Push to your VPS:

```bash
scp -r /Users/001/CODE_PROJECTS/claude-usage-guard user@your-vps:~/
```

2. Run with Docker:

```bash
ssh user@your-vps
cd claude-usage-guard
docker-compose up -d
```

3. Expose via Tailscale:

```bash
tailscale serve 8318
```

4. Point all devices to the Tailscale URL

### Option B: Use Cloudflare Tunnel

```bash
# On your Mac (or VPS)
cloudflared tunnel --url http://localhost:8318
```

## Troubleshooting

### Service not starting?

```bash
# Check logs
cat /Users/001/CODE_PROJECTS/claude-usage-guard/logs/stderr.log

# Try manual start
cd /Users/001/CODE_PROJECTS/claude-usage-guard
python3 -m src.main
```

### Quotio not connecting?

Make sure Quotio is running on port 8317:

```bash
curl http://127.0.0.1:8317/health
```

### Reset usage data

```bash
rm /Users/001/CODE_PROJECTS/claude-usage-guard/data/usage.db
# Restart the service
```
