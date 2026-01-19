"""Admin endpoints for Claude Usage Guard."""

from datetime import datetime

from fastapi import APIRouter, HTTPException

from ..config import get_config
from ..database import get_database

router = APIRouter(prefix="/admin")


@router.post("/reset-window")
async def reset_budget_window(window: str):
    """
    Manually reset a budget window (emergency use).

    Args:
        window: "5h", "day", or "week"

    WARNING: This deletes usage records for the window.
    """
    if window not in ("5h", "day", "week"):
        raise HTTPException(
            status_code=400, detail="Invalid window. Use: 5h, day, week"
        )

    # This would delete records - implementing as a no-op for safety
    # In production, you'd want proper authentication here

    return {
        "warning": "Budget reset is disabled for safety",
        "window": window,
        "timestamp": datetime.utcnow().isoformat(),
    }


@router.get("/config")
async def get_current_config():
    """Get the current configuration (sensitive values redacted)."""
    config = get_config()

    return {
        "server": {
            "host": config.server.host,
            "port": config.server.port,
        },
        "upstream": {
            "base_url": config.upstream.base_url,
            "auth_token": "***" if config.upstream.auth_token else None,
        },
        "plan": {
            "name": config.plan.name,
            "limits": config.plan.limits.model_dump(),
            "warnings": config.plan.warnings.model_dump(),
        },
        "policy": {
            "on_limit_exceeded_interactive": config.policy.on_limit_exceeded_interactive,
            "on_limit_exceeded_queueable": config.policy.on_limit_exceeded_queueable,
            "pre_estimate_tokens": config.policy.pre_estimate_tokens,
        },
        "queue": config.queue.model_dump(),
    }


@router.get("/stats")
async def get_stats():
    """Get database statistics."""
    db = await get_database()

    # Usage record count
    cursor = await db.conn.execute("SELECT COUNT(*) as count FROM usage_records")
    usage_count = (await cursor.fetchone())["count"]

    # Job counts by status
    cursor = await db.conn.execute(
        "SELECT status, COUNT(*) as count FROM job_queue GROUP BY status"
    )
    job_counts = {row["status"]: row["count"] for row in await cursor.fetchall()}

    # Database size
    cursor = await db.conn.execute(
        "SELECT page_count * page_size as size FROM pragma_page_count(), pragma_page_size()"
    )
    row = await cursor.fetchone()
    db_size = row["size"] if row else 0

    return {
        "usage_records": usage_count,
        "jobs": job_counts,
        "database_size_bytes": db_size,
    }
