"""DRemoteAI - remote gateway to Grok Build agent on your PC."""

from pathlib import Path

__version__ = "1.0.3"


def read_version_file() -> str:
    """Prefer VERSION file next to project root when present (release packages)."""
    root = Path(__file__).resolve().parent.parent
    vf = root / "VERSION"
    if vf.is_file():
        try:
            text = vf.read_text(encoding="utf-8").strip()
            if text:
                return text
        except OSError:
            pass
    return __version__
