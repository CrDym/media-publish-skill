"""Tests for ``scripts/ledger.py``.

Every test uses ``tmp_path`` and constructs ledgers under it. ``ledger`` takes
explicit paths and never touches ``xhs_output``; we set a temporary ``HOME``
so any incidental path computation stays in the sandbox. No default/production
paths are ever written.
"""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from ledger import LedgerError, read_json_list, write_json_list


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home" / ".xhs").mkdir(parents=True, exist_ok=True)


# --- read ---------------------------------------------------------------


def test_read_returns_validated_list(tmp_path: Path) -> None:
    p = tmp_path / "books.json"
    p.write_text(json.dumps([{"book_name": "活着"}, {"book_name": "围城"}]), "utf-8")

    assert [r["book_name"] for r in read_json_list(p)] == ["活着", "围城"]


def test_read_missing_allowed_returns_empty(tmp_path: Path) -> None:
    assert read_json_list(tmp_path / "missing.json", allow_missing=True) == []


def test_read_missing_disallowed_raises(tmp_path: Path) -> None:
    with pytest.raises(LedgerError, match="不存在"):
        read_json_list(tmp_path / "missing.json")


def test_read_malformed_json_fails_closed(tmp_path: Path) -> None:
    p = tmp_path / "broken.json"
    p.write_text("{not valid json", "utf-8")

    with pytest.raises(LedgerError, match="损坏"):
        read_json_list(p)


def test_read_unreadable_file_fails_closed(tmp_path: Path) -> None:
    p = tmp_path / "perm.json"
    p.write_text(json.dumps([]), "utf-8")
    os.chmod(p, 0o000)
    try:
        with pytest.raises(LedgerError, match="不可读"):
            read_json_list(p)
    finally:
        os.chmod(p, 0o600)


def test_read_non_list_top_level_raises(tmp_path: Path) -> None:
    p = tmp_path / "obj.json"
    p.write_text(json.dumps({"not": "a list"}), "utf-8")

    with pytest.raises(LedgerError, match="顶层必须是列表"):
        read_json_list(p)


def test_read_wrong_entry_type_raises(tmp_path: Path) -> None:
    p = tmp_path / "mixed.json"
    p.write_text(json.dumps([{"ok": True}, "stray"]), "utf-8")

    with pytest.raises(LedgerError, match="第 1 项"):
        read_json_list(p)


def test_read_str_items_with_item_type_str(tmp_path: Path) -> None:
    p = tmp_path / "ids.json"
    p.write_text(json.dumps(["a", "b"]), "utf-8")

    assert read_json_list(p, item_type=str) == ["a", "b"]


def test_read_malformed_preserves_original_and_bak(tmp_path: Path) -> None:
    """A corrupted read must not alter the bad original or a pre-existing .bak."""
    p = tmp_path / "books.json"
    p.write_text("CORRUPT_BYTES", "utf-8")
    bak = p.with_name("books.json.bak")
    bak.write_text(json.dumps([{"book_name": "备份"}], ensure_ascii=False), "utf-8")

    with pytest.raises(LedgerError):
        read_json_list(p)

    assert p.read_text("utf-8") == "CORRUPT_BYTES"
    assert json.loads(bak.read_text("utf-8")) == [{"book_name": "备份"}]


# --- write: basics ------------------------------------------------------


def test_write_creates_file_atomically(tmp_path: Path) -> None:
    p = tmp_path / "records" / "books.json"
    write_json_list(p, [{"book_name": "活着"}])

    assert json.loads(p.read_text("utf-8")) == [{"book_name": "活着"}]
    leftover = [f.name for f in p.parent.iterdir() if f.name.startswith(".books")]
    assert leftover == []


def test_write_rejects_non_list(tmp_path: Path) -> None:
    p = tmp_path / "books.json"
    with pytest.raises(LedgerError, match="顶层必须是列表"):
        write_json_list(p, {"not": "a list"})  # type: ignore[arg-type]


def test_write_rejects_wrong_entry_type(tmp_path: Path) -> None:
    p = tmp_path / "books.json"
    with pytest.raises(LedgerError, match="第 0 项"):
        write_json_list(p, ["stray"])


def test_write_rejects_nan(tmp_path: Path) -> None:
    p = tmp_path / "books.json"
    with pytest.raises(LedgerError, match="非法 JSON 值"):
        write_json_list(p, [{"x": float("nan")}])


def test_write_str_list_round_trips(tmp_path: Path) -> None:
    p = tmp_path / "ids.json"
    write_json_list(p, ["c", "a", "b"], item_type=str)

    assert read_json_list(p, item_type=str) == ["c", "a", "b"]


def test_write_preserves_bak_of_previous_valid(tmp_path: Path) -> None:
    p = tmp_path / "books.json"
    p.write_text(json.dumps([{"book_name": "旧"}], ensure_ascii=False), "utf-8")

    write_json_list(p, [{"book_name": "新"}])

    assert json.loads(p.read_text("utf-8")) == [{"book_name": "新"}]
    assert json.loads(p.with_name("books.json.bak").read_text("utf-8")) == [
        {"book_name": "旧"}
    ]


def test_write_validation_failure_keeps_ledger_and_bak_intact(tmp_path: Path) -> None:
    p = tmp_path / "books.json"
    p.write_text(json.dumps([{"book_name": "旧"}], ensure_ascii=False), "utf-8")
    bak = p.with_name("books.json.bak")
    bak.write_text("BAK_SNAPSHOT", "utf-8")

    with pytest.raises(LedgerError):
        write_json_list(p, [{"ok": True}, "bad"])  # type: ignore[list-item]

    assert json.loads(p.read_text("utf-8")) == [{"book_name": "旧"}]
    assert bak.read_text("utf-8") == "BAK_SNAPSHOT"


