"""A.C.E. backend application factory."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.api.deps import Services
from app.api.routes import chat, memories, system, voice
from app.brain.orchestrator import Orchestrator
from app.brain.providers.registry import ProviderRegistry
from app.core.config import Settings, get_settings
from app.core.errors import install_error_handlers
from app.core.logging import configure_logging, get_logger
from app.core.security import SecurityMiddleware
from app.memory.database import Database
from app.memory.store import MemoryStore
from app.voice.stt import SpeechToText
from app.voice.tts import TextToSpeech

log = get_logger("main")


def build_services(settings: Settings) -> Services:
    db = Database(settings.db_path)
    providers = ProviderRegistry(settings)
    return Services(
        settings=settings,
        db=db,
        providers=providers,
        orchestrator=Orchestrator(settings, db.sessionmaker, providers),
        stt=SpeechToText(
            settings.stt_model,
            settings.stt_device,
            settings.stt_compute_type,
            settings.stt_language,
            settings.data_dir / "models" / "whisper",
            settings.stt_beam_size,
        ),
        tts=TextToSpeech(settings.tts_voices_dir, settings.tts_voice),
    )


def create_app(settings: Settings | None = None, services: Services | None = None) -> FastAPI:
    settings = settings or get_settings()
    settings.ensure_dirs()
    token = settings.resolve_api_token()
    svc = services or build_services(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await svc.db.init()
        async with svc.db.sessionmaker() as s:
            purged = await MemoryStore(s).purge_expired()
        log.info(
            "ACE backend ready",
            extra={"ctx": {"version": __version__, "provider": svc.providers.active_name, "purged_memories": purged}},
        )
        yield
        await svc.providers.aclose()
        await svc.db.close()
        log.info("ACE backend stopped")

    app = FastAPI(
        title="A.C.E. Backend",
        version=__version__,
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.state.services = svc
    app.add_middleware(SecurityMiddleware, token_getter=lambda: token)
    install_error_handlers(app)

    api = APIRouter(prefix="/api")
    for r in (system.router, chat.router, memories.router, voice.router):
        api.include_router(r)
    app.include_router(api)

    # Serve the built UI (same origin, so no CORS needed). Mounted last so /api wins.
    if settings.frontend_dist.is_dir() and (settings.frontend_dist / "index.html").exists():
        app.mount("/", StaticFiles(directory=settings.frontend_dist, html=True), name="ui")

    return app


def _watch_parent_stdin() -> None:
    """When launched by the desktop shell, exit as soon as the parent's stdin pipe
    closes (normal quit, crash or kill), so the backend can never be orphaned."""
    import os
    import sys
    import threading

    def _watch() -> None:
        try:
            while sys.stdin.buffer.read(1024):
                pass
        except Exception:  # noqa: BLE001
            pass
        log.warning("parent process gone - shutting down")
        os._exit(0)

    threading.Thread(target=_watch, name="parent-watchdog", daemon=True).start()


def run() -> None:
    import os

    import uvicorn

    settings = get_settings()
    configure_logging(settings.log_level)
    if os.environ.get("ACE_PARENT_WATCH") == "1":
        _watch_parent_stdin()
    app = create_app(settings)
    uvicorn.run(app, host=settings.host, port=settings.port, log_config=None, access_log=False)
