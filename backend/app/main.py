"""A.C.E. backend application factory."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.staticfiles import StaticFiles

from app import __version__
import anyio

from app.api.deps import Services
from app.api.routes import chat, control, files, memories, system, voice
from app.brain.orchestrator import Orchestrator
from app.brain.providers.registry import ProviderRegistry
from app.brain.router import ModelRouter
from app.core.config import BACKEND_DIR, Settings, get_settings
from app.core.errors import install_error_handlers
from app.core.events import EventBus
from app.core.logging import configure_logging, get_logger
from app.core.security import SecurityMiddleware
from app.memory.database import Database
from app.memory.embeddings import OllamaEmbedder
from app.memory.service import MemoryService
from app.memory.store import MemoryStore
from app.security.approvals import ApprovalBroker
from app.security.permissions import PermissionManager
from app.system.browser import BrowserController
from app.system.desktop import AppIndex
from app.system.files import FileService
from app.system.web import WebClient
from app.tools.builtin import default_registry
from app.voice.stt import SpeechToText
from app.voice.tts import TextToSpeech
from app.voice.wake import WakeWordDetector

log = get_logger("main")
BACKEND_ENV = BACKEND_DIR / ".env"


def build_services(settings: Settings) -> Services:
    db = Database(settings.db_path)
    events = EventBus()
    providers = ProviderRegistry(settings)
    embedder = OllamaEmbedder(settings.ollama_url, settings.embed_model) if settings.embed_enabled else None
    memory = MemoryService(db.sessionmaker, embedder, events, min_similarity=settings.memory_min_similarity)
    tools = default_registry()
    if not settings.allow_keyboard_control:
        for name in ("type_text", "press_keys"):
            tools._tools.pop(name, None)
    files = FileService(db.sessionmaker, protected=[settings.data_dir, BACKEND_ENV])
    web = WebClient()
    browser = BrowserController(headless=settings.browser_headless)
    apps = AppIndex()
    permissions = PermissionManager(db.sessionmaker, events)
    approvals = ApprovalBroker(events, settings.approval_timeout_s)
    whisper_dir = settings.data_dir / "models" / "whisper"
    stt = SpeechToText(
        settings.stt_model, settings.stt_device, settings.stt_compute_type, settings.stt_language, whisper_dir, settings.stt_beam_size
    )
    wake_stt = SpeechToText(settings.wake_model, "cpu", "int8", "en", whisper_dir, beam_size=1)
    return Services(
        settings=settings,
        db=db,
        events=events,
        providers=providers,
        memory=memory,
        embedder=embedder,
        tools=tools,
        permissions=permissions,
        approvals=approvals,
        orchestrator=Orchestrator(
            settings, db.sessionmaker, ModelRouter(settings, providers), memory, tools, permissions, approvals,
            files=files, web=web, browser=browser, apps=apps,
        ),
        stt=stt,
        tts=TextToSpeech(settings.tts_voices_dir, settings.tts_voice),
        wake=WakeWordDetector(wake_stt, settings.wake_names, settings.wake_hotwords, command_stt=stt, debug=settings.wake_debug),
        files=files,
        web=web,
        browser=browser,
        apps=apps,
    )


def create_app(settings: Settings | None = None, services: Services | None = None) -> FastAPI:
    settings = settings or get_settings()
    settings.ensure_dirs()
    token = settings.resolve_api_token()
    svc = services or build_services(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await svc.db.init()
        await svc.permissions.load()
        await svc.files.load()
        async with svc.db.sessionmaker() as s:
            purged = await MemoryStore(s).purge_expired()
        log.info(
            "ACE backend ready",
            extra={"ctx": {"version": __version__, "provider": svc.providers.active_name, "purged_memories": purged,
                           "paused": svc.permissions.paused}},
        )
        async with anyio.create_task_group() as tg:
            # Index any memories missing embeddings without delaying startup.
            tg.start_soon(svc.memory.backfill)
            yield
            tg.cancel_scope.cancel()
        svc.approvals.deny_all()
        await anyio.to_thread.run_sync(svc.browser.shutdown)
        await svc.web.aclose()
        await svc.providers.aclose()
        if svc.embedder is not None:
            await svc.embedder.aclose()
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
    for r in (system.router, chat.router, memories.router, voice.router, control.router, files.router):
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
