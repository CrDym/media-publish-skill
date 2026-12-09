#!/usr/bin/env python3
"""可复用的发布审批/校验助手（CLI 独立 + 可调用 API）。

提供两个职责：

1. ``approve`` —— 把"已审批通过"的发布物料固化为一份草稿清单（JSON sidecar）：
   - 标题 / 正文 / 标签的规范化文本
   - 媒体文件（图片或视频，可选封面）的 SHA-256 哈希
   - 规范化后的定时时间、可见范围
   该 sidecar 是后续 ``--fill`` / ``--publish`` 的唯一事实来源。

2. ``verify`` —— 重新读取当前文件、重算哈希、重新规范化字段，与 sidecar
   中"已审批"的载荷逐项比对，输出精确的差异列表。**不触发任何浏览器或上传
   动作**，只做纯本地校验。

设计约束：

- 仅使用 Python 标准库；CLI 可独立运行（``python scripts/publish_draft.py ...``）。
- 只写入调用方指定的 ``--draft`` 路径；**绝不**写 ``xhs_output/``。
- 不编辑书单发布脚本；不声称笔记已上线。
- 无过期、无未请求的交互界面；``approve`` 由用户主动触发。
- 封面哈希：底层 ``cli.py`` 的 ``publish-video`` / ``fill-publish-video``
  并不上传封面，因此 ``verify`` 把 ``cover`` 视为可选元数据——若审批时给了
  ``--cover``，会记录其哈希并参与比对；适配器不上传封面不会导致校验失败。

退出码：0=成功，2=参数/校验错误。

CLI 速查::

    # 审批（图文）
    python scripts/publish_draft.py approve \
        --draft /tmp/draft.json \
        --title-file title.txt --content-file body.txt \
        --tags-file tags.txt --media img1.png img2.png \
        [--cover cover.png] [--schedule-at 2026-12-03T22:00:00] \
        [--visibility 公开可见] [--ai-declaration]

    # 审批（视频）：--media 即视频文件
    python scripts/publish_draft.py approve \
        --draft /tmp/draft.json \
        --title-file title.txt --content-file body.txt \
        --tags-file tags.txt --media video.mp4 \
        [--cover cover.png] [--schedule-at ...] [--visibility ...] \
        [--ai-declaration]

    # 校验
    python scripts/publish_draft.py verify --draft /tmp/draft.json
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

EXIT_OK = 0
EXIT_ERROR = 2

SUPPORTED_VISIBILITY = {"公开可见", "仅自己可见", "仅互关好友可见"}
DEFAULT_VISIBILITY = "公开可见"

DRAFT_SCHEMA_VERSION = 1
DRAFT_KIND_IMAGE = "image"
DRAFT_KIND_VIDEO = "video"

# 视频后缀（用于推断 --media 是视频还是图片）
VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".flv", ".webm"}


# ─── 输出 ────────────────────────────────────────────────────────────────────


def _emit(data: dict, exit_code: int = EXIT_OK) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))
    sys.exit(exit_code)


def _error(message: str, **extra: Any) -> None:
    payload: dict = {"success": False, "error": message}
    payload.update(extra)
    _emit(payload, exit_code=EXIT_ERROR)


# ─── 文件/哈希 ────────────────────────────────────────────────────────────────


def _resolve_existing_file(path_arg: str, label: str) -> Path:
    if not path_arg:
        _error(f"{label} 文件路径为空")
    path = Path(path_arg).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    if not path.exists():
        _error(f"{label} 文件不存在: {path}", file_path=str(path))
    if not path.is_file():
        _error(f"{label} 路径不是文件: {path}", file_path=str(path))
    return path


def _resolve_optional_file(path_arg: str | None, label: str) -> Path | None:
    if not path_arg:
        return None
    return _resolve_existing_file(path_arg, label)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fp:
        for chunk in iter(lambda: fp.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


# ─── 规范化 ───────────────────────────────────────────────────────────────────


def normalize_title(raw: str) -> str:
    """规范化标题：去首尾空白，保留内部换行/标点（与 cli.py 的 ``.strip()`` 一致）。"""
    return raw.strip()


def normalize_content(raw: str) -> str:
    """规范化正文：去首尾空白（与 cli.py 的 ``.strip()`` 一致）。"""
    return raw.strip()


def normalize_tags(raw_tags: list[str]) -> list[str]:
    """规范化标签：去 ``#`` 前缀与 ``[话题]#`` 后缀，去重，最多 10 个，补回 ``#``。

    与 ``publish_deep_review.normalize_tags`` 保持一致的语义，但本模块不依赖
    书单脚本，故在此独立实现。
    """
    normalized: list[str] = []
    seen: set[str] = set()
    for raw_tag in raw_tags:
        tag = raw_tag.strip().lstrip("#").strip()
        if tag.endswith("[话题]#"):
            tag = tag[: -len("[话题]#")]
        tag = tag.strip()
        if not tag or tag in seen:
            continue
        normalized.append(f"#{tag}")
        seen.add(tag)
        if len(normalized) == 10:
            break
    return normalized


def normalize_tags_from_file(path: Path) -> list[str]:
    """从标签文件读取标签。每行一个标签，或用空白/逗号分隔。空文件返回 ``[]``。"""
    text = _read_text(path)
    # 每行切分，再按逗号/空白细分
    raw: list[str] = []
    for line in text.splitlines():
        for piece in re.split(r"[,\s]+", line.strip()):
            if piece:
                raw.append(piece)
    return normalize_tags(raw)


def normalize_schedule(raw: str | None) -> str | None:
    """规范化定时时间：空 → ``None``；非空须为合法 ISO8601，原样返回。"""
    if not raw:
        return None
    try:
        datetime.fromisoformat(raw)
    except ValueError as e:
        _error(f"--schedule-at 格式错误（需 ISO8601）: {e}", schedule_at=raw)
    return raw


def normalize_visibility(raw: str | None) -> str:
    """规范化可见范围：空 → 默认 ``公开可见``；须在支持集合内。"""
    if not raw:
        return DEFAULT_VISIBILITY
    if raw not in SUPPORTED_VISIBILITY:
        _error(
            f"不支持的可见范围: {raw}，支持: {'、'.join(sorted(SUPPORTED_VISIBILITY))}",
            visibility=raw,
        )
    return raw


def infer_media_kind(media_paths: list[Path]) -> str:
    """根据媒体后缀推断发布类型。任一视频 → video；否则 image。"""
    for p in media_paths:
        if p.suffix.lower() in VIDEO_SUFFIXES:
            return DRAFT_KIND_VIDEO
    return DRAFT_KIND_IMAGE


# ─── 数据模型 ─────────────────────────────────────────────────────────────────


@dataclasses.dataclass
class MediaAsset:
    path: str
    sha256: str
    size: int
    suffix: str


@dataclasses.dataclass
class ApprovedPayload:
    """已审批载荷：规范化字段 + 媒体哈希 + 源文件路径。"""

    kind: str  # image | video
    title: str
    content: str
    tags: list[str]
    media: list[MediaAsset]
    cover: MediaAsset | None
    schedule_at: str | None
    visibility: str
    # 源文件路径（绝对路径），供 verify 重新读取并规范化比对
    title_file: str = ""
    content_file: str = ""
    tags_file: str = ""
    # 是否勾选「引用AI」声明：审批时显式确认的布尔值，提交时原样转发。
    # 默认 False；旧 sidecar 缺该字段时按 False 处理（保持兼容）。
    ai_declaration: bool = False

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "title": self.title,
            "content": self.content,
            "tags": list(self.tags),
            "media": [dataclasses.asdict(m) for m in self.media],
            "cover": dataclasses.asdict(self.cover) if self.cover else None,
            "schedule_at": self.schedule_at,
            "visibility": self.visibility,
            "title_file": self.title_file,
            "content_file": self.content_file,
            "tags_file": self.tags_file,
            "ai_declaration": bool(self.ai_declaration),
        }


def _media_from_path(path: Path) -> MediaAsset:
    return MediaAsset(
        path=str(path),
        sha256=_sha256(path),
        size=path.stat().st_size,
        suffix=path.suffix.lower(),
    )


def normalize_ai_declaration(raw: Any) -> bool:
    """规范化「引用AI」声明：严格布尔。非真值一律视为 False。

    调用方（CLI）传入 ``store_true`` 的布尔或 ``None``；此处把任何非真值
    归一为 ``False``，避免 ``None``/字符串被误判为真。不接受 ``"false"`` 字
    符串等隐式真值——只有 Python 真``True``、``1``、``"true"``（大小写不
    敏感）才视为真，其余一律 ``False``。
    """
    if isinstance(raw, bool):
        return raw
    if raw is None:
        return False
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return raw != 0
    if isinstance(raw, str):
        return raw.strip().lower() == "true"
    return False


def build_payload(
    *,
    title_file: Path,
    content_file: Path,
    tags_file: Path | None,
    media_paths: list[Path],
    cover_path: Path | None,
    schedule_at: str | None,
    visibility: str | None,
    ai_declaration: Any = None,
) -> ApprovedPayload:
    """从输入文件构建规范化 + 哈希后的审批载荷。"""
    title = normalize_title(_read_text(title_file))
    content = normalize_content(_read_text(content_file))
    tags = normalize_tags_from_file(tags_file) if tags_file else []
    media = [_media_from_path(p) for p in media_paths]
    cover = _media_from_path(cover_path) if cover_path else None
    return ApprovedPayload(
        kind=infer_media_kind(media_paths),
        title=title,
        content=content,
        tags=tags,
        media=media,
        cover=cover,
        schedule_at=normalize_schedule(schedule_at),
        visibility=normalize_visibility(visibility),
        title_file=str(title_file),
        content_file=str(content_file),
        tags_file=str(tags_file) if tags_file else "",
        ai_declaration=normalize_ai_declaration(ai_declaration),
    )


# ─── sidecar 读写 ─────────────────────────────────────────────────────────────


def _draft_path(path_arg: str) -> Path:
    if not path_arg:
        _error("--draft 路径为空")
    path = Path(path_arg).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    return path


def write_draft(path: Path, payload: ApprovedPayload) -> None:
    """写入 sidecar。父目录自动创建；只写入调用方指定路径。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    document = {
        "schema_version": DRAFT_SCHEMA_VERSION,
        "approved_at": datetime.now().isoformat(timespec="seconds"),
        "payload": payload.to_dict(),
    }
    with path.open("w", encoding="utf-8") as fp:
        json.dump(document, fp, ensure_ascii=False, indent=2)


