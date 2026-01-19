"""Database management for Claude Usage Guard."""

import json
import aiosqlite
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Optional

from .models import BudgetSnapshot, BudgetWindow, JobRecord, JobStatus, UsageRecord


SCHEMA = """
-- Usage tracking with rolling windows
CREATE TABLE IF NOT EXISTS usage_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    request_id TEXT UNIQUE,
    model TEXT NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    cache_creation_tokens INTEGER DEFAULT 0,
    cache_read_tokens INTEGER DEFAULT 0,
    cost_usd REAL DEFAULT 0,
    source TEXT,
    device_id TEXT
);

CREATE INDEX IF NOT EXISTS idx_usage_timestamp ON usage_records(timestamp);
CREATE INDEX IF NOT EXISTS idx_usage_request_id ON usage_records(request_id);

-- Job queue for deferred requests
CREATE TABLE IF NOT EXISTS job_queue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT UNIQUE NOT NULL,
    status TEXT DEFAULT 'pending',
    priority INTEGER DEFAULT 5,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    started_at TEXT,
    completed_at TEXT,
    request_body TEXT NOT NULL,
    request_headers TEXT,
    response_body TEXT,
    response_status INTEGER,
    error_message TEXT,
    estimated_tokens INTEGER DEFAULT 0,
    source TEXT,
    callback_url TEXT
);

CREATE INDEX IF NOT EXISTS idx_jobs_status ON job_queue(status);
CREATE INDEX IF NOT EXISTS idx_jobs_job_id ON job_queue(job_id);

-- Budget snapshots for fast queries
CREATE TABLE IF NOT EXISTS budget_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    window_type TEXT NOT NULL,
    window_start TEXT NOT NULL,
    tokens_used INTEGER DEFAULT 0,
    cost_usd REAL DEFAULT 0,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(window_type, window_start)
);
"""


