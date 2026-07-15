"""Entry point: python run.py"""

from __future__ import annotations

from app.win_utf8 import configure as _configure_utf8

_configure_utf8()

import uvicorn

from app.config import get_settings


def main() -> None:
    settings = get_settings()
    uvicorn.run(
        "app.main:app",
        host=settings.host_bind,
        port=settings.host_port,
        reload=False,
        log_level="info",
        # Protocol-level WebSocket pings (in addition to app-level ping/pong).
        # Helps keep tunnels alive when the tab is idle.
        ws_ping_interval=20.0,
        ws_ping_timeout=20.0,
    )


if __name__ == "__main__":
    main()
