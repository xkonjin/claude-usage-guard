"""Proxy endpoint that mirrors Anthropic's messages API."""

import uuid
from datetime import datetime
from typing import Any, Dict, Optional

from fastapi import APIRouter, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse

from ..config import get_config
from ..database import get_database
from ..models import BudgetExceededError, JobRecord, JobResponse, JobStatus
from ..services.anthropic_client import get_anthropic_client
from ..services.budget_policy import get_budget_policy
from ..services.token_estimator import get_token_estimator
from ..services.usage_tracker import get_usage_tracker

router = APIRouter()


def format_budget_error(decision) -> Dict[str, Any]:
    """Format a budget exceeded error response."""
    return {
        "error": {
            "type": "budget_exceeded",
            "message": decision.reason,
            "details": {
                "budget": decision.exceeded_budget,
                "limit": decision.limit,
                "used": decision.used,
                "remaining": decision.remaining,
                "resets_at": (
                    decision.resets_at.isoformat() if decision.resets_at else None
                ),
                "resets_in_seconds": decision.resets_in_seconds,
                "resets_in_minutes": (
                    decision.resets_in_seconds // 60
                    if decision.resets_in_seconds
                    else None
                ),
            },
            "suggestion": "Add header 'X-Queue-Mode: queueable' to queue this request instead",
        }
    }


@router.post("/v1/messages")
async def proxy_messages(
    request: Request,
    x_queue_mode: Optional[str] = Header(None, alias="X-Queue-Mode"),
    x_priority: Optional[int] = Header(5, alias="X-Priority"),
    x_source: Optional[str] = Header("unknown", alias="X-Source"),
):
    """
    Proxy endpoint for Anthropic messages API.

    Headers:
    - X-Queue-Mode: "interactive" (default) or "queueable"
    - X-Priority: 1-10 for queue ordering (default: 5)
    - X-Source: identifier for the calling tool (e.g., "droid", "cli")
    """
    # Parse request body
    try:
        body = await request.json()
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid JSON: {e}")

    queue_mode = (x_queue_mode or "interactive").lower()
    is_queueable = queue_mode == "queueable"
    is_streaming = body.get("stream", False)

    config = get_config()
    policy = get_budget_policy()
    estimator = get_token_estimator()

    # Estimate tokens if enabled
    estimated_tokens = 0
    if config.policy.pre_estimate_tokens:
        estimated_tokens = estimator.estimate_from_request(body)

    # Check budget
    decision = await policy.check_budget(estimated_tokens)

    if not decision.allowed:
        if is_queueable:
            # Queue the request
            db = await get_database()

            # Check queue depth
            pending_count = await db.get_pending_job_count()
            if pending_count >= config.queue.max_pending_jobs:
                raise HTTPException(
                    status_code=503,
                    detail=f"Queue is full ({pending_count} pending jobs)",
                )

            # Create job
            job = JobRecord(
                request_body=body,
                request_headers=dict(request.headers),
                estimated_tokens=estimated_tokens,
                source=x_source,
                priority=min(10, max(1, x_priority or 5)),
            )
            await db.insert_job(job)
            position = await db.get_job_position(job.job_id)

            # Estimate when job will run
            estimated_start = None
            if decision.resets_at:
                estimated_start = decision.resets_at

            return JSONResponse(
                status_code=202,
                content={
                    "queued": True,
                    "job_id": job.job_id,
                    "position": position,
                    "estimated_start": (
                        estimated_start.isoformat() if estimated_start else None
                    ),
                    "status_url": f"/jobs/{job.job_id}",
                },
            )
        else:
            # Reject with clear error
            return JSONResponse(
                status_code=429,
                content=format_budget_error(decision),
            )

    # Budget OK - proxy the request
    client = get_anthropic_client()
    tracker = get_usage_tracker()

    # Get headers to forward
    forward_headers = {
        k: v
        for k, v in request.headers.items()
        if k.lower()
        not in ("host", "content-length", "x-queue-mode", "x-priority", "x-source")
    }

    if is_streaming:
        # Handle streaming response
        async def stream_response():
            total_input = 0
            total_output = 0
            model = body.get("model", "unknown")

            async for event_type, data in client.messages_stream(body, forward_headers):
                if event_type == "error":
                    yield f"event: error\ndata: {data}\n\n"
                    return

                # Track usage from stream events
                if event_type == "message_start":
                    usage = data.get("message", {}).get("usage", {})
                    total_input = usage.get("input_tokens", 0)
                elif event_type == "message_delta":
                    usage = data.get("usage", {})
                    total_output = usage.get("output_tokens", 0)
                elif event_type == "message_stop":
                    # Record final usage
                    await tracker.record_usage(
                        model=model,
                        input_tokens=total_input,
                        output_tokens=total_output,
                        source=x_source,
                    )

                # Forward the event
                import json

                yield f"event: {event_type}\ndata: {json.dumps(data)}\n\n"

        return StreamingResponse(
            stream_response(),
            media_type="text/event-stream",
        )

    else:
        # Non-streaming request
        status_code, response_body, response_headers = await client.messages(
            body, forward_headers
        )

        # Record usage if successful
        if status_code == 200:
            usage = response_body.get("usage", {})
            await tracker.record_usage(
                model=body.get("model", "unknown"),
                input_tokens=usage.get("input_tokens", 0),
                output_tokens=usage.get("output_tokens", 0),
                cache_creation_tokens=usage.get("cache_creation_input_tokens", 0),
                cache_read_tokens=usage.get("cache_read_input_tokens", 0),
                source=x_source,
            )

        # Handle rate limit from upstream
        if status_code == 429:
            # Upstream rate limited - could implement backoff logic here
            pass

        return JSONResponse(
            status_code=status_code,
            content=response_body,
        )


@router.post("/v1/complete")
async def proxy_complete(request: Request):
    """Legacy completions endpoint - redirects to messages."""
    raise HTTPException(
        status_code=400,
        detail="Legacy completions API not supported. Use /v1/messages instead.",
    )