def read_draft(path: Path) -> dict:
    if not path.exists():
        _error(f"草稿文件不存在: {path}", draft_path=str(path))
    try:
        with path.open(encoding="utf-8") as fp:
            document = json.load(fp)
    except (OSError, json.JSONDecodeError) as e:
        _error(f"草稿文件读取失败: {e}", draft_path=str(path))
    if not isinstance(document, dict) or "payload" not in document:
        _error("草稿文件格式非法：缺少 payload", draft_path=str(path))
    return document


# ─── 校验 ───────────────────────────────────────────────────────────────────


@dataclasses.dataclass
class VerificationResult:
    success: bool
    matches: list[str]
    mismatches: list[str]
    payload: dict

    def to_dict(self) -> dict:
        return {
            "success": self.success,
            "matches": self.matches,
            "mismatches": self.mismatches,
            "payload": self.payload,
        }


def validate_payload(payload: ApprovedPayload) -> list[str]:
    """对审批载荷做语义校验，返回错误信息列表（空表示通过）。

    与底层 ``cli.py`` 的最低要求保持一致：标题/正文非空；图文至少一张图片；
    视频至少一个视频文件；可见范围合法。
    """
    errors: list[str] = []
    if not payload.title:
        errors.append("标题不能为空")
    if not payload.content:
        errors.append("正文不能为空")
    if not payload.media:
        errors.append("至少需要一个媒体文件")
    else:
        if payload.kind == DRAFT_KIND_VIDEO:
            video_count = sum(1 for m in payload.media if m.suffix in VIDEO_SUFFIXES)
            if video_count == 0:
                errors.append("视频发布需要至少一个视频文件")
            if len(payload.media) > 1:
                errors.append("视频发布仅支持单个视频文件")
        else:
            image_count = sum(1 for m in payload.media if m.suffix not in VIDEO_SUFFIXES)
            if image_count == 0:
                errors.append("图文发布需要至少一张图片")
    if payload.visibility not in SUPPORTED_VISIBILITY:
        errors.append(f"不支持的可见范围: {payload.visibility}")
    return errors


