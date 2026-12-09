"""Type-safe, atomic JSON list ledger for publishing record files.

Provides ``read_json_list`` and ``write_json_list`` for the small JSON-list
ledgers used by the book-publishing scripts (``published_books.json``,
``commented_posts.json``).

Reads are fail-*closed*: a missing file returns ``[]`` only when
``allow_missing=True``; any unreadable or malformed content raises
``LedgerError`` so a corrupted ledger never silently resets to empty (which
would let a duplicate post slip through). The malformed original and the last
valid ``.bak`` are never touched by a failed read.

Writes validate types strictly, serialize with ``allow_nan=False``, and write
to a same-directory temp file that is ``fsync``-ed and atomically ``os.replace``-d
over the target. Before overwriting, the current valid target is copied to a
sibling ``<name>.bak`` via the same atomic temp+fsync+replace dance, so the
backup itself is robust. If the target is currently corrupted, the write
raises ``LedgerError`` without overwriting the corrupted original or the
backup — both are preserved for forensic recovery.

Concurrency is guarded per-target with an ``fcntl.flock`` advisory lock on a
sibling ``<name>.lock`` file (macOS/Linux). There is no implicit merge: a
caller that wants staleness detection passes ``expected=<snapshot list>`` and
the write fails ``LedgerError`` if the on-disk list differs while locked. A
caller that deletes records (writes a shorter list) is honoured verbatim.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_DEFAULT_LIST_ITEM = dict


class LedgerError(Exception):
    """Ledger read/write/validation error."""


def _validate_list(
    records: Any, item_type: type, *, source: str
) -> list[Any]:
    if not isinstance(records, list):
        raise LedgerError(
            f"{source}: 顶层必须是列表，实际为 {type(records).__name__}"
        )
    for idx, entry in enumerate(records):
        if not isinstance(entry, item_type):
            raise LedgerError(
                f"{source}: 第 {idx} 项必须是 {item_type.__name__}，"
                f"实际为 {type(entry).__name__}"
            )
    return records


def read_json_list(
    path: str | os.PathLike[str],
    *,
    item_type: type = _DEFAULT_LIST_ITEM,
    allow_missing: bool = False,
) -> list[Any]:
    """Read and validate a JSON list ledger.

    Args:
        path: Ledger file path.
        item_type: Required type for every entry (default ``dict``).
        allow_missing: When ``True`` a missing file returns ``[]``; when
            ``False`` it raises ``LedgerError``.

    Returns:
        The validated list.

    Raises:
        LedgerError: If the file is missing and ``allow_missing`` is ``False``;
            if the file is unreadable or contains malformed JSON (fail-closed,
            the original and ``.bak`` are left intact); if the top-level value
            is not a list; or if any entry fails the ``item_type`` check.
    """
    p = Path(path)
    if not p.exists():
        if allow_missing:
            return []
        raise LedgerError(f"记录文件不存在: {p}")
    try:
        with p.open(encoding="utf-8") as f:
            data = json.load(f)
    except OSError as e:
        raise LedgerError(f"记录文件 {p} 不可读: {e}") from e
    except json.JSONDecodeError as e:
        raise LedgerError(f"记录文件 {p} 内容损坏: {e}") from e
    return _validate_list(data, item_type, source=str(p))


@contextlib.contextmanager
def _locked(target: Path) -> Any:
    """Per-target advisory lock via ``fcntl.flock`` on a sibling ``.lock``."""
    target.parent.mkdir(parents=True, exist_ok=True)
    lock_path = target.with_name(target.name + ".lock")
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        with contextlib.suppress(OSError):
            fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _atomic_replace(target: Path, data: bytes) -> None:
    """Write ``data`` to a same-dir temp, fsync, then ``os.replace`` target.

    Temp files are always cleaned up on failure. The final file is mode 0o600.
    """
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent)
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, target)
    except OSError:
        with contextlib.suppress(OSError):
            tmp_path.unlink()
        raise


def write_json_list(
    path: str | os.PathLike[str],
    records: list[Any],
    *,
    item_type: type = _DEFAULT_LIST_ITEM,
    expected: list[Any] | None = None,
) -> None:
    """Validate and atomically write a JSON list ledger.

    Args:
        path: Ledger file path.
        records: The list to write.
        item_type: Required type for every entry (default ``dict``).
        expected: Optional snapshot the caller previously read. While locked,
            the on-disk list is re-read and compared; a mismatch raises
            ``LedgerError`` (stale snapshot) and the target is not modified.

    Raises:
        LedgerError: If ``records`` is not a list or entries fail
            ``item_type``; if ``records`` contains NaN/Infinity; if the current
            target is corrupted (refusing to overwrite the bad original and
            the last valid ``.bak``); if the ``.bak`` copy fails; or if
            ``expected`` is set and the on-disk list differs.
    """
    _validate_list(records, item_type, source=str(path))
    try:
        blob = (
            json.dumps(records, ensure_ascii=False, indent=2, allow_nan=False)
            + "\n"
        )
    except ValueError as e:
        raise LedgerError(f"记录包含非法 JSON 值 (NaN/Infinity): {e}") from e

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    bak = target.with_name(target.name + ".bak")

    with _locked(target):
        # Re-read while locked: serves as both staleness check and a guard
        # against overwriting a corrupted target. A corrupted/missing file
        # surfaces as LedgerError (missing only when expected is None and the
        # file genuinely absent → allow_missing returns []).
        current = read_json_list(
            target, item_type=item_type, allow_missing=True
        )
        if expected is not None and current != list(expected):
            raise LedgerError(
                f"记录文件 {target} 已被其他进程修改，拒绝写入（stale snapshot）"
            )

        if target.exists():
            # current read succeeded → target is valid; back it up robustly.
            try:
                _atomic_replace(bak, target.read_bytes())
            except OSError as e:
                raise LedgerError(
                    f"备份 {target} 失败，未覆盖目标: {e}"
                ) from e

        _atomic_replace(target, blob.encode("utf-8"))


__all__ = [
    "LedgerError",
    "read_json_list",
    "write_json_list",
]
