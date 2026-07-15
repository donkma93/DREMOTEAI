from __future__ import annotations

import asyncio
import logging
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import __version__
from app.auth import require_http_token, require_ws_token
from app.config import Settings, get_settings
from app.fs_browser import browse as fs_browse, validate_workspace
from app.grok_runner import GrokRunner, StreamEvent
from app.session_store import SessionStore
from app.win_utf8 import configure as _configure_utf8

_configure_utf8()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    force=True,
)
logger = logging.getLogger("dremoteai")

ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = Path(__file__).resolve().parent / "static"
DATA_DIR = ROOT / "data"


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)
    conversation_id: str | None = None
    client_id: str = Field(default="web-default")
    cwd: str | None = None
    new_conversation: bool = False


class ResetRequest(BaseModel):
    conversation_id: str | None = None
    client_id: str = "web-default"


class WorkspaceRequest(BaseModel):
    path: str = Field(min_length=1)
    conversation_id: str | None = None
    client_id: str = "web-default"


class AppState:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.store = SessionStore(DATA_DIR / "conversations.json")
        self.runner = GrokRunner(self.settings)
        self.telegram_task: asyncio.Task[None] | None = None


state = AppState()


@asynccontextmanager
async def lifespan(app: FastAPI):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    s = state.settings
    logger.info(
        "DRemoteAI v%s - bind=%s:%s cwd=%s yolo=%s grok=%s",
        __version__,
        s.host_bind,
        s.host_port,
        s.grok_cwd,
        s.grok_yolo,
        state.runner.resolve_bin(),
    )
    if s.host_token in ("change-me", "change-me-to-a-long-random-string"):
        logger.warning(
            "HOST_TOKEN is still the default - change it in .env before exposing remotely!"
        )

    if s.telegram_enabled:
        from app.telegram_bot import start_telegram_bot

        state.telegram_task = asyncio.create_task(
            start_telegram_bot(state),
            name="telegram-bot",
        )
        logger.info("Telegram bot starting...")
    else:
        logger.info("Telegram disabled (set TELEGRAM_BOT_TOKEN to enable)")

    yield

    if state.telegram_task:
        state.telegram_task.cancel()
        try:
            await state.telegram_task
        except asyncio.CancelledError:
            pass
    await state.runner.cancel_all()


app = FastAPI(
    title="DRemoteAI",
    description="Remote gateway to Grok Build agent on your PC",
    version=__version__,
    lifespan=lifespan,
)


@app.get("/api/health")
async def health() -> dict[str, Any]:
    return {
        "ok": True,
        "version": __version__,
        "cwd": str(state.settings.grok_cwd),
        "yolo": state.settings.grok_yolo,
        "telegram": state.settings.telegram_enabled,
        "grok_bin": state.runner.resolve_bin(),
    }


@app.get("/api/me")
async def me(_: Annotated[str, Depends(require_http_token)]) -> dict[str, Any]:
    return {
        "authenticated": True,
        "cwd": str(state.settings.grok_cwd),
        "yolo": state.settings.grok_yolo,
        "model": state.settings.grok_model or "(default)",
        "telegram": state.settings.telegram_enabled,
    }


@app.get("/api/fs/browse")
async def api_fs_browse(
    _: Annotated[str, Depends(require_http_token)],
    path: str = "",
) -> dict[str, Any]:
    """
    Browse PC filesystem for the mobile workspace picker.

    Empty path returns drive roots + special folders (Desktop, Downloads, …).
    """
    return fs_browse(path)


@app.post("/api/workspace")
async def api_set_workspace(
    body: WorkspaceRequest,
    _: Annotated[str, Depends(require_http_token)],
) -> dict[str, Any]:
    """Validate a folder and optionally bind it to the active conversation."""
    target, err = validate_workspace(body.path)
    if err or target is None:
        raise HTTPException(400, err or "Invalid workspace")

    resolved = str(target)
    conv_id = body.conversation_id
    if conv_id:
        conv = state.store.get(conv_id)
        if conv:
            state.store.set_cwd(conv.id, resolved)
            return {
                "ok": True,
                "cwd": resolved,
                "conversation_id": conv.id,
            }

    # Ensure client has a conversation at this cwd (reuse or create)
    conv = state.store.get_or_create("web", body.client_id, resolved)
    if conv.cwd != resolved:
        state.store.set_cwd(conv.id, resolved)
        conv = state.store.get(conv.id) or conv
    return {
        "ok": True,
        "cwd": resolved,
        "conversation_id": conv.id,
    }


@app.get("/api/conversations")
async def list_conversations(
    _: Annotated[str, Depends(require_http_token)],
    client_id: str = "web-default",
) -> dict[str, Any]:
    items = state.store.list_for_channel("web", client_id)
    return {
        "conversations": [
            {
                "id": c.id,
                "title": c.title,
                "cwd": c.cwd,
                "updated_at": c.updated_at,
                "message_count": len(c.messages),
            }
            for c in items
        ]
    }