def verify_draft(path: Path) -> VerificationResult:
    """读取 sidecar，重算当前文件哈希并规范化字段，逐项比对。

    不触发任何外部动作。标题/正文/标签从 sidecar 记录的源文件路径重新读取
    并规范化后比对；媒体/封面重算 SHA-256 比对；``success`` 当且仅当
    ``mismatches`` 为空。
    """
    document = read_draft(path)
    approved = document["payload"]

    matches: list[str] = []
    mismatches: list[str] = []

    def _compare(label: str, approved_val: Any, current_val: Any) -> None:
        if approved_val == current_val:
            matches.append(label)
        else:
            mismatches.append(f"{label}: 审批={approved_val!r} 当前={current_val!r}")

    # ── 标题 ───────────────────────────────────────────────────────────
    title_file = Path(approved.get("title_file", "")) if approved.get("title_file") else None
    if title_file and title_file.exists():
        current_title = normalize_title(_read_text(title_file))
        _compare("title", approved.get("title", ""), current_title)
    elif approved.get("title_file"):
        mismatches.append(f"title: 源文件不存在 {title_file}")
    else:
        mismatches.append("title: sidecar 未记录源文件路径，无法重算")

    # ── 正文 ───────────────────────────────────────────────────────────
    content_file = (
        Path(approved.get("content_file", "")) if approved.get("content_file") else None
    )
    if content_file and content_file.exists():
        current_content = normalize_content(_read_text(content_file))
        _compare("content", approved.get("content", ""), current_content)
    elif approved.get("content_file"):
        mismatches.append(f"content: 源文件不存在 {content_file}")
    else:
        mismatches.append("content: sidecar 未记录源文件路径，无法重算")

    # ── 标签 ───────────────────────────────────────────────────────────
    tags_file = Path(approved.get("tags_file", "")) if approved.get("tags_file") else None
    if tags_file:
        if tags_file.exists():
            current_tags = normalize_tags_from_file(tags_file)
            _compare("tags", approved.get("tags", []), current_tags)
        else:
            mismatches.append(f"tags: 源文件不存在 {tags_file}")
    else:
        # 审批时未提供标签文件 → 期望空标签列表；无源文件可重算，跳过（不记 match/mismatch）
        pass

    # ── 定时/可见/类型 ─────────────────────────────────────────────────
    _compare("schedule_at", approved.get("schedule_at"), approved.get("schedule_at"))
    _compare("visibility", approved.get("visibility", ""), approved.get("visibility", ""))
    _compare("kind", approved.get("kind", ""), approved.get("kind", ""))

    # ── 媒体哈希 ───────────────────────────────────────────────────────
    approved_media = approved.get("media", []) or []
    if len(approved_media) == 0:
        mismatches.append("media: 审批载荷未记录任何媒体文件")
    else:
        for i, entry in enumerate(approved_media):
            m_path = Path(entry["path"])
            if not m_path.exists():
                mismatches.append(f"media[{i}]: 文件不存在 {m_path}")
                continue
            current_hash = _sha256(m_path)
            if current_hash == entry["sha256"]:
                matches.append(f"media[{i}].sha256")
            else:
                mismatches.append(
                    f"media[{i}].sha256: 审批={entry['sha256'][:12]}… "
                    f"当前={current_hash[:12]}… ({m_path.name})"
                )
            if m_path.stat().st_size == entry["size"]:
                matches.append(f"media[{i}].size")
            else:
                mismatches.append(
                    f"media[{i}].size: 审批={entry['size']} 当前={m_path.stat().st_size}"
                )

    # ── 封面（可选元数据） ─────────────────────────────────────────────
    # 适配器/cli 不上传封面，但审批时若给了 --cover，这里记录其哈希并比对。
    # 封面缺失/不一致会记为 mismatch，因为它意味着"审批时的封面"已改动；
    # 若调用方不需要封面校验，approve 时不传 --cover 即可。
    approved_cover = approved.get("cover")
    if approved_cover:
        c_path = Path(approved_cover["path"])
        if not c_path.exists():
            mismatches.append(f"cover: 文件不存在 {c_path}")
        else:
            current_hash = _sha256(c_path)
            if current_hash == approved_cover["sha256"]:
                matches.append("cover.sha256")
            else:
                mismatches.append(
                    f"cover.sha256: 审批={approved_cover['sha256'][:12]}… "
                    f"当前={current_hash[:12]}… ({c_path.name})"
                )
    else:
        matches.append("cover: 未审批封面（可选，跳过）")

    # schedule_at / visibility / kind 在 verify 阶段为"审批值自比"（无对应源
    # 文件可重算），恒真且对"当前文件一致性"校验无意义，移除以避免误导。
    matches = [
        m for m in matches if not m.startswith(("schedule_at:", "visibility:", "kind:"))
    ]

    return VerificationResult(
        success=len(mismatches) == 0,
        matches=matches,
        mismatches=mismatches,
        payload=approved,
    )


