import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from coffer.accounts.api import redacted_validation_handler
from coffer.accounts.api import router as accounts_router
from coffer.advisor.api import router as advisor_router
from coffer.advisor.mcp import start_hub, stop_hub
from coffer.advisor.runs import recover
from coffer.budget.api import router as budget_router
from coffer.cash.api import router as cash_router
from coffer.core.body_limit import BodySizeLimitMiddleware
from coffer.core.config import Settings, get_settings
from coffer.core.db import SessionLocal, get_session_factory
from coffer.core.origin import install_origin_policy
from coffer.imports.api import router as imports_router
from coffer.market.scheduler import start_price_scheduler
from coffer.portfolio.api import router as portfolio_router
from coffer.profile.api import router as profile_router
from coffer.scripts.refresh_prices import fetch_stale, store
from coffer.transactions.api import router as transactions_router


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    refresh_minutes = settings.price_refresh_minutes

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        override = _app.dependency_overrides.get(get_session_factory, get_session_factory)
        try:
            recover(override())
        except Exception:  # e.g. migrations not applied yet: do not block startup
            logging.getLogger(__name__).warning("advisor recovery skipped", exc_info=True)
        scheduler = (
            start_price_scheduler(
                SessionLocal,
                refresh_minutes,
                lambda factory: fetch_stale(factory, refresh_minutes),
                store,
            )
            if refresh_minutes > 0
            else None
        )
        start_hub()  # connects MCP servers in the background; never blocks startup
        try:
            yield
        finally:
            stop_hub()
            if scheduler is not None:
                scheduler.stop()

    app = FastAPI(title="Coffer API", lifespan=lifespan)
    # Middleware order (outermost first): CORS (if enabled) -> Origin check -> body limit -> routes.
    # CORS must be outermost so preflight OPTIONS never reaches the Origin check or auth.
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_request_bytes)
    install_origin_policy(app, settings)
    app.include_router(accounts_router)
    app.add_exception_handler(RequestValidationError, redacted_validation_handler)
    app.include_router(transactions_router)
    app.include_router(budget_router)
    app.include_router(cash_router)
    app.include_router(imports_router)
    app.include_router(profile_router)
    app.include_router(portfolio_router)
    app.include_router(advisor_router)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
