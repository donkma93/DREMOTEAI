"""Filesystem browse helpers for remote workspace picker (Windows-first)."""

from __future__ import annotations

import os
import string
from pathlib import Path
from typing import Any


def _safe_resolve(raw: str | None) -> Path | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        p = Path(text).expanduser()
        # resolve(strict=False) so we can still show parent of missing paths
        return p.resolve(strict=False)
    except (OSError, RuntimeError, ValueError):
        return None


def list_drives() -> list[dict[str, Any]]:
    """Return available Windows drive roots (and Unix /)."""
    drives: list[dict[str, Any]] = []
    if os.name == "nt":
        for letter in string.ascii_uppercase:
            root = Path(f"{letter}:\\")
            try:
                if root.exists():
                    drives.append(
                        {
                            "name": f"{letter}:",
                            "path": str(root),
                            "type": "drive",
                        }
                    )
            except OSError:
                continue
    else:
        root = Path("/")
        drives.append({"name": "/", "path": str(root), "type": "drive"})
    return drives


def special_folders() -> list[dict[str, Any]]:
    """Common shortcuts: Home, Desktop, Documents, Downloads."""
    home = Path.home()
    candidates = [
        ("Home", home),
        ("Desktop", home / "Desktop"),
        ("Documents", home / "Documents"),
        ("Downloads", home / "Downloads"),
        ("Pictures", home / "Pictures"),
    ]
    out: list[dict[str, Any]] = []
    for name, path in candidates:
        try:
            if path.is_dir():
                out.append({"name": name, "path": str(path.resolve()), "type": "special"})
        except OSError:
            continue
    return out


def browse(path: str | None = None) -> dict[str, Any]:
    """
    List directory entries for the remote folder picker.

    Empty path → drive roots + special shortcuts.
    """
    raw = (path or "").strip()
    if not raw or raw.lower() in ("roots", "drives", "."):
        return {
            "path": "",
            "parent": None,
            "is_root": True,
            "drives": list_drives(),
            "specials": special_folders(),
            "entries": [],
            "error": None,
        }

    target = _safe_resolve(raw)
    if target is None:
        return {
            "path": raw,
            "parent": None,
            "is_root": False,
            "drives": [],
            "specials": [],
            "entries": [],
            "error": f"Invalid path: {raw}",
        }

    if not target.exists():
        parent = str(target.parent) if target.parent != target else None
        return {
            "path": str(target),
            "parent": parent,
            "is_root": False,
            "drives": [],
            "specials": [],
            "entries": [],
            "error": f"Path does not exist: {target}",
        }

    if not target.is_dir():
        parent = str(target.parent)
        return {
            "path": str(target),
            "parent": parent,
            "is_root": False,
            "drives": [],
            "specials": [],
            "entries": [],
            "error": f"Not a directory: {target}",
        }

    # Parent: drive roots (C:\) go back to the roots picker (empty path)
    parent_path: str | None
    try:
        parent = target.parent
        if parent == target:
            parent_path = ""
        else:
            parent_path = str(parent)
    except OSError:
        parent_path = ""

    dirs: list[dict[str, Any]] = []
    files: list[dict[str, Any]] = []
    try:
        with os.scandir(target) as it:
            for entry in it:
                try:
                    name = entry.name
                    # Skip noisy / inaccessible
                    if name in (".", ".."):
                        continue
                    full = str(Path(entry.path).resolve(strict=False))
                    if entry.is_dir(follow_symlinks=False):
                        dirs.append({"name": name, "path": full, "type": "dir"})
                    elif entry.is_file(follow_symlinks=False):
                        files.append({"name": name, "path": full, "type": "file"})
                except OSError:
                    continue
    except PermissionError:
        return {
            "path": str(target),
            "parent": parent_path,
            "is_root": False,
            "drives": [],
            "specials": [],
            "entries": [],
            "error": f"Permission denied: {target}",
        }
    except OSError as e:
        return {
            "path": str(target),
            "parent": parent_path,
            "is_root": False,
            "drives": [],
            "specials": [],
            "entries": [],
            "error": str(e),
        }

    dirs.sort(key=lambda e: e["name"].lower())
    files.sort(key=lambda e: e["name"].lower())

    return {
        "path": str(target),
        "parent": parent_path,
        "is_root": False,
        "drives": [],
        "specials": [],
        "entries": dirs + files,
        "error": None,
    }


def validate_workspace(path: str) -> tuple[Path | None, str | None]:
    """Return (resolved_dir, error). Directory must exist and be accessible."""
    target = _safe_resolve(path)
    if target is None:
        return None, "Invalid path"
    if not target.exists():
        return None, f"Path does not exist: {target}"
    if not target.is_dir():
        return None, f"Not a directory: {target}"
    try:
        # Prove we can list at least one level
        next(os.scandir(target), None)
    except PermissionError:
        return None, f"Permission denied: {target}"
    except OSError as e:
        return None, str(e)
    return target, None