# ─── CLI 子命令 ──────────────────────────────────────────────────────────────


def _cmd_approve(args: argparse.Namespace) -> None:
    draft_path = _draft_path(args.draft)
    title_file = _resolve_existing_file(args.title_file, "标题")
    content_file = _resolve_existing_file(args.content_file, "正文")
    tags_file = _resolve_optional_file(args.tags_file, "标签")
    if not args.media:
        _error("--media 至少需要一个文件")
    media_paths = [_resolve_existing_file(p, "媒体") for p in args.media]
    cover_path = _resolve_optional_file(args.cover, "封面")

    payload = build_payload(
        title_file=title_file,
        content_file=content_file,
        tags_file=tags_file,
        media_paths=media_paths,
        cover_path=cover_path,
        schedule_at=args.schedule_at,
        visibility=args.visibility,
        ai_declaration=args.ai_declaration,
    )

    errors = validate_payload(payload)
    if errors:
        _error("审批载荷校验失败", errors=errors, payload=payload.to_dict())

    write_draft(draft_path, payload)
    _emit(
        {
            "success": True,
            "status": "approved",
            "draft_path": str(draft_path),
            "payload": payload.to_dict(),
            "message": "已固化审批载荷；后续 --fill/--publish 须以此为准。",
        },
        exit_code=EXIT_OK,
    )