@app.get("/api/conversations/{conv_id}")
async def get_conversation(
    conv_id: str,
    _: Annotated[str, Depends(require_http_token)],
) -> dict[str, Any]:
    conv = state.store.get(conv_id)
    if not conv:
        raise HTTPException(404, "Conversation not found")
    return conv.to_public()


@app.post("/api/chat")
async def chat(
    body: ChatRequest,
    _: Annotated[str, Depends(require_http_token)],
) -> dict[str, Any]:
    """Non-streaming chat (waits for full Grok response). Prefer WebSocket for UX."""
    if body.cwd:
        resolved, err = validate_workspace(body.cwd)
        if err or resolved is None:
            raise HTTPException(400, err or "Invalid workspace")
        cwd = resolved
    else:
        cwd = Path(state.settings.grok_cwd)
    conv = state.store.get_or_create(
        "web",
        body.client_id,
        str(cwd),
        force_new=body.new_conversation,
    )
    if Path(conv.cwd).expanduser().resolve(strict=False) != cwd.resolve(strict=False):
        state.store.set_cwd(conv.id, str(cwd))
        conv = state.store.get(conv.id) or conv
    if body.conversation_id:
        existing = state.store.get(body.conversation_id)
        if existing:
            conv = existing

    state.store.append_message(conv.id, "user", body.message)
    result = await state.runner.run(
        body.message,
        cwd=Path(conv.cwd),
        resume_session_id=conv.resumable_session_id(),
        job_id=f"http-{conv.id}",
    )
    if result.session_id:
        state.store.set_grok_session(conv.id, result.session_id)
    state.store.append_message(conv.id, "assistant", result.text or "(empty response)")
    updated = state.store.get(conv.id)
    return {
        "conversation_id": conv.id,
        "text": result.text,
        "error": result.error,
        "session_id": result.session_id,
        "messages": updated.to_public()["messages"] if updated else [],
    }


@app.post("/api/reset")
async def reset_conversation(
    body: ResetRequest,
    _: Annotated[str, Depends(require_http_token)],
) -> dict[str, Any]:
    if body.conversation_id:
        conv = state.store.reset(body.conversation_id)
        if not conv:
            raise HTTPException(404, "Conversation not found")
        return {"ok": True, "conversation": conv.to_public()}

    conv = state.store.get_or_create(
        "web",
        body.client_id,
        str(state.settings.grok_cwd),
        force_new=True,
    )
    return {"ok": True, "conversation": conv.to_public()}