class Database:
    def __init__(self, db_path: str):
        self.db_path = db_path
        self._connection: Optional[aiosqlite.Connection] = None

    async def connect(self):
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._connection = await aiosqlite.connect(self.db_path)
        self._connection.row_factory = aiosqlite.Row
        await self._connection.executescript(SCHEMA)
        await self._connection.commit()

    async def close(self):
        if self._connection:
            await self._connection.close()

    @property
    def conn(self) -> aiosqlite.Connection:
        if not self._connection:
            raise RuntimeError("Database not connected")
        return self._connection

    # Usage Records
    async def insert_usage(self, record: UsageRecord) -> int:
        cursor = await self.conn.execute(
            """
            INSERT INTO usage_records 
            (timestamp, request_id, model, input_tokens, output_tokens, 
             cache_creation_tokens, cache_read_tokens, cost_usd, source, device_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record.timestamp.isoformat(),
                record.request_id,
                record.model,
                record.input_tokens,
                record.output_tokens,
                record.cache_creation_tokens,
                record.cache_read_tokens,
                record.cost_usd,
                record.source,
                record.device_id,
            ),
        )
        await self.conn.commit()
        return cursor.lastrowid

    async def get_usage_since(self, since: datetime) -> List[UsageRecord]:
        cursor = await self.conn.execute(
            "SELECT * FROM usage_records WHERE timestamp >= ? ORDER BY timestamp DESC",
            (since.isoformat(),),
        )
        rows = await cursor.fetchall()
        return [
            UsageRecord(
                id=row["id"],
                timestamp=datetime.fromisoformat(row["timestamp"]),
                request_id=row["request_id"],
                model=row["model"],
                input_tokens=row["input_tokens"],
                output_tokens=row["output_tokens"],
                cache_creation_tokens=row["cache_creation_tokens"] or 0,
                cache_read_tokens=row["cache_read_tokens"] or 0,
                cost_usd=row["cost_usd"] or 0,
                source=row["source"],
                device_id=row["device_id"],
            )
            for row in rows
        ]

    async def get_token_sum_since(self, since: datetime) -> int:
        cursor = await self.conn.execute(
            """
            SELECT COALESCE(SUM(input_tokens + output_tokens + cache_creation_tokens), 0) as total
            FROM usage_records WHERE timestamp >= ?
            """,
            (since.isoformat(),),
        )
        row = await cursor.fetchone()
        return row["total"] if row else 0

    async def get_cost_sum_since(self, since: datetime) -> float:
        cursor = await self.conn.execute(
            "SELECT COALESCE(SUM(cost_usd), 0) as total FROM usage_records WHERE timestamp >= ?",
            (since.isoformat(),),
        )
        row = await cursor.fetchone()
        return row["total"] if row else 0.0

    # Job Queue
    async def insert_job(self, job: JobRecord) -> int:
        cursor = await self.conn.execute(
            """
            INSERT INTO job_queue 
            (job_id, status, priority, created_at, request_body, request_headers,
             estimated_tokens, source, callback_url)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                job.job_id,
                job.status.value,
                job.priority,
                job.created_at.isoformat(),
                json.dumps(job.request_body),
                json.dumps(job.request_headers),
                job.estimated_tokens,
                job.source,
                job.callback_url,
            ),
        )
        await self.conn.commit()
        return cursor.lastrowid

    async def get_job(self, job_id: str) -> Optional[JobRecord]:
        cursor = await self.conn.execute(
            "SELECT * FROM job_queue WHERE job_id = ?", (job_id,)
        )
        row = await cursor.fetchone()
        if not row:
            return None
        return self._row_to_job(row)

    async def get_pending_jobs(self, limit: int = 10) -> List[JobRecord]:
        cursor = await self.conn.execute(
            """
            SELECT * FROM job_queue 
            WHERE status = 'pending' 
            ORDER BY priority DESC, created_at ASC 
            LIMIT ?
            """,
            (limit,),
        )
        rows = await cursor.fetchall()
        return [self._row_to_job(row) for row in rows]

    async def get_job_position(self, job_id: str) -> int:
        cursor = await self.conn.execute(
            """
            SELECT COUNT(*) as position FROM job_queue 
            WHERE status = 'pending' 
            AND (priority > (SELECT priority FROM job_queue WHERE job_id = ?)
                 OR (priority = (SELECT priority FROM job_queue WHERE job_id = ?) 
                     AND created_at < (SELECT created_at FROM job_queue WHERE job_id = ?)))
            """,
            (job_id, job_id, job_id),
        )
        row = await cursor.fetchone()
        return (row["position"] + 1) if row else 1

    async def get_pending_job_count(self) -> int:
        cursor = await self.conn.execute(
            "SELECT COUNT(*) as count FROM job_queue WHERE status = 'pending'"
        )
        row = await cursor.fetchone()
        return row["count"] if row else 0

    async def update_job_status(
        self,
        job_id: str,
        status: JobStatus,
        response_body: Optional[dict] = None,
        response_status: Optional[int] = None,
        error_message: Optional[str] = None,
    ):
        now = datetime.utcnow().isoformat()
        if status == JobStatus.RUNNING:
            await self.conn.execute(
                "UPDATE job_queue SET status = ?, started_at = ? WHERE job_id = ?",
                (status.value, now, job_id),
            )
        elif status in (JobStatus.COMPLETED, JobStatus.FAILED):
            await self.conn.execute(
                """
                UPDATE job_queue 
                SET status = ?, completed_at = ?, response_body = ?, 
                    response_status = ?, error_message = ?
                WHERE job_id = ?
                """,
                (
                    status.value,
                    now,
                    json.dumps(response_body) if response_body else None,
                    response_status,
                    error_message,
                    job_id,
                ),
            )
        else:
            await self.conn.execute(
                "UPDATE job_queue SET status = ? WHERE job_id = ?",
                (status.value, job_id),
            )
        await self.conn.commit()

    async def delete_job(self, job_id: str) -> bool:
        cursor = await self.conn.execute(
            "DELETE FROM job_queue WHERE job_id = ? AND status = 'pending'",
            (job_id,),
        )
        await self.conn.commit()
        return cursor.rowcount > 0

    def _row_to_job(self, row) -> JobRecord:
        return JobRecord(
            id=row["id"],
            job_id=row["job_id"],
            status=JobStatus(row["status"]),
            priority=row["priority"],
            created_at=datetime.fromisoformat(row["created_at"]),
            started_at=(
                datetime.fromisoformat(row["started_at"]) if row["started_at"] else None
            ),
            completed_at=(
                datetime.fromisoformat(row["completed_at"])
                if row["completed_at"]
                else None
            ),
            request_body=json.loads(row["request_body"]),
            request_headers=(
                json.loads(row["request_headers"]) if row["request_headers"] else {}
            ),
            response_body=(
                json.loads(row["response_body"]) if row["response_body"] else None
            ),
            response_status=row["response_status"],
            error_message=row["error_message"],
            estimated_tokens=row["estimated_tokens"] or 0,
            source=row["source"],
            callback_url=row["callback_url"],
        )


# Global database instance
_db: Optional[Database] = None


async def get_database() -> Database:
    global _db
    if _db is None:
        raise RuntimeError("Database not initialized")
    return _db


async def init_database(db_path: str) -> Database:
    global _db
    _db = Database(db_path)
    await _db.connect()
    return _db


async def close_database():
    global _db
    if _db:
        await _db.close()
        _db = None
