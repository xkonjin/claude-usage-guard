"""Usage tracking service with rolling windows."""

from datetime import datetime, timedelta
from typing import Optional

from ..config import get_config
from ..database import get_database
from ..models import UsageRecord, UsageSummary


# Model pricing per 1M tokens (as of 2026)
MODEL_PRICING = {
    "claude-opus-4-5": {
        "input": 15.0,
        "output": 75.0,
        "cache_write": 18.75,
        "cache_read": 1.875,
    },
    "claude-sonnet-4-5": {
        "input": 3.0,
        "output": 15.0,
        "cache_write": 3.75,
        "cache_read": 0.375,
    },
    "claude-haiku-3-5": {
        "input": 0.25,
        "output": 1.25,
        "cache_write": 0.3,
        "cache_read": 0.03,
    },
    # Aliases
    "claude-3-5-sonnet": {
        "input": 3.0,
        "output": 15.0,
        "cache_write": 3.75,
        "cache_read": 0.375,
    },
    "claude-3-opus": {
        "input": 15.0,
        "output": 75.0,
        "cache_write": 18.75,
        "cache_read": 1.875,
    },
}

DEFAULT_PRICING = {
    "input": 3.0,
    "output": 15.0,
    "cache_write": 3.75,
    "cache_read": 0.375,
}


def calculate_cost(
    model: str,
    input_tokens: int,
    output_tokens: int,
    cache_creation_tokens: int = 0,
    cache_read_tokens: int = 0,
) -> float:
    """Calculate cost in USD for a request."""
    pricing = MODEL_PRICING.get(model, DEFAULT_PRICING)

    cost = (
        (input_tokens / 1_000_000) * pricing["input"]
        + (output_tokens / 1_000_000) * pricing["output"]
        + (cache_creation_tokens / 1_000_000) * pricing["cache_write"]
        + (cache_read_tokens / 1_000_000) * pricing["cache_read"]
    )
    return round(cost, 6)


def get_window_start(window: str, now: Optional[datetime] = None) -> datetime:
    """Get the start of a time window."""
    now = now or datetime.utcnow()

    if window == "5h":
        # 5-hour rolling window
        return now - timedelta(hours=5)
    elif window == "day":
        # Start of current day (UTC)
        return now.replace(hour=0, minute=0, second=0, microsecond=0)
    elif window == "week":
        # Start of current week (Monday)
        days_since_monday = now.weekday()
        start = now - timedelta(days=days_since_monday)
        return start.replace(hour=0, minute=0, second=0, microsecond=0)
    else:
        raise ValueError(f"Unknown window: {window}")


def get_window_end(window: str, now: Optional[datetime] = None) -> datetime:
    """Get when a window resets."""
    now = now or datetime.utcnow()

    if window == "5h":
        # Next 5-hour mark from first request
        return now + timedelta(hours=5)
    elif window == "day":
        # Start of next day
        tomorrow = now + timedelta(days=1)
        return tomorrow.replace(hour=0, minute=0, second=0, microsecond=0)
    elif window == "week":
        # Start of next week
        days_until_monday = 7 - now.weekday()
        next_monday = now + timedelta(days=days_until_monday)
        return next_monday.replace(hour=0, minute=0, second=0, microsecond=0)
    else:
        raise ValueError(f"Unknown window: {window}")


class UsageTracker:
    """Tracks token usage across rolling windows."""

    async def record_usage(
        self,
        model: str,
        input_tokens: int,
        output_tokens: int,
        cache_creation_tokens: int = 0,
        cache_read_tokens: int = 0,
        source: str = "unknown",
        device_id: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> UsageRecord:
        """Record a completed request's usage."""
        cost = calculate_cost(
            model, input_tokens, output_tokens, cache_creation_tokens, cache_read_tokens
        )

        record = UsageRecord(
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_creation_tokens=cache_creation_tokens,
            cache_read_tokens=cache_read_tokens,
            cost_usd=cost,
            source=source,
            device_id=device_id,
        )
        if request_id:
            record.request_id = request_id

        db = await get_database()
        await db.insert_usage(record)
        return record

    async def get_usage_summary(self) -> UsageSummary:
        """Get current usage across all windows."""
        config = get_config()
        db = await get_database()
        now = datetime.utcnow()

        # Get usage for each window
        since_5h = get_window_start("5h", now)
        since_day = get_window_start("day", now)
        since_week = get_window_start("week", now)

        tokens_5h = await db.get_token_sum_since(since_5h)
        tokens_day = await db.get_token_sum_since(since_day)
        tokens_week = await db.get_token_sum_since(since_week)
        cost_day = await db.get_cost_sum_since(since_day)

        # Get limits from config
        limits = config.plan.limits

        # Calculate percentages
        pct_5h = (tokens_5h / limits.tokens_per_5h) if limits.tokens_per_5h > 0 else 0
        pct_day = (
            (tokens_day / limits.tokens_per_day) if limits.tokens_per_day > 0 else 0
        )
        pct_week = (
            (tokens_week / limits.tokens_per_week) if limits.tokens_per_week > 0 else 0
        )
        pct_cost = (
            (cost_day / limits.cost_per_day_usd) if limits.cost_per_day_usd > 0 else 0
        )

        # Calculate burn rate (tokens per minute over last hour)
        since_1h = now - timedelta(hours=1)
        tokens_1h = await db.get_token_sum_since(since_1h)
        burn_rate = tokens_1h / 60  # per minute

        # Estimate when limit will be hit
        estimated_limit_hit = None
        if burn_rate > 0:
            remaining_5h = limits.tokens_per_5h - tokens_5h
            if remaining_5h > 0:
                minutes_to_limit = remaining_5h / burn_rate
                estimated_limit_hit = now + timedelta(minutes=minutes_to_limit)

        # Get queue depth
        queue_depth = await db.get_pending_job_count()

        return UsageSummary(
            tokens_5h=tokens_5h,
            tokens_day=tokens_day,
            tokens_week=tokens_week,
            cost_day=cost_day,
            limit_tokens_5h=limits.tokens_per_5h,
            limit_tokens_day=limits.tokens_per_day,
            limit_tokens_week=limits.tokens_per_week,
            limit_cost_day=limits.cost_per_day_usd,
            pct_5h=round(pct_5h, 4),
            pct_day=round(pct_day, 4),
            pct_week=round(pct_week, 4),
            pct_cost=round(pct_cost, 4),
            resets_5h_at=get_window_end("5h", now),
            resets_day_at=get_window_end("day", now),
            resets_week_at=get_window_end("week", now),
            burn_rate_tokens_per_min=round(burn_rate, 2),
            estimated_limit_hit_at=estimated_limit_hit,
            queue_depth=queue_depth,
        )


# Global tracker instance
_tracker: Optional[UsageTracker] = None


def get_usage_tracker() -> UsageTracker:
    global _tracker
    if _tracker is None:
        _tracker = UsageTracker()
    return _tracker
