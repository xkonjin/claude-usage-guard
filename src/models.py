"""Database models and schemas for Claude Usage Guard."""

import uuid
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class JobStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class UsageRecord(BaseModel):
    """A single usage record."""

    id: Optional[int] = None
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    request_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    model: str
    input_tokens: int
    output_tokens: int
    cache_creation_tokens: int = 0
    cache_read_tokens: int = 0
    cost_usd: float = 0.0
    source: str = "unknown"
    device_id: Optional[str] = None


class JobRecord(BaseModel):
    """A queued job."""

    id: Optional[int] = None
    job_id: str = Field(default_factory=lambda: f"job_{uuid.uuid4().hex[:12]}")
    status: JobStatus = JobStatus.PENDING
    priority: int = 5
    created_at: datetime = Field(default_factory=datetime.utcnow)
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    request_body: Dict[str, Any]
    request_headers: Dict[str, str] = Field(default_factory=dict)
    response_body: Optional[Dict[str, Any]] = None
    response_status: Optional[int] = None
    error_message: Optional[str] = None
    estimated_tokens: int = 0
    source: str = "unknown"
    callback_url: Optional[str] = None


class BudgetWindow(str, Enum):
    FIVE_HOURS = "5h"
    DAY = "day"
    WEEK = "week"


class BudgetSnapshot(BaseModel):
    """Budget usage snapshot for a time window."""

    window_type: BudgetWindow
    window_start: datetime
    tokens_used: int = 0
    cost_usd: float = 0.0
    updated_at: datetime = Field(default_factory=datetime.utcnow)


class UsageSummary(BaseModel):
    """Current usage summary across all windows."""

    tokens_5h: int = 0
    tokens_day: int = 0
    tokens_week: int = 0
    cost_day: float = 0.0

    limit_tokens_5h: int
    limit_tokens_day: int
    limit_tokens_week: int
    limit_cost_day: float

    pct_5h: float = 0.0
    pct_day: float = 0.0
    pct_week: float = 0.0
    pct_cost: float = 0.0

    resets_5h_at: datetime
    resets_day_at: datetime
    resets_week_at: datetime

    burn_rate_tokens_per_min: float = 0.0
    estimated_limit_hit_at: Optional[datetime] = None
    queue_depth: int = 0


class BudgetDecision(BaseModel):
    """Result of budget policy check."""

    allowed: bool
    reason: Optional[str] = None
    exceeded_budget: Optional[str] = None
    limit: Optional[int] = None
    used: Optional[int] = None
    remaining: Optional[int] = None
    resets_at: Optional[datetime] = None
    resets_in_seconds: Optional[int] = None


# API Request/Response models
class MessageRequest(BaseModel):
    """Anthropic messages API request."""

    model: str
    messages: List[Dict[str, Any]]
    max_tokens: int = 4096
    system: Optional[str] = None
    temperature: Optional[float] = None
    stream: bool = False

    # Additional fields passed through
    class Config:
        extra = "allow"


class UsageInfo(BaseModel):
    """Token usage from API response."""

    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0


class StatusResponse(BaseModel):
    """Response for /status endpoint."""

    status: str = "healthy"
    usage: UsageSummary
    warnings: List[str] = Field(default_factory=list)


class JobResponse(BaseModel):
    """Response for job creation."""

    queued: bool = True
    job_id: str
    position: int
    estimated_start: Optional[datetime] = None
    status_url: str


class BudgetExceededError(BaseModel):
    """Error response when budget is exceeded."""

    error: Dict[str, Any]
