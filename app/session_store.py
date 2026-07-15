from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class ChatMessage:
    role: str  # user | assistant | system
    content: str
    ts: float = field(default_factory=time.time)


def _norm_cwd(path: str | None) -> str:
    return (path or "").rstrip("\\/").lower()


@dataclass
class Conversation:
    id: str
    channel: str  # web | telegram
    external_id: str  # web client id or telegram chat id
    cwd: str
    grok_session_id: str | None = None
    # Workspace where grok_session_id was created; resume only if it matches cwd
    grok_session_cwd: str | None = None
    messages: list[ChatMessage] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    title: str = "New chat"

    def to_public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "channel": self.channel,
            "external_id": self.external_id,
            "cwd": self.cwd,
            "grok_session_id": self.grok_session_id,
            "grok_session_cwd": self.grok_session_cwd,
            "title": self.title,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "messages": [asdict(m) for m in self.messages],
        }

    def resumable_session_id(self) -> str | None:
        """Return grok session only if it belongs to the current workspace."""
        if not self.grok_session_id:
            return None
        # Legacy sessions without grok_session_cwd: do NOT resume after folder
        # picker (avoids sticking to Desktop/PDFTOOL memory).
        if not self.grok_session_cwd:
            return None
        if _norm_cwd(self.grok_session_cwd) != _norm_cwd(self.cwd):
            return None
        return self.grok_session_id


class SessionStore:
    """Thread-safe JSON-backed conversation store."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.RLock()
        self._by_id: dict[str, Conversation] = {}
        self._by_external: dict[tuple[str, str], str] = {}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        for item in raw.get("conversations", []):
            msgs = [
                ChatMessage(**m) if isinstance(m, dict) else m
                for m in item.get("messages", [])
            ]
            conv = Conversation(
                id=item["id"],
                channel=item["channel"],
                external_id=item["external_id"],
                cwd=item["cwd"],
                grok_session_id=item.get("grok_session_id"),
                grok_session_cwd=item.get("grok_session_cwd"),
                messages=msgs,
                created_at=item.get("created_at", time.time()),
                updated_at=item.get("updated_at", time.time()),
                title=item.get("title", "New chat"),
            )
            self._by_id[conv.id] = conv
            self._by_external[(conv.channel, conv.external_id)] = conv.id

    def _save(self) -> None:
        payload = {
            "conversations": [c.to_public() for c in self._by_id.values()],
        }
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def get(self, conv_id: str) -> Conversation | None:
        with self._lock:
            return self._by_id.get(conv_id)

    def get_or_create(
        self,
        channel: str,
        external_id: str,
        cwd: str,
        *,
        force_new: bool = False,
    ) -> Conversation:
        with self._lock:
            key = (channel, external_id)
            if not force_new and key in self._by_external:
                existing = self._by_id.get(self._by_external[key])
                if existing:
                    return existing

            conv = Conversation(
                id=str(uuid.uuid4()),
                channel=channel,
                external_id=external_id,
                cwd=cwd,
            )
            self._by_id[conv.id] = conv
            self._by_external[key] = conv.id
            self._save()
            return conv

    def list_for_channel(self, channel: str, external_id: str | None = None) -> list[Conversation]:
        with self._lock:
            items = list(self._by_id.values())
            if channel:
                items = [c for c in items if c.channel == channel]
            if external_id is not None:
                items = [c for c in items if c.external_id == external_id]
            return sorted(items, key=lambda c: c.updated_at, reverse=True)

    def append_message(self, conv_id: str, role: str, content: str) -> Conversation | None:
        with self._lock:
            conv = self._by_id.get(conv_id)
            if not conv:
                return None
            conv.messages.append(ChatMessage(role=role, content=content))
            conv.updated_at = time.time()
            if role == "user" and (not conv.title or conv.title == "New chat"):
                conv.title = content.strip().replace("\n", " ")[:60] or "New chat"
            self._save()
            return conv

    def set_grok_session(self, conv_id: str, session_id: str | None) -> None:
        with self._lock:
            conv = self._by_id.get(conv_id)
            if not conv:
                return
            conv.grok_session_id = session_id
            # Bind session to the workspace it was created in
            conv.grok_session_cwd = conv.cwd if session_id else None
            conv.updated_at = time.time()
            self._save()

    def set_cwd(self, conv_id: str, cwd: str) -> Conversation | None:
        """
        Update conversation workspace path.

        When the path actually changes, drop grok_session_id so the next job
        starts a fresh agent session in the new folder (resume would keep the
        old workspace context even if --cwd is updated).
        """
        with self._lock:
            conv = self._by_id.get(conv_id)
            if not conv:
                return None
            changed = _norm_cwd(conv.cwd) != _norm_cwd(cwd)
            conv.cwd = cwd
            if changed:
                conv.grok_session_id = None
                conv.grok_session_cwd = None
            conv.updated_at = time.time()
            self._save()
            return conv

    def reset(self, conv_id: str) -> Conversation | None:
        """Clear messages and drop Grok session link (start fresh context)."""
        with self._lock:
            conv = self._by_id.get(conv_id)
            if not conv:
                return None
            conv.messages.clear()
            conv.grok_session_id = None
            conv.grok_session_cwd = None
            conv.title = "New chat"
            conv.updated_at = time.time()
            self._save()
            return conv

    def delete(self, conv_id: str) -> bool:
        with self._lock:
            conv = self._by_id.pop(conv_id, None)
            if not conv:
                return False
            key = (conv.channel, conv.external_id)
            if self._by_external.get(key) == conv_id:
                del self._by_external[key]
            self._save()
            return True
