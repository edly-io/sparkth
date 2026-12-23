import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.metadata import PackageNotFoundError, version

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.types import Lifespan

import sparkth.lib.audit.callbacks  # noqa: F401  # registers the process-global LangChain audit callback on import
from sparkth.api.v1 import api_router
from sparkth.core.audit.middleware import AuditContextMiddleware
from sparkth.core.config import MCP_MOUNT_PATH, get_settings
from sparkth.core.exceptions.handlers import EXCEPTION_HANDLERS
from sparkth.core.i18n.middleware import LocaleMiddleware
from sparkth.core.plugins.service import get_plugin_service
from sparkth.core.routes.hooks import PLUGIN_ROUTERS
from sparkth.lib.log import configure_logging, get_logger
from sparkth.lib.permissions import replace_permission_cache_token
from sparkth.lib.plugins import PluginAccessMiddleware, get_plugin_loader
from sparkth.mcp.server import mcp, register_plugin_tools

configure_logging()

logger = get_logger(__name__)

settings = get_settings()


@asynccontextmanager
async def plugin_lifespan() -> AsyncIterator[None]:
    """
    Plugin lifespan context manager.

    Owns the stateful side of plugins: ensures every plugin has a DB row on
    startup and unloads plugins on shutdown. Route registration is DB-free and
    happens in assemble_app(), not here.
    """
    plugin_service = get_plugin_service()
    await plugin_service.get_or_create_all()

    yield

    try:
        get_plugin_loader().unload_all()
    except (RuntimeError, AttributeError) as e:
        logger.error(f"Plugin cleanup failed: {e}")


try:
    __version__ = version("sparkth")
except PackageNotFoundError:
    __version__ = "unknown"
    logger.warning("Package 'sparkth' not found; version set to 'unknown'")

# Note: Using path="/" causes connection issues with Claude
mcp_app = mcp.http_app(path="/mcp")


def mount_frontend(application: FastAPI) -> None:
    """Mount the static frontend export at "/" when serving is enabled.

    Serving is opt-in via SERVE_FRONTEND (the production image enables it).
    Startup fails (StaticFiles raises RuntimeError) if FRONTEND_DIR is missing:
    the app must never come up half-served when asked to serve the frontend.
    """
    frontend_settings = get_settings()
    if not frontend_settings.SERVE_FRONTEND:
        return
    application.mount("/", StaticFiles(directory=frontend_settings.FRONTEND_DIR, html=True), name="frontend")


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Run the app's startup and shutdown steps, with both the MCP and plugin lifespans.

    The permission cache token is replaced before the app serves requests.
    - Entries stored before a migration are not used once Redis stores the new permission cache token.
    - A Redis that refuses the new token does not stop the app.

    Args:
        application: The app being started.

    Returns:
        A context manager that the app serves requests inside.
    """
    await replace_permission_cache_token()

    async with mcp_app.lifespan(application):
        async with plugin_lifespan():
            logger.info("Registering MCP tools from plugins...")
            register_plugin_tools()
            all_tools = await asyncio.create_task(mcp.list_tools())
            logger.info(f"MCP server ready with {len(all_tools)} total tool(s) registered")

            # Mount frontend static files AFTER plugin routes are registered,
            # so plugin API routes take precedence over the catch-all "/" mount.
            mount_frontend(application)

            yield


def _register_plugin_routes(application: FastAPI) -> None:
    """Register every loaded plugin's routers. DB-free: only imports and include_router."""
    plugin_loader = get_plugin_loader()
    loaded_plugins = plugin_loader.get_loaded_plugins()
    if loaded_plugins:
        loaded_plugin_names = [name for name, _plugin in loaded_plugins]
        logger.info(f"Loaded {len(loaded_plugins)} plugin(s): {', '.join(loaded_plugin_names)}")

    for _plugin, router in PLUGIN_ROUTERS.iter_items():
        application.include_router(router)


def _register_exception_handlers(application: FastAPI) -> None:
    """Wire every registered exception handler onto the app (parallels _register_plugin_routes).

    Iterates the EXCEPTION_HANDLERS registry (populated by core/plugins at import/plugin-load
    time) and calls add_exception_handler per type -> handler, inheriting Starlette's
    MRO-correct dispatch.
    """
    for exc_type, handler in EXCEPTION_HANDLERS.iter_values():
        application.add_exception_handler(exc_type, handler)


def assemble_app(lifespan: Lifespan[FastAPI] | None = None) -> FastAPI:
    """
    Build the fully-routed FastAPI app. DB-free: no I/O and no event loop required.

    Pass lifespan=None (the default) for codegen and tests that only need the
    route map; production startup passes the real lifespan below.
    """
    # Core audit event classes register on the AUDIT_EVENTS hook when
    # app.core.audit.events imports (pulled in through api_router's endpoints,
    # which import from app.lib.audit).
    application = FastAPI(lifespan=lifespan)
    application.mount(MCP_MOUNT_PATH, mcp_app)
    application.add_middleware(
        PluginAccessMiddleware,
        exclude_paths=[
            "/docs",
            "/redoc",
            "/openapi.json",
            "/plugins",
            "/api/v1/auth",
        ],
    )
    # Wraps PluginAccessMiddleware so its responses (and everything inside)
    # render under the request's negotiated locale.
    application.add_middleware(LocaleMiddleware)
    # Added last so it wraps everything (outermost): the audit context must
    # exist before any other middleware or handler runs.
    application.add_middleware(AuditContextMiddleware)
    application.include_router(api_router, prefix="/api/v1")
    _register_plugin_routes(application)
    _register_exception_handlers(application)
    return application


app = assemble_app(lifespan=lifespan)
