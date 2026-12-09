from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from update_scheduled_status import capture_rows, reconcile, video_updates

NOTE_ID = "23456789abcdef0123456789"


def capture(*notes: dict, observed: str = "2026-12-03T16:00:00+08:00") -> dict:
    return {"source": "xiaohongshu-creator", "observed_at": observed, "items": list(notes)}


def note(**extra: object) -> dict:
    return {
        "note_id": NOTE_ID,
        "title": "示例图文",
        "kind": "image",
        "status": "published",
        "published_at": "2026-12-03T02:00:00Z",
        **extra,
    }


def test_expired_schedule_without_platform_evidence_unchanged() -> None:
    original = [{"title": "示例图文", "date": "2026-12-02", "status": "定时10:00"}]
    assert reconcile(original, capture()) == (original, [])


def test_legacy_title_date_and_note_id() -> None:
    original = [{"title": "示例图文", "date": "2026-12-03", "status": "定时10:00"}]
    result, changes = reconcile(original, capture(note()))
    assert result[0]["note_id"] == NOTE_ID
    assert result[0]["status"] == "已公开"
    assert result[0]["note_url"].endswith(NOTE_ID)
    assert changes[0]["status"] == "已公开"
    assert original[0]["status"] == "定时10:00"


def test_different_date_and_ambiguous_title_skipped() -> None:
    original = [{"title": "示例图文", "date": "2026-12-02", "status": "已排期"}]
    assert reconcile(original, capture(note())) == (original, [])
    assert reconcile(original, capture(note(note_id="1" * 24), note())) == (original, [])


def test_note_id_can_refresh_after_title_changes() -> None:
    original = [{"title": "旧标题", "note_id": NOTE_ID, "status": "审核中"}]
    result, _ = reconcile(original, capture(note(status="rejected", published_at=None)))
    assert result[0]["status"] == "未通过"
    assert result[0]["title"] == "旧标题"


def test_stale_snapshot_cannot_change_current_status() -> None:
    original = [{"note_id": NOTE_ID, "platform_checked_at": "2026-12-03T20:00:00+08:00"}]
    assert reconcile(original, capture(note())) == (original, [])


def test_video_uses_platform_note_identity(tmp_path: Path) -> None:
    folder = tmp_path / "ep" / "publish"
    folder.mkdir(parents=True)
    (folder / "title.txt").write_text("标题已编辑", encoding="utf-8")
    (folder / "status.md").write_text(f"https://www.xiaohongshu.com/explore/{NOTE_ID}")
    observed, items = capture_rows(capture(note(kind="video")))
    assert video_updates(tmp_path, observed, items)[0][1]["note_id"] == NOTE_ID
