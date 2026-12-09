"""review_48h 模块的隔离测试。

不发起任何远程调用；绝不在测试中写入生产 xhs_output。所有临时文件落在
系统临时目录或 pytest 的 tmp_path 下。
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from review_48h import (
    DEFAULT_WINDOW_MAX_HOURS,
    DEFAULT_WINDOW_MIN_HOURS,
    IMAGE_METRICS,
    MANIFEST_SCHEMA,
    METRICS_SCHEMA,
    STATUS_DUE,
    STATUS_MISSING,
    STATUS_OBSERVED,
    VIDEO_METRICS,
    Publication,
    _parse_dt,
    load_records,
    main,
    merge_into_records,
    parse_manifest,
    parse_metrics,
    reconcile,
    render_json,
    render_markdown,
    save_records,
    select_metrics_for_kind,
    select_window_point,
)

TZ = timezone(timedelta(hours=8))
PUB_AT = datetime(2026, 12, 1, 10, 0, tzinfo=TZ)
NOW = PUB_AT + timedelta(hours=60)  # 60h 后，落入 [48h,54h] 之外但已过窗口


def _mk_point(note_id: str, hours_after_pub: float, **fields) -> dict:
    obs = PUB_AT + timedelta(hours=hours_after_pub)
    item = {"note_id": note_id, "observed_at": obs.isoformat()}
    item.update(fields)
    return item


def _metrics_json(items: list[dict]) -> dict:
    return {"items": items}


def _manifest_json(items: list[dict]) -> dict:
    return {"items": items}


# ---------------------------------------------------------------------------
# schema
# ---------------------------------------------------------------------------


def test_metrics_schema_required_note_id_and_observed_at() -> None:
    props = METRICS_SCHEMA["properties"]["items"]["items"]["properties"]
    assert "note_id" in props
    assert "observed_at" in props
    for f in IMAGE_METRICS:
        assert f in props
    for f in VIDEO_METRICS:
        assert f in props


def test_manifest_schema_requires_kind_published_at() -> None:
    required = MANIFEST_SCHEMA["properties"]["items"]["items"]["required"]
    assert set(required) == {"note_id", "kind", "published_at"}
    assert MANIFEST_SCHEMA["properties"]["items"]["items"]["properties"]["kind"]["enum"] == [
        "image",
        "video",
    ]


# ---------------------------------------------------------------------------
# 解析
# ---------------------------------------------------------------------------


def test_parse_dt_requires_tz() -> None:
    ok = _parse_dt("2026-12-01T10:00:00+08:00", "t")
    assert ok.tzinfo is not None
    try:
        _parse_dt("2026-12-01T10:00:00", "t")
    except ValueError:
        pass
    else:
        raise AssertionError("naive datetime 应被拒绝")


def test_parse_dt_handles_z_suffix() -> None:
    dt = _parse_dt("2026-12-01T02:00:00Z", "t")
    assert dt.utcoffset() == timedelta(0)


def test_parse_metrics_groups_by_note_id_sorted() -> None:
    data = _metrics_json(
        [
            _mk_point("a", 50, impressions=100),
            _mk_point("a", 49, impressions=90),
            _mk_point("b", 50, exits_2s=0.3),
        ]
    )
    grouped = parse_metrics(data)
    assert list(grouped.keys()) == ["a", "b"]
    assert grouped["a"][0].fields["impressions"] == 90  # 排序后最早在前
    assert grouped["a"][1].fields["impressions"] == 100


def test_parse_metrics_skips_items_without_note_id() -> None:
    data = _metrics_json(
        [
            {"observed_at": PUB_AT.isoformat()},  # 缺 note_id
            _mk_point("a", 50),
        ]
    )
    grouped = parse_metrics(data)
    assert list(grouped.keys()) == ["a"]


def test_parse_manifest_rejects_bad_kind() -> None:
    data = _manifest_json([{"note_id": "a", "kind": "live", "published_at": PUB_AT.isoformat()}])
    try:
        parse_manifest(data)
    except ValueError:
        pass
    else:
        raise AssertionError("非法 kind 应被拒绝")


def test_parse_manifest_returns_publications() -> None:
    data = _manifest_json(
        [
            {
                "note_id": "a",
                "kind": "image",
                "published_at": PUB_AT.isoformat(),
                "title": "标题A",
                "extra_field": "x",
            }
        ]
    )
    pubs = parse_manifest(data)
    assert isinstance(pubs["a"], Publication)
    assert pubs["a"].kind == "image"
    assert pubs["a"].title == "标题A"
    assert pubs["a"].extra["extra_field"] == "x"


# ---------------------------------------------------------------------------
# 窗口选择
# ---------------------------------------------------------------------------


def test_select_window_point_picks_closest_to_48h() -> None:
    points = parse_metrics(
        _metrics_json([_mk_point("a", 49), _mk_point("a", 52), _mk_point("a", 40)])
    )["a"]
    chosen = select_window_point(points, PUB_AT, now=NOW)
    assert chosen is not None
    # 49h 距 48h 起点 1h；52h 距 4h；40h 不在窗口内
    assert (chosen.observed_at - PUB_AT).total_seconds() / 3600 == 49


def test_select_window_point_none_when_before_window_start() -> None:
    points = parse_metrics(_metrics_json([_mk_point("a", 30)]))["a"]
    early_now = PUB_AT + timedelta(hours=20)
    chosen = select_window_point(points, PUB_AT, now=early_now)
    assert chosen is None


def test_select_window_point_none_when_no_point_in_window() -> None:
    points = parse_metrics(_metrics_json([_mk_point("a", 70)]))["a"]
    chosen = select_window_point(points, PUB_AT, now=NOW)
    assert chosen is None


# ---------------------------------------------------------------------------
# 指标抽取（保留缺失）
# ---------------------------------------------------------------------------


def test_select_metrics_for_kind_preserves_missing_as_none() -> None:
    point = parse_metrics(_metrics_json([_mk_point("a", 50, impressions=100)]))["a"][0]
    point.fields["kind"] = "image"
    m = select_metrics_for_kind(point, "image")
    assert m["impressions"] == 100
    assert m["cover_ctr"] is None  # 缺失，未强制为 0
    assert m["saves"] is None


def test_select_metrics_for_kind_video_fields() -> None:
    point = parse_metrics(
        _metrics_json([_mk_point("a", 50, exits_2s=0.32, avg_watch_seconds=12.3)])
    )["a"][0]
    m = select_metrics_for_kind(point, "video")
    assert m["exits_2s"] == 0.32
    assert m["avg_watch_seconds"] == 12.3
    assert m["completion_rate"] is None


# ---------------------------------------------------------------------------
# 对账
# ---------------------------------------------------------------------------


def _pub(note_id: str, kind: str = "image", hours_ago: float = 60.0) -> Publication:
    return Publication(
        note_id=note_id,
        kind=kind,
        published_at=NOW - timedelta(hours=hours_ago),
        title=f"标题{note_id}",
    )


def test_reconcile_observed_when_point_in_window() -> None:
    pub = _pub("a", "image", hours_ago=50.0)  # published 50h ago, 48h 窗口起点在 2h ago
    # 观测在 1h ago = published+49h，在 [48h,54h] 内
    obs_at = pub.published_at + timedelta(hours=49)
    metrics = parse_metrics(
        _metrics_json([{"note_id": "a", "observed_at": obs_at.isoformat(), "impressions": 200}])
    )
    rows = reconcile(metrics, {"a": pub}, now=NOW)
    assert len(rows) == 1
    r = rows[0]
    assert r.status == STATUS_OBSERVED
    assert r.in_window is True
    assert r.metrics["impressions"] == 200
    assert r.metrics["cover_ctr"] is None


def test_reconcile_due_when_before_window() -> None:
    pub = _pub("a", "image", hours_ago=10.0)  # 仅发布 10h，未到 48h
    metrics = parse_metrics(
        _metrics_json([_mk_point_relative("a", pub, hours_after=5, impressions=10)])
    )
    rows = reconcile(metrics, {"a": pub}, now=NOW)
    assert rows[0].status == STATUS_DUE
    assert "尚未到达 48h" in rows[0].notes


def test_reconcile_missing_when_no_observations_and_past_window() -> None:
    pub = _pub("a", "image", hours_ago=60.0)
    rows = reconcile({}, {"a": pub}, now=NOW)
    assert rows[0].status == STATUS_MISSING
    assert "采样缺失" in rows[0].notes


def test_reconcile_due_when_observations_miss_window() -> None:
    pub = _pub("a", "video", hours_ago=60.0)
    # 观测在 published+70h，超出窗口上限
    obs_at = pub.published_at + timedelta(hours=70)
    metrics = parse_metrics(
        _metrics_json([{"note_id": "a", "observed_at": obs_at.isoformat(), "exits_2s": 0.1}])
    )
    rows = reconcile(metrics, {"a": pub}, now=NOW)
    assert rows[0].status == STATUS_DUE
    assert "采样错过窗口" in rows[0].notes


def test_reconcile_video_metrics_fields() -> None:
    pub = _pub("a", "video", hours_ago=50.0)
    obs_at = pub.published_at + timedelta(hours=49)
    metrics = parse_metrics(
        _metrics_json(
            [
                {
                    "note_id": "a",
                    "observed_at": obs_at.isoformat(),
                    "exits_2s": 0.18,
                    "avg_watch_seconds": 20.5,
                    "completion_rate": 0.42,
                }
            ]
        )
    )
    rows = reconcile(metrics, {"a": pub}, now=NOW)
    m = rows[0].metrics
    assert m["exits_2s"] == 0.18
    assert m["avg_watch_seconds"] == 20.5
    assert m["completion_rate"] == 0.42


def test_reconcile_preserves_percent_missing_not_zero() -> None:
    pub = _pub("a", "image", hours_ago=50.0)
    obs_at = pub.published_at + timedelta(hours=49)
    metrics = parse_metrics(
        _metrics_json([{"note_id": "a", "observed_at": obs_at.isoformat(), "impressions": 50}])
    )
    rows = reconcile(metrics, {"a": pub}, now=NOW)
    # cover_ctr 缺失，必须保留为 None，不能变成 0
    assert rows[0].metrics["cover_ctr"] is None
    assert rows[0].metrics["saves"] is None


def test_reconcile_observed_with_all_null_metrics_notes_platform_empty() -> None:
    pub = _pub("a", "image", hours_ago=50.0)
    obs_at = pub.published_at + timedelta(hours=49)
    # 观测点在窗口内，但所有类型相关字段均为 null
    metrics = parse_metrics(
        _metrics_json(
            [
                {
                    "note_id": "a",
                    "observed_at": obs_at.isoformat(),
                    "impressions": None,
                    "cover_ctr": None,
                    "saves": None,
                }
            ]
        )
    )
    rows = reconcile(metrics, {"a": pub}, now=NOW)
    r = rows[0]
    assert r.status == STATUS_OBSERVED
    assert r.in_window is True
    assert "平台无指标读数" in r.notes


def test_reconcile_video_exits_2s_is_ratio_not_count() -> None:
    pub = _pub("a", "video", hours_ago=50.0)
    obs_at = pub.published_at + timedelta(hours=49)
    metrics = parse_metrics(
        _metrics_json([{"note_id": "a", "observed_at": obs_at.isoformat(), "exits_2s": 0.329}])
    )
    rows = reconcile(metrics, {"a": pub}, now=NOW)
    assert rows[0].metrics["exits_2s"] == 0.329
    # markdown 以百分比展示
    md = render_markdown(rows)
    assert "32.9%" in md


# ---------------------------------------------------------------------------
# 持久记录
# ---------------------------------------------------------------------------


def test_merge_into_records_accumulates_history(tmp_path: Path) -> None:
    rec_path = tmp_path / "records.json"
    save_records(rec_path, {})

    pub = _pub("a", "image", hours_ago=50.0)
    obs1 = pub.published_at + timedelta(hours=49)
    obs2 = pub.published_at + timedelta(hours=51)

    rows1 = reconcile(
        parse_metrics(
            _metrics_json([{"note_id": "a", "observed_at": obs1.isoformat(), "impressions": 10}])
        ),
        {"a": pub},
        now=NOW,
    )
    save_records(rec_path, merge_into_records(load_records(rec_path), rows1))
    rows2 = reconcile(
        parse_metrics(
            _metrics_json([{"note_id": "a", "observed_at": obs2.isoformat(), "impressions": 20}])
        ),
        {"a": pub},
        now=NOW,
    )
    save_records(rec_path, merge_into_records(load_records(rec_path), rows2))

    records = load_records(rec_path)
    assert records["a"]["note_id"] == "a"
    assert len(records["a"]["history"]) == 2
    assert records["a"]["history"][0]["observed_at"] == obs1.isoformat()
    assert records["a"]["history"][1]["observed_at"] == obs2.isoformat()


def test_merge_into_records_skips_due_and_missing() -> None:
    pub = _pub("a", "image", hours_ago=60.0)
    rows = reconcile({}, {"a": pub}, now=NOW)
    records = merge_into_records({}, rows)
    assert records == {}


def test_save_records_atomic_no_tmp_left(tmp_path: Path) -> None:
    rec_path = tmp_path / "records.json"
    save_records(rec_path, {"a": {"note_id": "a", "history": []}})
    # 临时文件已被替换，不应残留
    assert not rec_path.with_suffix(".json.tmp").exists()
    assert json.loads(rec_path.read_text(encoding="utf-8"))["a"]["note_id"] == "a"


# ---------------------------------------------------------------------------
# 报告渲染
# ---------------------------------------------------------------------------


def test_render_markdown_includes_sections() -> None:
    pub_img = _pub("img", "image", hours_ago=50.0)
    pub_vid = _pub("vid", "video", hours_ago=50.0)
    pub_miss = _pub("miss", "image", hours_ago=60.0)
    obs_img = pub_img.published_at + timedelta(hours=49)
    obs_vid = pub_vid.published_at + timedelta(hours=49)
    metrics = parse_metrics(
        _metrics_json(
            [
                {"note_id": "img", "observed_at": obs_img.isoformat(), "impressions": 100},
                {
                    "note_id": "vid",
                    "observed_at": obs_vid.isoformat(),
                    "exits_2s": 0.3,
                    "avg_watch_seconds": 10,
                    "completion_rate": 0.5,
                },
            ]
        )
    )
    rows = reconcile(metrics, {"img": pub_img, "vid": pub_vid, "miss": pub_miss}, now=NOW)
    md = render_markdown(rows)
    assert "48 小时复盘报告" in md
    assert "## 图文笔记" in md
    assert "## 视频笔记" in md
    assert "## 未观测 / 待观测" in md
    assert "missing" in md


def test_render_json_summary_counts() -> None:
    pub_ok = _pub("ok", "image", hours_ago=50.0)
    pub_due = _pub("due", "image", hours_ago=10.0)
    pub_miss = _pub("miss", "image", hours_ago=60.0)
    obs = pub_ok.published_at + timedelta(hours=49)
    metrics = parse_metrics(
        _metrics_json([{"note_id": "ok", "observed_at": obs.isoformat(), "impressions": 1}])
    )
    rows = reconcile(metrics, {"ok": pub_ok, "due": pub_due, "miss": pub_miss}, now=NOW)
    payload = json.loads(render_json(rows))
    assert payload["summary"] == {"total": 3, "observed": 1, "due": 1, "missing": 1}


# ---------------------------------------------------------------------------
# CLI 集成（隔离、不触生产目录）
# ---------------------------------------------------------------------------


def test_cli_print_schema_exits_zero(capsys) -> None:
    rc = main(["--metrics", "/dev/null", "--print-schema"])
    out = capsys.readouterr().out
    assert rc == 0
    parsed = json.loads(out)
    assert "metrics" in parsed and "manifest" in parsed


def test_cli_rejects_inverted_window(capsys) -> None:
    rc = main(
        [
            "--metrics",
            "/dev/null",
            "--window-min-hours",
            "60",
            "--window-max-hours",
            "48",
        ]
    )
    err = capsys.readouterr().err
    assert rc == 2
    assert "min-hours" in err


def test_cli_end_to_end_markdown(tmp_path: Path, capsys) -> None:
    pub = _pub("a", "image", hours_ago=50.0)
    obs = pub.published_at + timedelta(hours=49)
    metrics_file = tmp_path / "metrics.json"
    metrics_file.write_text(
        json.dumps(
            _metrics_json([{"note_id": "a", "observed_at": obs.isoformat(), "impressions": 300}]),
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    manifest_file = tmp_path / "manifest.json"
    manifest_file.write_text(
        json.dumps(
            _manifest_json(
                [
                    {
                        "note_id": "a",
                        "kind": "image",
                        "published_at": pub.published_at.isoformat(),
                        "title": "标题a",
                    }
                ]
            ),
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    records_file = tmp_path / "records.json"

    rc = main(
        [
            "--metrics",
            str(metrics_file),
            "--manifest",
            str(manifest_file),
            "--records",
            str(records_file),
            "--now",
            NOW.isoformat(),
        ]
    )
    out = capsys.readouterr().out
    assert rc == 0
    assert "48 小时复盘报告" in out
    assert "已观测: 1" in out
    # records 落盘到 tmp_path，未触生产 xhs_output
    assert records_file.exists()
    saved = json.loads(records_file.read_text(encoding="utf-8"))
    assert saved["a"]["history"][0]["metrics"]["impressions"] == 300


def test_cli_json_output(tmp_path: Path, capsys) -> None:
    pub = _pub("a", "video", hours_ago=50.0)
    obs = pub.published_at + timedelta(hours=49)
    metrics_file = tmp_path / "m.json"
    metrics_file.write_text(
        json.dumps(
            _metrics_json(
                [
                    {
                        "note_id": "a",
                        "observed_at": obs.isoformat(),
                        "exits_2s": 0.4,
                        "completion_rate": 0.6,
                    }
                ]
            ),
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    manifest_file = tmp_path / "man.json"
    manifest_file.write_text(
        json.dumps(
            _manifest_json(
                [
                    {
                        "note_id": "a",
                        "kind": "video",
                        "published_at": pub.published_at.isoformat(),
                        "title": "v",
                    }
                ]
            ),
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    rc = main(
        [
            "--metrics",
            str(metrics_file),
            "--manifest",
            str(manifest_file),
            "--json",
            "--now",
            NOW.isoformat(),
        ]
    )
    out = capsys.readouterr().out
    assert rc == 0
    payload = json.loads(out)
    assert payload["summary"]["observed"] == 1
    item = payload["items"][0]
    assert item["metrics"]["completion_rate"] == 0.6
    # 缺失字段保留 None
    assert item["metrics"]["avg_watch_seconds"] is None


# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------


def _mk_point_relative(note_id: str, pub: Publication, hours_after: float, **fields) -> dict:
    obs = pub.published_at + timedelta(hours=hours_after)
    item = {"note_id": note_id, "observed_at": obs.isoformat()}
    item.update(fields)
    return item


def test_default_window_constants() -> None:
    assert DEFAULT_WINDOW_MIN_HOURS == 48
    assert DEFAULT_WINDOW_MAX_HOURS == 54
