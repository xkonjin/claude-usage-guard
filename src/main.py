"""Main entry point for Claude Usage Guard."""

import argparse
import asyncio
import logging
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api import admin, jobs, proxy, status
from .config import AppConfig, load_config, set_config
from .database import close_database, init_database
from .services.anthropic_client import close_anthropic_client
from .services.queue_worker import get_queue_worker


def setup_logging(config: AppConfig):
    """Configure logging based on config."""
    level = getattr(logging, config.logging.level.upper(), logging.INFO)

    if config.logging.format == "json":
        import structlog

        structlog.configure(
            processors=[
                structlog.stdlib.filter_by_level,
                structlog.stdlib.add_logger_name,
                structlog.stdlib.add_log_level,
                structlog.stdlib.PositionalArgumentsFormatter(),
                structlog.processors.TimeStamper(fmt="iso"),
                structlog.processors.StackInfoRenderer(),
                structlog.processors.format_exc_info,
                structlog.processors.UnicodeDecoder(),
                structlog.processors.JSONRenderer(),
            ],
            wrapper_class=structlog.stdlib.BoundLogger,
            context_class=dict,
            logger_factory=structlog.stdlib.LoggerFactory(),
            cache_logger_on_first_use=True,
        )

    logging.basicConfig(
        level=level,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )

    if config.logging.file:
        file_handler = logging.FileHandler(config.logging.file)
        file_handler.setLevel(level)
        logging.getLogger().addHandler(file_handler)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup and shutdown events."""
    config = app.state.config

    # Startup
    logging.info("Starting Claude Usage Guard...")

    # Initialize database
    db_path = Path(config.database_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    await init_database(str(db_path))
    logging.info(f"Database initialized at {db_path}")

    # Start queue worker
    worker = get_queue_worker()
    await worker.start()

    logging.info(
        f"Claude Usage Guard running on {config.server.host}:{config.server.port}"
    )
    logging.info(f"Upstream: {config.upstream.base_url}")
    logging.info(
        f"Plan: {config.plan.name} (5h: {config.plan.limits.tokens_per_5h:,} tokens)"
    )

    yield

    # Shutdown
    logging.info("Shutting down Claude Usage Guard...")
    await worker.stop()
    await close_anthropic_client()
    await close_database()
    logging.info("Shutdown complete")


def create_app(config: AppConfig) -> FastAPI:
    """Create the FastAPI application."""
    app = FastAPI(
        title="Claude Usage Guard",
        description="Usage-aware queueing proxy for Claude API",
        version="0.1.0",
        lifespan=lifespan,
    )

    # Store config in app state
    app.state.config = config

    # CORS middleware
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Include routers
    app.include_router(proxy.router, tags=["proxy"])
    app.include_router(status.router, tags=["status"])
    app.include_router(jobs.router, tags=["jobs"])
    app.include_router(admin.router, tags=["admin"])

    return app


def main():
    """CLI entry point."""
    parser = argparse.ArgumentParser(description="Claude Usage Guard")
    parser.add_argument(
        "-c",
        "--config",
        type=str,
        help="Path to config file",
    )
    parser.add_argument(
        "--host",
        type=str,
        default=None,
        help="Host to bind to (overrides config)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="Port to bind to (overrides config)",
    )
    parser.add_argument(
        "--reload",
        action="store_true",
        help="Enable auto-reload for development",
    )

    args = parser.parse_args()

    # Load config
    config = load_config(args.config)

    # Apply CLI overrides
    if args.host:
        config.server.host = args.host
    if args.port:
        config.server.port = args.port

    # Set global config
    set_config(config)

    # Setup logging
    setup_logging(config)

    # Create and run app
    app = create_app(config)

    uvicorn.run(
        app,
        host=config.server.host,
        port=config.server.port,
        reload=args.reload,
    )


if __name__ == "__main__":
    main()
