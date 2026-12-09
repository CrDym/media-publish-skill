"""Shared filesystem paths for book-publishing scripts.

Record files live under a canonical ``records/`` subdirectory of the output
directory. Existing flat installations — the file sitting directly under the
output directory — are still read for backward compatibility; when both exist
the canonical file wins. Each ``XHS_*`` env override, when set, wins outright
and disables the legacy fallback so a pinned file is used verbatim. Importing
this module never writes to the filesystem.
"""

from __future__ import annotations

import os
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPTS_DIR.parent
WORKSPACE_DIR = PROJECT_DIR.parent

OUTPUT_DIR = Path(os.environ.get("XHS_OUTPUT_DIR", WORKSPACE_DIR / "xhs_output")).expanduser()
FONT_PATH = Path(
    os.environ.get("XHS_CARD_FONT_PATH", "~/Library/Fonts/汇文明朝体.otf")
).expanduser()


def _record_path(env_name: str, filename: str) -> Path:
    """Resolve a record file path.

    Canonical ``OUTPUT_DIR / records / filename`` wins when present. If it is
    absent and the ``env_name`` override was not set, fall back to the legacy
    flat ``OUTPUT_DIR / filename`` when it exists. Otherwise return the
    canonical path (the default write target).
    """
    override = os.environ.get(env_name)
    if override and override.strip():
        return Path(override).expanduser()
    canonical = OUTPUT_DIR / "records" / filename
    if canonical.exists():
        return canonical
    legacy = OUTPUT_DIR / filename
    if legacy.exists():
        return legacy
    return canonical


PUBLISHED_BOOKS_FILE = _record_path("XHS_PUBLISHED_BOOKS_FILE", "published_books.json")
COMMENTED_POSTS_FILE = _record_path("XHS_COMMENTED_POSTS_FILE", "commented_posts.json")


def ensure_output_dir() -> Path:
    """Create and return the shared output directory."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    return OUTPUT_DIR
