"""Status and metrics endpoints."""

from datetime import datetime, timedelta
from typing import List, Optional

from fastapi import APIRouter, Query
from fastapi.responses import PlainTextResponse

from ..config import get_config
from ..database import get_database
from ..models import StatusResponse, UsageSummary
from ..services.budget_policy import get_budget_policy
from ..services.usage_tracker import get_usage_tracker

router = APIRouter()


@router.get("/health")
async def health_check():
    """Simple health check endpoint."""
    return {"status": "healthy", "timestamp": datetime.utcnow().isoformat()}


@router.get("/status", response_model=StatusResponse)
async def get_status():
    """
    Get current usage status and warnings.

    Returns:
    - Current token/cost usage vs limits
    - Time until budgets reset
    - Burn rate (tokens/minute)
    - Queue depth
    - Active warnings
    """
    tracker = get_usage_tracker()
    policy = get_budget_policy()

    summary = await tracker.get_usage_summary()
    warnings = policy.get_warnings(summary)

    return StatusResponse(
        status="healthy",
        usage=summary,
        warnings=warnings,
    )


@router.get("/usage")
async def get_usage_details(
    hours: int = Query(24, description="Hours of history to return"),
    group_by: Optional[str] = Query(
        None, description="Group by: model, source, device"
    ),
):
    """
    Get detailed usage breakdown.

    Query params:
    - hours: Number of hours of history (default: 24)
    - group_by: Optional grouping (model, source, device)
    """
    db = await get_database()
    since = datetime.utcnow() - timedelta(hours=hours)

    records = await db.get_usage_since(since)

    if not group_by:
        return {
            "period_hours": hours,
            "total_records": len(records),
            "records": [
                {
                    "timestamp": r.timestamp.isoformat(),
                    "model": r.model,
                    "input_tokens": r.input_tokens,
                    "output_tokens": r.output_tokens,
                    "total_tokens": r.input_tokens
                    + r.output_tokens
                    + r.cache_creation_tokens,
                    "cost_usd": r.cost_usd,
                    "source": r.source,
                }
                for r in records[:100]  # Limit to last 100
            ],
        }

    # Group by requested field
    groups = {}
    for r in records:
        key = getattr(r, group_by, "unknown")
        if key not in groups:
            groups[key] = {
                "count": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "cost_usd": 0,
            }
        groups[key]["count"] += 1
        groups[key]["input_tokens"] += r.input_tokens
        groups[key]["output_tokens"] += r.output_tokens
        groups[key]["total_tokens"] += (
            r.input_tokens + r.output_tokens + r.cache_creation_tokens
        )
        groups[key]["cost_usd"] += r.cost_usd

    return {
        "period_hours": hours,
        "group_by": group_by,
        "groups": groups,
    }


@router.get("/metrics", response_class=PlainTextResponse)
async def get_prometheus_metrics():
    """
    Prometheus-format metrics endpoint.

    Metrics:
    - claude_usage_guard_tokens_total{window}
    - claude_usage_guard_cost_usd_total{window}
    - claude_usage_guard_budget_pct{window}
    - claude_usage_guard_queue_depth
    - claude_usage_guard_burn_rate
    """
    tracker = get_usage_tracker()
    summary = await tracker.get_usage_summary()

    lines = [
        "# HELP claude_usage_guard_tokens_total Total tokens used in window",
        "# TYPE claude_usage_guard_tokens_total gauge",
        f'claude_usage_guard_tokens_total{{window="5h"}} {summary.tokens_5h}',
        f'claude_usage_guard_tokens_total{{window="day"}} {summary.tokens_day}',
        f'claude_usage_guard_tokens_total{{window="week"}} {summary.tokens_week}',
        "",
        "# HELP claude_usage_guard_tokens_limit Token limit for window",
        "# TYPE claude_usage_guard_tokens_limit gauge",
        f'claude_usage_guard_tokens_limit{{window="5h"}} {summary.limit_tokens_5h}',
        f'claude_usage_guard_tokens_limit{{window="day"}} {summary.limit_tokens_day}',
        f'claude_usage_guard_tokens_limit{{window="week"}} {summary.limit_tokens_week}',
        "",
        "# HELP claude_usage_guard_budget_pct Budget usage percentage",
        "# TYPE claude_usage_guard_budget_pct gauge",
        f'claude_usage_guard_budget_pct{{window="5h"}} {summary.pct_5h}',
        f'claude_usage_guard_budget_pct{{window="day"}} {summary.pct_day}',
        f'claude_usage_guard_budget_pct{{window="week"}} {summary.pct_week}',
        f'claude_usage_guard_budget_pct{{window="cost"}} {summary.pct_cost}',
        "",
        "# HELP claude_usage_guard_cost_usd_total Cost in USD",
        "# TYPE claude_usage_guard_cost_usd_total gauge",
        f"claude_usage_guard_cost_usd_total {summary.cost_day}",
        "",
        "# HELP claude_usage_guard_queue_depth Number of pending jobs",
        "# TYPE claude_usage_guard_queue_depth gauge",
        f"claude_usage_guard_queue_depth {summary.queue_depth}",
        "",
        "# HELP claude_usage_guard_burn_rate_tokens_per_min Current burn rate",
        "# TYPE claude_usage_guard_burn_rate_tokens_per_min gauge",
        f"claude_usage_guard_burn_rate_tokens_per_min {summary.burn_rate_tokens_per_min}",
    ]

    return "\n".join(lines)