@app.websocket("/ws/chat")
async def ws_chat(websocket: WebSocket) -> None:
    """
    Web chat channel.

    Receive loop stays free so application-level ping/pong works even while a
    Grok job is running. Jobs run as background tasks so proxies (Tailscale
    Funnel, mobile browsers) do not idle-timeout the socket mid-run.
    """
    settings = state.settings
    await websocket.accept()
    if not await require_ws_token(websocket, settings):
        return

    client_id = websocket.query_params.get("client_id") or "web-default"
    conv_id = websocket.query_params.get("conversation_id")
    cwd_param = websocket.query_params.get("cwd")
    job_task: asyncio.Task[None] | None = None
    send_lock = asyncio.Lock()

    async def send_json(payload: dict[str, Any]) -> None:
        async with send_lock:
            await websocket.send_json(payload)

    async def run_chat_job(raw: dict[str, Any]) -> None:
        nonlocal conv_id
        message = (raw.get("message") or "").strip()
        if not message:
            await send_json({"type": "error", "data": "Empty message"})
            return

        raw_cwd = (raw.get("cwd") or cwd_param or "").strip()
        if raw_cwd:
            resolved, cwd_err = validate_workspace(raw_cwd)
            if cwd_err or resolved is None:
                await send_json({"type": "error", "data": f"Workspace: {cwd_err}"})
                return
            cwd = resolved
        else:
            cwd = Path(settings.grok_cwd).expanduser()

        force_new = bool(raw.get("new_conversation"))
        if raw.get("conversation_id"):
            conv = state.store.get(raw["conversation_id"])
            if not conv:
                conv = state.store.get_or_create("web", client_id, str(cwd), force_new=True)
        else:
            conv = state.store.get_or_create(
                "web",
                client_id,
                str(cwd),
                force_new=force_new,
            )
        # Client may switch folder mid-conversation — honor latest cwd and
        # drop Grok resume so the agent does not stay in the old project.
        try:
            prev_cwd = str(Path(conv.cwd).expanduser().resolve(strict=False))
            next_cwd = str(cwd.resolve(strict=False))
        except OSError:
            prev_cwd = str(conv.cwd)
            next_cwd = str(cwd)
        cwd_changed = prev_cwd.rstrip("\\/").lower() != next_cwd.rstrip("\\/").lower()
        if cwd_changed:
            state.store.set_cwd(conv.id, str(cwd))
            conv = state.store.get(conv.id) or conv
            logger.info(
                "Workspace changed for conv %s: %s -> %s (cleared grok session)",
                conv.id,
                prev_cwd,
                next_cwd,
            )
        conv_id = conv.id
        state.store.append_message(conv.id, "user", message)

        # Resume only if session was created in this same workspace
        # (legacy sessions without grok_session_cwd are not resumed).
        resume_id = None if cwd_changed else conv.resumable_session_id()

        job_id = f"ws-{uuid.uuid4()}"
        await send_json(
            {
                "type": "job_start",
                "job_id": job_id,
                "conversation_id": conv.id,
                "cwd": conv.cwd,
                "fresh_session": resume_id is None,
            }
        )

        async def on_event(ev: StreamEvent) -> None:
            payload: dict[str, Any] = {
                "type": ev.type,
                "data": ev.data,
                "conversation_id": conv.id,
                "job_id": job_id,
            }
            if ev.meta:
                payload["meta"] = ev.meta
            try:
                await send_json(payload)
            except Exception:
                logger.exception("Failed to push WS event")

        try:
            result = await state.runner.run(
                message,
                cwd=Path(conv.cwd),
                resume_session_id=resume_id,
                job_id=job_id,
                on_event=on_event,
            )
            if result.session_id:
                state.store.set_grok_session(conv.id, result.session_id)
            state.store.append_message(
                conv.id,
                "assistant",
                result.text or "(empty response)",
            )
            await send_json(
                {
                    "type": "job_done",
                    "job_id": job_id,
                    "conversation_id": conv.id,
                    "text": result.text,
                    "error": result.error,
                    "session_id": result.session_id,
                }
            )
        except asyncio.CancelledError:
            logger.info("WS job cancelled client_id=%s job_id=%s", client_id, job_id)
            try:
                await send_json(
                    {
                        "type": "error",
                        "data": "Job cancelled (connection closed or superseded)",
                        "job_id": job_id,
                        "conversation_id": conv.id,
                    }
                )
            except Exception:
                pass
            raise
        except Exception as e:
            logger.exception("WS job failed")
            try:
                await send_json({"type": "error", "data": str(e), "job_id": job_id})
            except Exception:
                pass

    # Server keepalive so idle tunnels (Tailscale / mobile) stay warm even if
    # the client tab is backgrounded and cannot send pings.
    async def server_keepalive() -> None:
        while True:
            await asyncio.sleep(20)
            try:
                await send_json({"type": "pong", "keepalive": True})
            except Exception:
                return

    keepalive_task = asyncio.create_task(server_keepalive())

    try:
        await send_json(
            {
                "type": "ready",
                "cwd": str(settings.grok_cwd),
                "yolo": settings.grok_yolo,
                "version": __version__,
            }
        )

        while True:
            raw = await websocket.receive_json()
            msg_type = raw.get("type") or "chat"

            if msg_type == "ping":
                await send_json({"type": "pong"})
                continue

            if msg_type == "reset":
                target = raw.get("conversation_id") or conv_id
                if target:
                    state.store.reset(target)
                else:
                    c = state.store.get_or_create(
                        "web",
                        client_id,
                        str(settings.grok_cwd),
                        force_new=True,
                    )
                    conv_id = c.id
                await send_json({"type": "reset_ok", "conversation_id": conv_id})
                continue

            if msg_type != "chat":
                await send_json({"type": "error", "data": f"Unknown type: {msg_type}"})
                continue

            if job_task and not job_task.done():
                await send_json(
                    {
                        "type": "error",
                        "data": "Agent đang chạy — đợi job hiện tại xong rồi gửi tiếp.",
                    }
                )
                continue

            job_task = asyncio.create_task(run_chat_job(raw))

    except WebSocketDisconnect:
        logger.info("WebSocket disconnected client_id=%s", client_id)
    except Exception as e:
        logger.exception("WebSocket error")
        try:
            await send_json({"type": "error", "data": str(e)})
            await websocket.close()
        except Exception:
            pass
    finally:
        keepalive_task.cancel()
        if job_task and not job_task.done():
            job_task.cancel()
            try:
                await job_task
            except (asyncio.CancelledError, Exception):
                pass
        try:
            await keepalive_task
        except (asyncio.CancelledError, Exception):
            pass


# Static UI
if STATIC_DIR.is_dir():
    app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/j/{code}")
    async def join_via_code(code: str) -> FileResponse:
        """
        Short QR entry: /j/ABC12XYZ
        Same SPA as /; client reads code from path and auto-logs in.
        """
        return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/join-info")
async def join_info() -> dict[str, Any]:
    """Public: only whether join path style is supported (no secrets)."""
    return {"join_path": True, "version": __version__}


def create_app() -> FastAPI:
    return app