def test_write_bak_is_atomic_and_valid_json(tmp_path: Path) -> None:
    """The .bak itself must be a complete, parseable file (atomic replace)."""
    p = tmp_path / "books.json"
    write_json_list(p, [{"v": 1}])
    write_json_list(p, [{"v": 2}])

    bak = p.with_name("books.json.bak")
    assert bak.read_text("utf-8").endswith("\n")
    assert json.loads(bak.read_text("utf-8")) == [{"v": 1}]


def test_write_file_mode_is_owner_only(tmp_path: Path) -> None:
    p = tmp_path / "books.json"
    write_json_list(p, [{"book_name": "活着"}])

    assert (os.stat(p).st_mode & 0o077) == 0


def test_write_utf8_preserved(tmp_path: Path) -> None:
    p = tmp_path / "books.json"
    write_json_list(p, [{"book_name": "百年孤独", "author": "马尔克斯"}])

    assert "百年孤独" in p.read_text("utf-8")


# --- write: corruption & backup failure ---------------------------------


def test_write_refuses_to_overwrite_corrupted_original(tmp_path: Path) -> None:
    """If the current target is corrupted, the write aborts so the bad original
    and the last valid .bak survive for recovery."""
    p = tmp_path / "books.json"
    p.write_text("CORRUPT", "utf-8")
    bak = p.with_name("books.json.bak")
    bak.write_text(json.dumps([{"book_name": "备份"}], ensure_ascii=False), "utf-8")

    with pytest.raises(LedgerError, match="损坏"):
        write_json_list(p, [{"book_name": "新"}])

    assert p.read_text("utf-8") == "CORRUPT"
    assert json.loads(bak.read_text("utf-8")) == [{"book_name": "备份"}]


def test_write_backup_failure_leaves_target_intact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If the .bak copy fails, the target is not overwritten."""
    p = tmp_path / "books.json"
    p.write_text(json.dumps([{"book_name": "旧"}], ensure_ascii=False), "utf-8")

    real_atomic_replace = __import__("ledger")._atomic_replace

    calls = {"n": 0}

    def flaky_atomic_replace(target: Path, data: bytes) -> None:
        # First call (the .bak write) fails; the real target write must not run.
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("disk full")
        real_atomic_replace(target, data)

    monkeypatch.setattr("ledger._atomic_replace", flaky_atomic_replace)

    with pytest.raises(LedgerError, match="备份"):
        write_json_list(p, [{"book_name": "新"}])

    # Target unchanged; no .bak left in a half-written state.
    assert json.loads(p.read_text("utf-8")) == [{"book_name": "旧"}]
    assert calls["n"] == 1


# --- write: staleness / no implicit merge -------------------------------


def test_write_honours_deletion_without_merge(tmp_path: Path) -> None:
    """A shorter list (deletion) is written verbatim — no suffix re-added."""
    p = tmp_path / "books.json"
    write_json_list(p, [{"book_name": "甲"}, {"book_name": "乙"}, {"book_name": "丙"}])

    write_json_list(p, [{"book_name": "甲"}])

    assert json.loads(p.read_text("utf-8")) == [{"book_name": "甲"}]


def test_write_second_append_detected_by_expected_mismatch(tmp_path: Path) -> None:
    """A second concurrent append changes the on-disk list; a writer using the
    stale snapshot is rejected via ``expected``."""
    p = tmp_path / "books.json"
    snapshot = [{"book_name": "甲"}, {"book_name": "乙"}]
    write_json_list(p, snapshot)

    # Another process appends a third record while we were preparing.
    p.write_text(
        json.dumps([*snapshot, {"book_name": "丙"}], ensure_ascii=False), "utf-8"
    )

    with pytest.raises(LedgerError, match="stale snapshot"):
        write_json_list(p, snapshot, expected=snapshot)

    # On-disk list (the concurrent append) is preserved.
    assert [r["book_name"] for r in json.loads(p.read_text("utf-8"))] == [
        "甲",
        "乙",
        "丙",
    ]


def test_write_expected_match_succeeds_under_no_change(tmp_path: Path) -> None:
    p = tmp_path / "books.json"
    snap = [{"book_name": "甲"}]
    write_json_list(p, snap)

    write_json_list(p, [{"book_name": "乙"}], expected=snap)

    assert json.loads(p.read_text("utf-8")) == [{"book_name": "乙"}]


def test_write_expected_mismatch_on_unrelated_edit(tmp_path: Path) -> None:
    p = tmp_path / "books.json"
    write_json_list(p, [{"book_name": "甲"}])
    # On-disk edited to a different value than our expected snapshot.
    p.write_text(json.dumps([{"book_name": "Z"}], ensure_ascii=False), "utf-8")

    with pytest.raises(LedgerError, match="stale snapshot"):
        write_json_list(p, [{"book_name": "乙"}], expected=[{"book_name": "甲"}])

    assert json.loads(p.read_text("utf-8")) == [{"book_name": "Z"}]


# --- lock file hygiene ---------------------------------------------------


def test_write_leaves_lock_file(tmp_path: Path) -> None:
    """An advisory .lock file is created but is not a ledger artifact."""
    p = tmp_path / "books.json"
    write_json_list(p, [{"a": 1}])

    lock = p.with_name("books.json.lock")
    assert lock.exists()
    # Lock file is owner-only and does not contain ledger data.
    assert (stat.S_IMODE(os.stat(lock).st_mode) & 0o077) == 0
    assert json.loads(p.read_text("utf-8")) == [{"a": 1}]
