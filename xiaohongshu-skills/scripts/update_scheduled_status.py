"""Reconcile the book ledger with a captured Xiaohongshu creator snapshot."""

from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from ledger import LedgerError, read_json_list, write_json_list
from paths import PUBLISHED_BOOKS_FILE

SHANGHAI = ZoneInfo("Asia/Shanghai")
STATUSES = {"scheduled": "已排期", "review": "审核中", "published": "已公开", "rejected": "未通过"}
NOTE_ID = re.compile(r"[0-9a-f]{24}")


def parse_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.utcoffset() is None:
        raise ValueError(f"时间需带时区：{value}")
    return parsed.astimezone(SHANGHAI)


def capture_rows(snapshot: dict) -> tuple[str, list[dict]]:
    if not isinstance(snapshot, dict) or snapshot.get("source") != "xiaohongshu-creator":
        raise ValueError("快照需来自小红书创作者后台")
    observed = parse_time(snapshot["observed_at"]).isoformat()
    notes = snapshot["items"]
    if not isinstance(notes, list):
        raise ValueError("快照的 items 需为列表")
    seen = set()
    for note in notes:
        identifier = note["note_id"]
        if not NOTE_ID.fullmatch(identifier) or identifier in seen:
            raise ValueError(f"笔记 ID 无效或重复：{identifier}")
        seen.add(identifier)
        if note["status"] not in STATUSES or note["kind"] not in {"image", "video"}:
            raise ValueError(f"快照中的平台状态或类型无效：{identifier}")
        if note.get("published_at"):
            parse_time(note["published_at"])
        if note.get("scheduled_at"):
            parse_time(note["scheduled_at"])
    return observed, notes


def match_notes(records: list[dict], platform: list[dict]) -> list[tuple[int, dict]]:
    by_id = {note["note_id"]: note for note in platform if note["kind"] == "image"}
    by_title: dict[str, list[dict]] = {}
    title_count: dict[str, int] = {}
    for note in by_id.values():
        by_title.setdefault(note["title"], []).append(note)
    for record in records:
        title = record.get("title", "")
        title_count[title] = title_count.get(title, 0) + 1
    matches = []
    for index, record in enumerate(records):
        if record.get("note_id"):
            note = by_id.get(record["note_id"])
        else:
            title = record.get("title", "")
            candidates = by_title.get(title, [])
            note = candidates[0] if title_count.get(title) == 1 and len(candidates) == 1 else None
            # Older records have no note ID. Require both the exact title and local date.
            if note:
                platform_time = note.get("published_at") or note.get("scheduled_at")
                platform_date = (
                    parse_time(platform_time).date().isoformat() if platform_time
                    else note.get("display_time", "")[:10]
                )
                if record.get("date") != platform_date:
                    note = None
        if note:
            matches.append((index, note))
    return matches


def reconcile(records: list[dict], snapshot: dict) -> tuple[list[dict], list[dict]]:
    observed, platform = capture_rows(snapshot)
    updated = [record.copy() for record in records]
    changes = []
    for index, note in match_notes(records, platform):
        original = records[index]
        if original.get("platform_checked_at") and parse_time(
            original["platform_checked_at"]
        ) >= parse_time(observed):
            continue
        identifier = note["note_id"]
        status = STATUSES[note["status"]]
        updated[index].update(
            status=status, note_id=identifier, platform_checked_at=observed,
            note_url=f"https://www.xiaohongshu.com/explore/{identifier}",
        )
        for field in ("published_at", "scheduled_at"):
            if note.get(field):
                updated[index][field] = note[field]
        changes.append({"note_id": identifier, "title": note["title"], "status": status})
    return updated, changes


def video_updates(root: Path, observed: str, notes: list[dict]) -> list[tuple[Path, dict]]:
    updates = []
    for title_file in sorted(root.glob("*/publish/title.txt")):
        folder = title_file.parent
        record_file = folder / "platform.json"
        history_file = folder / "status.md"
        if not history_file.is_file():
            continue
        title = title_file.read_text(encoding="utf-8").strip()
        history = history_file.read_text(encoding="utf-8")
        prior = json.loads(record_file.read_text(encoding="utf-8")) if record_file.exists() else {}
        if prior.get("platform_checked_at") and (
            parse_time(prior["platform_checked_at"]) >= parse_time(observed)
        ):
            continue
        link = re.search(r"(?:explore/|noteId=)([0-9a-f]{24})", history)
        identifier = prior.get("note_id") or (link[1] if link else None)
        local_date = re.search(r"\d{4}-\d{2}-\d{2}", history)
        matches = [
            note for note in notes if note["kind"] == "video" and (
                note["note_id"] == identifier if identifier else
                note["title"] == title and local_date
                and note.get("display_time", "")[:10] == local_date[0]
            )
        ]
        if len(matches) == 1:
            note = matches[0]
            updates.append((record_file, {**note, "status_text": STATUSES[note["status"]],
                "platform_checked_at": observed,
                "note_url": f"https://www.xiaohongshu.com/explore/{note['note_id']}"}))
    return updates


def save_video_status(path: Path, record: dict) -> None:
    with tempfile.NamedTemporaryFile(
        dir=path.parent, delete=False, encoding="utf-8", mode="w"
    ) as stream:
        temp = Path(stream.name)
        try:
            json.dump(record, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, help="创作者后台快照 JSON")
    parser.add_argument("--record-file", type=Path, default=PUBLISHED_BOOKS_FILE)
    parser.add_argument(
        "--episodes", type=Path, help="视频单集目录，更新每集 publish/platform.json"
    )
    lookup = parser.add_mutually_exclusive_group()
    lookup.add_argument("--note-id", help="只查询这个笔记 ID")
    lookup.add_argument("--title", help="只查询这个完整标题")
    parser.add_argument("--dry-run", action="store_true", help="只列出待回填的变更")
    args = parser.parse_args()
    if not args.snapshot:
        print("需提供创作者后台快照。定时时间经过不会改变本地状态。")
        return 0
    try:
        snapshot = json.loads(args.snapshot.read_text(encoding="utf-8"))
        observed, notes = capture_rows(snapshot)
        if args.note_id or args.title:
            matches = [note for note in notes if (
                note["note_id"] == args.note_id if args.note_id else note["title"] == args.title
            )]
            result = {"matches": matches, "platform_checked_at": observed}
            print(json.dumps(result, ensure_ascii=False))
            return 0 if len(matches) == 1 else 1
        original = read_json_list(args.record_file)
        updated, changes = reconcile(original, snapshot)
        videos = video_updates(args.episodes, observed, notes) if args.episodes else []
        if changes and not args.dry_run:
            write_json_list(args.record_file, updated, expected=original)
        if not args.dry_run:
            for path, record in videos:
                save_video_status(path, record)
    except (LedgerError, OSError, ValueError, TypeError, KeyError) as error:
        parser.exit(2, f"状态核对失败：{error}\n")
    print(json.dumps({"dry_run": args.dry_run, "changes": changes, "videos": [
        {"path": str(path), "note_id": record["note_id"], "status": record["status_text"]}
        for path, record in videos
    ]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