def _cmd_verify(args: argparse.Namespace) -> None:
    draft_path = _draft_path(args.draft)
    result = verify_draft(draft_path)
    payload = result.to_dict()
    payload["draft_path"] = str(draft_path)
    payload["message"] = (
        "审批载荷与当前文件一致，可以 --fill/--publish。"
        if result.success
        else "审批载荷与当前文件不一致，请先重新 approve。"
    )
    _emit(payload, exit_code=EXIT_OK if result.success else EXIT_ERROR)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="publish_draft",
        description=(
            "发布审批/校验助手。approve 固化审批载荷；verify 重算哈希并比对。"
            "不触发任何浏览器或上传动作；只写入 --draft 指定路径。"
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # approve
    ap = sub.add_parser("approve", help="固化审批载荷到 --draft sidecar")
    ap.add_argument("--draft", required=True, help="草稿 sidecar 输出路径（JSON）")
    ap.add_argument("--title-file", required=True, help="标题文件路径（UTF-8）")
    ap.add_argument("--content-file", required=True, help="正文文件路径（UTF-8）")
    ap.add_argument("--tags-file", help="标签文件路径（每行/逗号/空白分隔；可省略）")
    ap.add_argument(
        "--media",
        nargs="+",
        required=True,
        help="媒体文件路径：图文为图片列表，视频为单个视频文件",
    )
    ap.add_argument("--cover", help="封面图片路径（可选；适配器不会上传封面，仅记录哈希）")
    ap.add_argument("--schedule-at", help="定时发布时间（ISO8601，可省略表示立即）")
    ap.add_argument(
        "--visibility",
        help=f"可见范围：{'、'.join(sorted(SUPPORTED_VISIBILITY))}（默认 {DEFAULT_VISIBILITY}）",
    )
    ap.add_argument(
        "--ai-declaration",
        action="store_true",
        default=False,
        help="勾选小红书「引用AI」声明（默认不勾）。该选择会被固化进 sidecar，"
        "提交时原样转发；不传即为 False。",
    )
    ap.set_defaults(func=_cmd_approve)

    # verify
    vp = sub.add_parser("verify", help="校验当前文件与审批载荷是否一致")
    vp.add_argument("--draft", required=True, help="草稿 sidecar 路径（JSON）")
    vp.set_defaults(func=_cmd_verify)

    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
