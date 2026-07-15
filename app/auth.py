from __future__ import annotations

import hmac
import secrets
from pathlib import Path
from typing import Annotated

from fastapi import Depends, HTTPException, Query, Request, WebSocket, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import Settings, get_settings
from app.join_codes import JoinCodeStore

_bearer = HTTPBearer(auto_error=False)

ROOT = Path(__file__).resolve().parent.parent
_join_store = JoinCodeStore(ROOT / "data" / "join_code.json")


def get_join_store() -> JoinCodeStore:
    return _join_store


def tokens_match(provided: str | None, expected: str) -> bool:
    """Constant-time compare; never raises on length mismatch."""
    if not provided or not expected:
        return False
    a = provided.strip().encode("utf-8")
    b = expected.strip().encode("utf-8")
    if len(a) != len(b):
        return False
    return hmac.compare_digest(a, b)


def credential_ok(provided: str | None, settings: Settings) -> bool:
    if not provided:
        return False
    if tokens_match(provided, settings.host_token):
        return True
    # Short join code from QR (case-insensitive)
    if _join_store.is_valid(provided):
        return True
    return False


def extract_token_from_request(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None,
    token_query: str | None,
) -> str | None:
    if credentials and credentials.scheme.lower() == "bearer":
        return credentials.credentials
    header = request.headers.get("X-Host-Token")
    if header:
        return header
    if token_query:
        return token_query
    return None


async def require_http_token(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)] = None,
    token: Annotated[str | None, Query(description="Host token or join code")] = None,
    settings: Annotated[Settings, Depends(get_settings)] = None,  # type: ignore[assignment]
) -> str:
    settings = settings or get_settings()
    provided = extract_token_from_request(request, credentials, token)
    if not credential_ok(provided, settings):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing host token",
        )
    return provided or ""


async def require_ws_token(websocket: WebSocket, settings: Settings) -> bool:
    """Validate token from query ?token= or header Authorization / X-Host-Token."""
    token = websocket.query_params.get("token")
    if not token:
        auth = websocket.headers.get("authorization") or ""
        if auth.lower().startswith("bearer "):
            token = auth[7:].strip()
    if not token:
        token = websocket.headers.get("x-host-token")
    if credential_ok(token, settings):
        return True
    await websocket.close(code=4401, reason="Unauthorized")
    return False


def generate_token() -> str:
    return secrets.token_urlsafe(32)
