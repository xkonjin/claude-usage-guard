"""Budget policy enforcement."""

from datetime import datetime, timedelta
from typing import Optional

from ..config import get_config
from ..models import BudgetDecision, UsageSummary
from .usage_tracker import get_usage_tracker, get_window_end


class BudgetPolicy:
    """Enforces budget limits and decides whether requests can proceed."""

    async def check_budget(self, estimated_tokens: int = 0) -> BudgetDecision:
        """Check if a request is allowed given current budget."""
        config = get_config()
        tracker = get_usage_tracker()
        summary = await tracker.get_usage_summary()
        now = datetime.utcnow()

        limits = config.plan.limits

        # Check 5-hour window first (most restrictive for Claude)
        projected_5h = summary.tokens_5h + estimated_tokens
        if projected_5h > limits.tokens_per_5h:
            resets_at = get_window_end("5h", now)
            return BudgetDecision(
                allowed=False,
                reason="5-hour token budget would be exceeded",
                exceeded_budget="tokens_per_5h",
                limit=limits.tokens_per_5h,
                used=summary.tokens_5h,
                remaining=max(0, limits.tokens_per_5h - summary.tokens_5h),
                resets_at=resets_at,
                resets_in_seconds=int((resets_at - now).total_seconds()),
            )

        # Check daily token limit
        projected_day = summary.tokens_day + estimated_tokens
        if projected_day > limits.tokens_per_day:
            resets_at = get_window_end("day", now)
            return BudgetDecision(
                allowed=False,
                reason="Daily token budget would be exceeded",
                exceeded_budget="tokens_per_day",
                limit=limits.tokens_per_day,
                used=summary.tokens_day,
                remaining=max(0, limits.tokens_per_day - summary.tokens_day),
                resets_at=resets_at,
                resets_in_seconds=int((resets_at - now).total_seconds()),
            )

        # Check weekly token limit
        projected_week = summary.tokens_week + estimated_tokens
        if projected_week > limits.tokens_per_week:
            resets_at = get_window_end("week", now)
            return BudgetDecision(
                allowed=False,
                reason="Weekly token budget would be exceeded",
                exceeded_budget="tokens_per_week",
                limit=limits.tokens_per_week,
                used=summary.tokens_week,
                remaining=max(0, limits.tokens_per_week - summary.tokens_week),
                resets_at=resets_at,
                resets_in_seconds=int((resets_at - now).total_seconds()),
            )

        # Check daily cost limit
        if summary.cost_day >= limits.cost_per_day_usd:
            resets_at = get_window_end("day", now)
            return BudgetDecision(
                allowed=False,
                reason="Daily cost budget exceeded",
                exceeded_budget="cost_per_day_usd",
                limit=int(limits.cost_per_day_usd * 100),  # Convert to cents for int
                used=int(summary.cost_day * 100),
                remaining=max(
                    0, int((limits.cost_per_day_usd - summary.cost_day) * 100)
                ),
                resets_at=resets_at,
                resets_in_seconds=int((resets_at - now).total_seconds()),
            )

        # All checks passed
        return BudgetDecision(
            allowed=True,
            remaining=limits.tokens_per_5h - summary.tokens_5h,
        )

    def get_warning_level(self, summary: UsageSummary) -> Optional[str]:
        """Get the current warning level based on usage."""
        config = get_config()
        thresholds = config.plan.warnings

        # Check each percentage against thresholds
        max_pct = max(summary.pct_5h, summary.pct_day, summary.pct_cost)

        if max_pct >= thresholds.critical:
            return "critical"
        elif max_pct >= thresholds.hard:
            return "hard"
        elif max_pct >= thresholds.soft:
            return "soft"
        return None

    def get_warnings(self, summary: UsageSummary) -> list[str]:
        """Get list of warning messages for current usage."""
        config = get_config()
        thresholds = config.plan.warnings
        warnings = []

        if summary.pct_5h >= thresholds.critical:
            warnings.append(f"CRITICAL: 5-hour usage at {summary.pct_5h*100:.1f}%")
        elif summary.pct_5h >= thresholds.hard:
            warnings.append(f"WARNING: 5-hour usage at {summary.pct_5h*100:.1f}%")
        elif summary.pct_5h >= thresholds.soft:
            warnings.append(f"Notice: 5-hour usage at {summary.pct_5h*100:.1f}%")

        if summary.pct_day >= thresholds.hard:
            warnings.append(f"WARNING: Daily usage at {summary.pct_day*100:.1f}%")

        if summary.pct_cost >= thresholds.hard:
            warnings.append(f"WARNING: Daily cost at {summary.pct_cost*100:.1f}%")

        if summary.estimated_limit_hit_at:
            minutes_until = (
                summary.estimated_limit_hit_at - datetime.utcnow()
            ).total_seconds() / 60
            if minutes_until < 30:
                warnings.append(
                    f"At current rate, limit hit in {minutes_until:.0f} minutes"
                )

        return warnings


# Global policy instance
_policy: Optional[BudgetPolicy] = None


def get_budget_policy() -> BudgetPolicy:
    global _policy
    if _policy is None:
        _policy = BudgetPolicy()
    return _policy
