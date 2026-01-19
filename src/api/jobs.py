"""Job queue management endpoints."""

from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from ..database import get_database
from ..models import JobStatus

router = APIRouter()


@router.get("/jobs")
async def list_jobs(
    status: Optional[str] = Query(None, description="Filter by status"),
    limit: int = Query(50, description="Max jobs to return"),
):
    """
    List queued jobs.

    Query params:
    - status: Filter by status (pending, running, completed, failed)
    - limit: Max number of jobs to return
    """
    db = await get_database()

    # Get jobs from database
    if status:
        cursor = await db.conn.execute(
            "SELECT * FROM job_queue WHERE status = ? ORDER BY created_at DESC LIMIT ?",
            (status, limit),
        )
    else:
        cursor = await db.conn.execute(
            "SELECT * FROM job_queue ORDER BY created_at DESC LIMIT ?",
            (limit,),
        )

    rows = await cursor.fetchall()

    jobs = []
    for row in rows:
        jobs.append(
            {
                "job_id": row["job_id"],
                "status": row["status"],
                "priority": row["priority"],
                "created_at": row["created_at"],
                "started_at": row["started_at"],
                "completed_at": row["completed_at"],
                "estimated_tokens": row["estimated_tokens"],
                "source": row["source"],
                "error_message": row["error_message"],
            }
        )

    # Get counts by status
    cursor = await db.conn.execute(
        "SELECT status, COUNT(*) as count FROM job_queue GROUP BY status"
    )
    status_rows = await cursor.fetchall()
    counts = {row["status"]: row["count"] for row in status_rows}

    return {
        "jobs": jobs,
        "counts": counts,
        "total": len(jobs),
    }


@router.get("/jobs/{job_id}")
async def get_job(job_id: str):
    """
    Get status and result of a specific job.

    Returns:
    - Job metadata (status, times, etc.)
    - Response body if completed
    - Error message if failed
    """
    db = await get_database()
    job = await db.get_job(job_id)

    if not job:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")

    result = {
        "job_id": job.job_id,
        "status": job.status.value,
        "priority": job.priority,
        "created_at": job.created_at.isoformat(),
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "completed_at": job.completed_at.isoformat() if job.completed_at else None,
        "estimated_tokens": job.estimated_tokens,
        "source": job.source,
    }

    if job.status == JobStatus.PENDING:
        position = await db.get_job_position(job_id)
        result["position"] = position

    if job.status == JobStatus.COMPLETED:
        result["response"] = job.response_body
        result["response_status"] = job.response_status

    if job.status == JobStatus.FAILED:
        result["error"] = job.error_message
        result["response_status"] = job.response_status

    return result


@router.delete("/jobs/{job_id}")
async def cancel_job(job_id: str):
    """
    Cancel a pending job.

    Only pending jobs can be cancelled.
    """
    db = await get_database()
    job = await db.get_job(job_id)

    if not job:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")

    if job.status != JobStatus.PENDING:
        raise HTTPException(
            status_code=400, detail=f"Cannot cancel job with status {job.status.value}"
        )

    success = await db.delete_job(job_id)

    if success:
        return {"cancelled": True, "job_id": job_id}
    else:
        raise HTTPException(status_code=500, detail="Failed to cancel job")
