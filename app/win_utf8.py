"""Force UTF-8 stdio / env on Windows to avoid 'charmap' codec errors.

Call ``configure()`` as early as possible (before logging or print of non-ASCII).
Safe to call multiple times and on non-Windows.
"""

from __future__ import annotations

import os
import sys


_configured = False


def configure() -> None:
    global _configured
    if _configured:
        return
    _configured = True

    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    os.environ.setdefault("PYTHONUTF8", "1")

    if sys.platform != "win32":
        return

    for stream_name in ("stdout", "stderr", "stdin"):
        stream = getattr(sys, stream_name, None)
        if stream is None:
            continue
        try:
            # Python 3.7+: reconfigure TextIOWrapper
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:
            try:
                import io

                buf = getattr(stream, "buffer", None)
                if buf is not None:
                    wrapped = io.TextIOWrapper(
                        buf,
                        encoding="utf-8",
                        errors="replace",
                        line_buffering=True,
                    )
                    setattr(sys, stream_name, wrapped)
            except Exception:
                pass

    # Make default logging StreamHandler safe if basicConfig already ran later
    try:
        import logging

        for handler in logging.root.handlers:
            if isinstance(handler, logging.StreamHandler):
                try:
                    stream = handler.stream
                    if hasattr(stream, "reconfigure"):
                        stream.reconfigure(encoding="utf-8", errors="replace")
                except Exception:
                    pass
    except Exception:
        pass


