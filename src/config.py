"""Configuration model for Claude Usage Guard."""

import os
from pathlib import Path
from typing import Dict, Literal, Optional

import yaml
from pydantic import BaseModel, Field, field_validator
from pydantic_settings import BaseSettings


class ServerConfig(BaseModel):
    host: str = "0.0.0.0"
    port: int = 8318


class UpstreamConfig(BaseModel):
    base_url: str = "http://127.0.0.1:8317"  # Default to Quotio
    auth_token: Optional[str] = None
    timeout_seconds: int = 300


class PlanLimits(BaseModel):
    tokens_per_5h: int = 220000
    tokens_per_day: int = 500000
    tokens_per_week: int = 2000000
    cost_per_day_usd: float = 200.0


class WarningThresholds(BaseModel):
    soft: float = 0.70
    hard: float = 0.90
    critical: float = 0.95


class PlanConfig(BaseModel):
    name: str = "enterprise_max"
    limits: PlanLimits = Field(default_factory=PlanLimits)
    model_weights: Dict[str, float] = Field(
        default_factory=lambda: {
            "claude-sonnet-4-5": 1.0,
            "claude-opus-4-5": 2.5,
            "default": 1.0,
        }
    )
    warnings: WarningThresholds = Field(default_factory=WarningThresholds)


class RateLimitPolicy(BaseModel):
    backoff_base_seconds: int = 60
    backoff_max_seconds: int = 3600


class PolicyConfig(BaseModel):
    on_limit_exceeded_interactive: Literal["reject", "reject_with_eta"] = (
        "reject_with_eta"
    )
    on_limit_exceeded_queueable: Literal["queue", "reject"] = "queue"
    pre_estimate_tokens: bool = True
    on_rate_limit: RateLimitPolicy = Field(default_factory=RateLimitPolicy)


class QueueConfig(BaseModel):
    max_pending_jobs: int = 100
    job_timeout_hours: int = 24
    worker_interval_seconds: int = 30


class LoggingConfig(BaseModel):
    level: str = "INFO"
    format: Literal["json", "console"] = "json"
    file: Optional[str] = None


class AppConfig(BaseModel):
    """Main application configuration."""

    server: ServerConfig = Field(default_factory=ServerConfig)
    upstream: UpstreamConfig = Field(default_factory=UpstreamConfig)
    plan: PlanConfig = Field(default_factory=PlanConfig)
    policy: PolicyConfig = Field(default_factory=PolicyConfig)
    queue: QueueConfig = Field(default_factory=QueueConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)
    database_path: str = "./data/usage.db"

    @field_validator("upstream", mode="before")
    @classmethod
    def expand_env_vars(cls, v):
        if isinstance(v, dict) and "auth_token" in v:
            token = v.get("auth_token", "")
            if token and token.startswith("${") and token.endswith("}"):
                env_var = token[2:-1]
                v["auth_token"] = os.environ.get(env_var, "")
        return v


def load_config(config_path: Optional[str] = None) -> AppConfig:
    """Load configuration from YAML file or use defaults."""
    if config_path and Path(config_path).exists():
        with open(config_path) as f:
            data = yaml.safe_load(f)
            return AppConfig(**data)

    # Check default locations
    default_paths = [
        Path("config.yaml"),
        Path("config/config.yaml"),
        Path.home() / ".config" / "claude-usage-guard" / "config.yaml",
    ]

    for path in default_paths:
        if path.exists():
            with open(path) as f:
                data = yaml.safe_load(f)
                return AppConfig(**data)

    return AppConfig()


# Global config instance
_config: Optional[AppConfig] = None


def get_config() -> AppConfig:
    global _config
    if _config is None:
        _config = load_config()
    return _config


def set_config(config: AppConfig):
    global _config
    _config = config
