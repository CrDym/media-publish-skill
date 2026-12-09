"""48 小时复盘：读取已采集指标并与发布记录对账。

本模块只做读取与对账，不发起任何浏览器或远程调用。父会话负责从创作者后台
采集指标快照（metrics JSON）和平台派生的发布清单（manifest JSON），并使用
本模块导出的 schema；本 CLI 按 note_id 关联两者，输出 48 小时复盘报告。

输入契约
--------
1. metrics JSON（必填，``--metrics``）
   ``{"items":[{"note_id","observed_at", <flat normalized fields>}]}``，或更严格
   的超集。指标字段平铺在每条 item 上。

2. manifest JSON（可选，``--manifest``）
   父会话提供的平台派生发布清单：
   ``{"items":[{"note_id","title","kind","published_at", ...}]}``，
   ``published_at`` 为带时区的 ISO datetime，同一时间戳的看板只采集一次。

指标字段
--------
- 图文（kind=image）：impressions、cover_ctr、saves
- 视频（kind=video）：exits_2s（2 秒退出率，0-1）、avg_watch_seconds、completion_rate

百分比字段（cover_ctr、completion_rate、exits_2s）保留缺失值，绝不强制为 0。

比较窗口
--------
默认在 ``[48h, 54h]`` 区间内选择最接近 48h 的可用观测点，避免直接使用
历史累计数据。``--window-min-hours``/``--window-max-hours`` 可调整。

输出
----
Markdown（默认）或 JSON（``--json``）。可写持久记录（``--records``）按
note_id 累积；未提供时只输出只读报告，不落盘。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, os.path.dirname(__file__))

# 公开 schema：供父会话在采集前对齐。父会话必须严格按此 schema 产出 metrics。
METRICS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["items"],
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["note_id", "observed_at"],
                "properties": {
                    "note_id": {"type": "string"},
                    "observed_at": {
                        "type": "string",
                        "description": "ISO 8601 带时区的时间戳，指标采集时刻",
                    },
                    # 图文指标
                    "impressions": {"type": ["integer", "null"]},
                    "cover_ctr": {"type": ["number", "null"], "description": "封面点击率，0-1"},
                    "saves": {"type": ["integer", "null"]},
                    # 视频指标
                    "exits_2s": {
                        "type": ["number", "null"],
                        "description": "2 秒退出率，0-1（百分比单位，平台展示为百分比）",
                    },
                    "avg_watch_seconds": {"type": ["number", "null"]},
                    "completion_rate": {"type": ["number", "null"], "description": "0-1"},
                    # 允许的额外平铺字段（透传，不校验）
                },
                "additionalProperties": True,
            },
        }
    },
    "additionalProperties": True,
}

# 父会话提供的发布清单 schema。
MANIFEST_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["items"],
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["note_id", "kind", "published_at"],
                "properties": {
                    "note_id": {"type": "string"},
                    "title": {"type": "string"},
                    "kind": {"type": "string", "enum": ["image", "video"]},
                    "published_at": {
                        "type": "string",
                        "description": "ISO 8601 带时区的发布时间",
                    },
                },
                "additionalProperties": True,
            },
        }
    },
    "additionalProperties": True,
}

IMAGE_METRICS: tuple[str, ...] = ("impressions", "cover_ctr", "saves")
VIDEO_METRICS: tuple[str, ...] = ("exits_2s", "avg_watch_seconds", "completion_rate")
PERCENT_FIELDS: frozenset[str] = frozenset({"cover_ctr", "completion_rate", "exits_2s"})

DEFAULT_WINDOW_MIN_HOURS = 48
DEFAULT_WINDOW_MAX_HOURS = 54

STATUS_DUE = "due"  # 已到 48h 但尚无落在窗口内的观测
STATUS_MISSING = "missing"  # 未采集到任何指标（采样缺失）
STATUS_OBSERVED = "observed"  # 窗口内有可用观测


@dataclass(frozen=True)
class MetricPoint:
    """一条指标观测。"""

    note_id: str
    observed_at: datetime
    fields: dict[str, Any] = field(default_factory=dict)

    @property
    def is_image(self) -> bool:
        return self.fields.get("kind") == "image"

    @property
    def is_video(self) -> bool:
        return self.fields.get("kind") == "video"


@dataclass(frozen=True)
class Publication:
    """来自父会话 manifest 的一条发布记录。"""

    note_id: str
    kind: str  # 'image' | 'video'
    published_at: datetime
    title: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class ReviewRow:
    """复盘报告中的一行。"""

    note_id: str
    title: str
    kind: str | None
    published_at: str | None
    observed_at: str | None
    age_hours: float | None
    status: str  # due | missing | observed
    in_window: bool
    metrics: dict[str, Any]
    notes: str = ""


# ---------------------------------------------------------------------------
# 解析辅助
# ---------------------------------------------------------------------------


def _parse_dt(value: Any, field_name: str) -> datetime:
    """解析 ISO 8601 时间戳，要求带时区。"""
    if not isinstance(value, str) or not value:
        raise ValueError(f"{field_name} 必须是非空 ISO 8601 字符串")
    # datetime.fromisoformat 支持 +HH:MM，3.11 起支持 'Z'
    text = value.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"{field_name} 不是合法 ISO 8601: {value!r}") from exc
    if dt.tzinfo is None:
        raise ValueError(f"{field_name} 必须带时区: {value!r}")
    return dt


def load_json(path: Path) -> Any:
    if not path.exists():
        raise FileNotFoundError(f"文件不存在: {path}")
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def parse_metrics(data: Any) -> dict[str, list[MetricPoint]]:
    """解析 metrics JSON，按 note_id 聚合为按时间排序的观测列表。"""
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise ValueError("metrics JSON 必须为 {items:[...]} 结构")
    bucket: dict[str, list[MetricPoint]] = {}
    for raw in data["items"]:
        if not isinstance(raw, dict):
            continue
        note_id = raw.get("note_id")
        if not isinstance(note_id, str) or not note_id:
            continue
        observed_at = _parse_dt(raw.get("observed_at"), "observed_at")
        # 平铺字段：剔除键名键后全部透传，保留缺失
        fields = {k: v for k, v in raw.items() if k not in {"note_id", "observed_at"}}
        bucket.setdefault(note_id, []).append(
            MetricPoint(note_id=note_id, observed_at=observed_at, fields=fields)
        )
    for points in bucket.values():
        points.sort(key=lambda p: p.observed_at)
    return bucket


def parse_manifest(data: Any) -> dict[str, Publication]:
    """解析 manifest JSON，返回 note_id -> Publication。"""
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise ValueError("manifest JSON 必须为 {items:[...]} 结构")
    out: dict[str, Publication] = {}
    for raw in data["items"]:
        if not isinstance(raw, dict):
            continue
        note_id = raw.get("note_id")
        if not isinstance(note_id, str) or not note_id:
            continue
        kind = raw.get("kind")
        if kind not in {"image", "video"}:
            raise ValueError(f"manifest item kind 必须为 image/video: {note_id!r} got {kind!r}")
        published_at = _parse_dt(raw.get("published_at"), "published_at")
        title = str(raw.get("title") or "")
        extra = {
            k: v for k, v in raw.items() if k not in {"note_id", "kind", "published_at", "title"}
        }
        out[note_id] = Publication(
            note_id=note_id, kind=kind, published_at=published_at, title=title, extra=extra
        )
    return out


# ---------------------------------------------------------------------------
# 窗口选择
# ---------------------------------------------------------------------------


def select_window_point(
    points: list[MetricPoint],
    published_at: datetime,
    *,
    min_hours: float = DEFAULT_WINDOW_MIN_HOURS,
    max_hours: float = DEFAULT_WINDOW_MAX_HOURS,
    now: datetime | None = None,
) -> MetricPoint | None:
    """在 [min_hours, max_hours] 区间内选择最接近 min_hours 的观测点。

    返回 None 表示没有落在窗口内的观测（可能 due 或 missing，由调用方结合
    是否存在任意观测来区分）。
    """
    if not points:
        return None
    window_start = published_at + timedelta(hours=min_hours)
    window_end = published_at + timedelta(hours=max_hours)
    # 若尚未到达窗口起点，则视为 due，无可用点
    ref_now = now or datetime.now(tz=window_start.tzinfo or UTC)
    if ref_now < window_start:
        return None
    in_window = [p for p in points if window_start <= p.observed_at <= window_end]
    if not in_window:
        return None
    # 选择最接近 min_hours（即窗口起点）的观测
    in_window.sort(key=lambda p: abs(p.observed_at - window_start))
    return in_window[0]


def select_metrics_for_kind(point: MetricPoint, kind: str) -> dict[str, Any]:
    """按 kind 抽取相关指标字段，保留缺失（None）。"""
    fields = IMAGE_METRICS if kind == "image" else VIDEO_METRICS
    out: dict[str, Any] = {}
    for name in fields:
        if name in point.fields:
            out[name] = point.fields[name]
        else:
            out[name] = None  # 显式保留缺失，不强制为 0
    return out


# ---------------------------------------------------------------------------
# 对账
# ---------------------------------------------------------------------------


def reconcile(
    metrics: dict[str, list[MetricPoint]],
    manifest: dict[str, Publication],
    *,
    min_hours: float = DEFAULT_WINDOW_MIN_HOURS,
    max_hours: float = DEFAULT_WINDOW_MAX_HOURS,
    now: datetime | None = None,
) -> list[ReviewRow]:
    """对账，返回每条 manifest 发布对应的复盘行。"""
    ref_now = now or datetime.now(tz=UTC)
    rows: list[ReviewRow] = []
    for note_id, pub in manifest.items():
        points = metrics.get(note_id, [])
        point = select_window_point(
            points, pub.published_at, min_hours=min_hours, max_hours=max_hours, now=ref_now
        )
        window_start = pub.published_at + timedelta(hours=min_hours)
        window_end = pub.published_at + timedelta(hours=max_hours)
        age_hours = (ref_now - pub.published_at).total_seconds() / 3600.0
        in_window_any = any(window_start <= p.observed_at <= window_end for p in points)

        if point is not None:
            status = STATUS_OBSERVED
            metrics_fields = select_metrics_for_kind(point, pub.kind)
            observed_at = point.observed_at.isoformat()
            # 全部类型相关指标均为 null：平台未提供指标读数
            if all(v is None for v in metrics_fields.values()):
                notes = "已到窗口且有观测点，但平台无指标读数（所有相关字段为空）"
            else:
                notes = ""
        elif points and not in_window_any:
            # 有观测，但都不在窗口内 → 尚未到窗口或采样错过窗口
            if ref_now < window_start:
                status = STATUS_DUE
                notes = "尚未到达 48h 观测窗口"
            else:
                status = STATUS_DUE
                nearest = min(points, key=lambda p: abs(p.observed_at - window_start))
                gap_h = (nearest.observed_at - window_start).total_seconds() / 3600.0
                direction = "早于" if gap_h < 0 else "晚于"
                notes = (
                    f"采样错过窗口：最近观测 {nearest.observed_at.isoformat()} "
                    f"{direction}窗口起点 {abs(gap_h):.1f}h"
                )
            metrics_fields = {}
            observed_at = None
        else:
            # 完全没有观测
            if ref_now < window_start:
                status = STATUS_DUE
                notes = "尚未到达 48h 观测窗口，且无任何观测"
            else:
                status = STATUS_MISSING
                notes = "采样缺失：未采集到任何指标观测"
            metrics_fields = {}
            observed_at = None

        rows.append(
            ReviewRow(
                note_id=note_id,
                title=pub.title,
                kind=pub.kind,
                published_at=pub.published_at.isoformat(),
                observed_at=observed_at,
                age_hours=round(age_hours, 2),
                status=status,
                in_window=point is not None,
                metrics=metrics_fields,
                notes=notes,
            )
        )
    rows.sort(key=lambda r: (r.published_at or "", r.note_id))
    return rows


# ---------------------------------------------------------------------------
# 持久记录
# ---------------------------------------------------------------------------


def load_records(path: Path) -> dict[str, dict[str, Any]]:
    """读取持久记录（按 note_id 索引）。文件不存在时返回空 dict。"""
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        return {}
    return data


def save_records(path: Path, records: dict[str, dict[str, Any]]) -> None:
    """原子写入持久记录：先写临时文件再替换，避免半写损坏。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(records, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def merge_into_records(
    records: dict[str, dict[str, Any]], rows: list[ReviewRow]
) -> dict[str, dict[str, Any]]:
    """将本次复盘的 observed 行并入持久记录（按 note_id 累积）。

    只合并 status=observed 的行；due/missing 不覆盖已有记录。
    """
    for row in rows:
        if row.status != STATUS_OBSERVED:
            continue
        existing = records.get(row.note_id, {})
        # 保留历史观测列表，按 observed_at 去重
        history: list[dict[str, Any]] = list(existing.get("history", []))
        if row.observed_at and not any(h.get("observed_at") == row.observed_at for h in history):
            history.append(
                {
                    "observed_at": row.observed_at,
                    "metrics": row.metrics,
                }
            )
            history.sort(key=lambda h: h["observed_at"])
        existing.update(
            {
                "note_id": row.note_id,
                "title": row.title,
                "kind": row.kind,
                "published_at": row.published_at,
                "history": history,
                "last_reviewed_at": datetime.now(tz=UTC).isoformat(),
                "last_status": row.status,
            }
        )
        records[row.note_id] = existing
    return records


# ---------------------------------------------------------------------------
# 报告
# ---------------------------------------------------------------------------


def _fmt_pct(v: Any) -> str:
    if v is None:
        return "—"
    if isinstance(v, (int, float)):
        return f"{v * 100:.1f}%"
    return str(v)


def _fmt_num(v: Any) -> str:
    if v is None:
        return "—"
    return str(v)


def render_markdown(rows: list[ReviewRow]) -> str:
    lines: list[str] = []
    lines.append("# 48 小时复盘报告")
    lines.append("")
    counts = {
        STATUS_OBSERVED: sum(1 for r in rows if r.status == STATUS_OBSERVED),
        STATUS_DUE: sum(1 for r in rows if r.status == STATUS_DUE),
        STATUS_MISSING: sum(1 for r in rows if r.status == STATUS_MISSING),
    }
    lines.append(f"- 共 {len(rows)} 条发布")
    lines.append(f"- 已观测: {counts[STATUS_OBSERVED]}")
    lines.append(f"- 待观测(due): {counts[STATUS_DUE]}")
    lines.append(f"- 采样缺失(missing): {counts[STATUS_MISSING]}")
    lines.append("")

    image_rows = [r for r in rows if r.kind == "image" and r.status == STATUS_OBSERVED]
    video_rows = [r for r in rows if r.kind == "video" and r.status == STATUS_OBSERVED]
    other_rows = [r for r in rows if r.status != STATUS_OBSERVED]

    if image_rows:
        lines.append("## 图文笔记")
        lines.append("")
        lines.append("| note_id | 标题 | 发布时间 | 观测时间 | 曝光 | 封面点击率 | 收藏 |")
        lines.append("|---|---|---|---|---:|---:|---:|")
        for r in image_rows:
            m = r.metrics
            lines.append(
                f"| {r.note_id} | {r.title} | {r.published_at} | {r.observed_at} "
                f"| {_fmt_num(m.get('impressions'))} "
                f"| {_fmt_pct(m.get('cover_ctr'))} "
                f"| {_fmt_num(m.get('saves'))} |"
            )
        lines.append("")

    if video_rows:
        lines.append("## 视频笔记")
        lines.append("")
        lines.append("| note_id | 标题 | 发布时间 | 观测时间 | 2秒退出率 | 平均观看(秒) | 完播率 |")
        lines.append("|---|---|---|---|---:|---:|---:|")
        for r in video_rows:
            m = r.metrics
            lines.append(
                f"| {r.note_id} | {r.title} | {r.published_at} | {r.observed_at} "
                f"| {_fmt_pct(m.get('exits_2s'))} "
                f"| {_fmt_num(m.get('avg_watch_seconds'))} "
                f"| {_fmt_pct(m.get('completion_rate'))} |"
            )
        lines.append("")

    if other_rows:
        lines.append("## 未观测 / 待观测")
        lines.append("")
        lines.append("| note_id | 标题 | 类型 | 发布时间 | 状态 | 说明 |")
        lines.append("|---|---|---|---|---|---|")
        status_label = {
            STATUS_DUE: "due",
            STATUS_MISSING: "missing",
        }
        for r in other_rows:
            lines.append(
                f"| {r.note_id} | {r.title} | {r.kind or '-'} "
                f"| {r.published_at} | {status_label.get(r.status, r.status)} "
                f"| {r.notes} |"
            )
        lines.append("")

    return "\n".join(lines)


def render_json(rows: list[ReviewRow]) -> str:
    payload = {
        "schema_version": 1,
        "generated_at": datetime.now(tz=UTC).isoformat(),
        "window_hours": [DEFAULT_WINDOW_MIN_HOURS, DEFAULT_WINDOW_MAX_HOURS],
        "summary": {
            "total": len(rows),
            "observed": sum(1 for r in rows if r.status == STATUS_OBSERVED),
            "due": sum(1 for r in rows if r.status == STATUS_DUE),
            "missing": sum(1 for r in rows if r.status == STATUS_MISSING),
        },
        "items": [asdict(r) for r in rows],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="48 小时复盘：读取已采集指标并与发布记录对账（无远程调用）"
    )
    p.add_argument("--metrics", type=Path, required=True, help="已采集指标 JSON 路径")
    p.add_argument("--manifest", type=Path, required=False, help="平台派生发布清单 JSON 路径")
    p.add_argument(
        "--records",
        type=Path,
        required=False,
        help="持久记录 JSON 路径（按 note_id 累积）；未提供则只输出只读报告",
    )
    p.add_argument(
        "--window-min-hours",
        type=float,
        default=DEFAULT_WINDOW_MIN_HOURS,
        help=f"窗口下限小时（默认 {DEFAULT_WINDOW_MIN_HOURS}）",
    )
    p.add_argument(
        "--window-max-hours",
        type=float,
        default=DEFAULT_WINDOW_MAX_HOURS,
        help=f"窗口上限小时（默认 {DEFAULT_WINDOW_MAX_HOURS}）",
    )
    p.add_argument("--json", action="store_true", help="输出 JSON 而非 Markdown")
    p.add_argument(
        "--print-schema",
        action="store_true",
        help="打印 metrics/manifest schema 后退出（供父会话对齐）",
    )
    p.add_argument(
        "--now",
        type=str,
        default="",
        help="覆盖当前时间（ISO 8601 带时区），用于测试或回放",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)

    if args.print_schema:
        print(
            json.dumps(
                {"metrics": METRICS_SCHEMA, "manifest": MANIFEST_SCHEMA},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if args.window_min_hours > args.window_max_hours:
        print("错误: --window-min-hours 不能大于 --window-max-hours", file=sys.stderr)
        return 2

    now: datetime | None = None
    if args.now:
        now = _parse_dt(args.now, "--now")

    try:
        metrics_data = load_json(args.metrics)
        metrics = parse_metrics(metrics_data)
    except (FileNotFoundError, ValueError) as exc:
        print(f"读取 metrics 失败: {exc}", file=sys.stderr)
        return 2

    manifest: dict[str, Publication] = {}
    if args.manifest:
        try:
            manifest = parse_manifest(load_json(args.manifest))
        except (FileNotFoundError, ValueError) as exc:
            print(f"读取 manifest 失败: {exc}", file=sys.stderr)
            return 2

    if not manifest:
        print("警告: 未提供 manifest 或为空，无法对账", file=sys.stderr)

    existing: dict[str, dict[str, Any]] = {}
    if args.records:
        try:
            existing = load_records(args.records)
            archived_metrics = []
            for note_id, record in existing.items():
                for point in record.get("history", []):
                    archived_metrics.append({
                        "note_id": note_id, "observed_at": point["observed_at"],
                        **point["metrics"],
                    })
                if note_id not in manifest:
                    manifest.update(parse_manifest({"items": [record]}))
            for note_id, points in parse_metrics({"items": archived_metrics}).items():
                live = metrics.setdefault(note_id, [])
                captured = {point.observed_at for point in live}
                live.extend(point for point in points if point.observed_at not in captured)
        except (OSError, TypeError, KeyError, ValueError) as exc:
            print(f"读取历史复盘失败: {exc}", file=sys.stderr)
            return 2

    rows = reconcile(
        metrics,
        manifest,
        min_hours=args.window_min_hours,
        max_hours=args.window_max_hours,
        now=now,
    )

    if args.records:
        try:
            merged = merge_into_records(existing, rows)
            save_records(args.records, merged)
        except OSError as exc:
            print(f"写入 records 失败: {exc}", file=sys.stderr)
            return 2

    if args.json:
        print(render_json(rows))
    else:
        print(render_markdown(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
