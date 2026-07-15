from __future__ import annotations

import json
import secrets
import string
import threading
import time
from pathlib import Path

# Alphabet without ambiguous chars (0/O, 1/I/L)
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


class JoinCodeStore:
    """Short scannable codes that authenticate like HOST_TOKEN (for QR)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.RLock()
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _load(self) -> dict:
        if not self.path.exists():
            return {}
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}

    def _save(self, data: dict) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    @staticmethod
    def _generate(length: int = 8) -> str:
        return "".join(secrets.choice(_ALPHABET) for _ in range(length))

    def get_or_create(self) -> str:
        with self._lock:
            data = self._load()
            code = (data.get("code") or "").strip().upper()
            if code and len(code) >= 6:
                return code
            code = self._generate()
            self._save({"code": code, "created_at": time.time()})
            return code

    def rotate(self) -> str:
        with self._lock:
            code = self._generate()
            self._save({"code": code, "created_at": time.time(), "rotated_at": time.time()})
            return code

    def current(self) -> str | None:
        with self._lock:
            code = (self._load().get("code") or "").strip().upper()
            return code or None

    def is_valid(self, provided: str | None) -> bool:
        if not provided:
            return False
        current = self.current()
        if not current:
            return False
        a = provided.strip().upper().encode("utf-8")
        b = current.encode("utf-8")
        if len(a) != len(b):
            return False
        # constant-time compare
        import hmac

        return hmac.compare_digest(a, b)
