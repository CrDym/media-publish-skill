"""publish_draft.py 审批/校验助手的单元测试。

所有测试在 ``tmp_path`` 下隔离；绝不写 ``xhs_output/``；绝不调用真实
上传/保存。仅覆盖纯本地逻辑（规范化、哈希、sidecar 读写、verify 比对）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import publish_draft as pd

# ─── fixtures ────────────────────────────────────────────────────────────────


def _make_files(tmp_path: Path, *, title: str = "标题A", body: str = "正文A") -> dict:
    title_file = tmp_path / "title.txt"
    content_file = tmp_path / "content.txt"
    tags_file = tmp_path / "tags.txt"
    img1 = tmp_path / "img1.png"
    img2 = tmp_path / "img2.png"
    cover = tmp_path / "cover.png"
    video = tmp_path / "v.mp4"

    title_file.write_text(title, encoding="utf-8")
    content_file.write_text(body, encoding="utf-8")
    tags_file.write_text("读书, #每日书摘\n长安的荔枝[话题]#", encoding="utf-8")
    img1.write_bytes(b"\x89PNG img1")
    img2.write_bytes(b"\x89PNG img2-different")
    cover.write_bytes(b"\x89PNG cover")
    video.write_bytes(b"\x00\x00\x00 mp4 data")

    return {
        "title_file": title_file,
        "content_file": content_file,
        "tags_file": tags_file,
        "img1": img1,
        "img2": img2,
        "cover": cover,
        "video": video,
    }


# ─── 规范化 ───────────────────────────────────────────────────────────────────


def test_normalize_title_strips_whitespace() -> None:
    assert pd.normalize_title("  标题\n") == "标题"


def test_normalize_content_strips_only_ends() -> None:
    assert pd.normalize_content("\n\n正文\n\n") == "正文"
    # 内部换行保留
    assert pd.normalize_content("第一行\n第二行") == "第一行\n第二行"


def test_normalize_tags_strips_hash_dedups_limits_ten() -> None:
    tags = pd.normalize_tags(
        ["读书", "#每日书摘", "#读书", "长安的荔枝[话题]#"] + [f"标签{i}" for i in range(20)]
    )
    assert tags[:3] == ["#读书", "#每日书摘", "#长安的荔枝"]
    assert len(tags) == 10
    assert all(t.startswith("#") for t in tags)


def test_normalize_tags_from_file_splits_lines_commas_whitespace() -> None:
    f = Path(__file__).parent / "_tmp_tags.txt"
    try:
        f.write_text("#读书, 每日书摘\n#长安的荔枝 [话题]#", encoding="utf-8")
        assert pd.normalize_tags_from_file(f) == ["#读书", "#每日书摘", "#长安的荔枝"]
    finally:
        f.unlink(missing_ok=True)


def test_normalize_schedule_none_when_empty() -> None:
    assert pd.normalize_schedule(None) is None
    assert pd.normalize_schedule("") is None


def test_normalize_schedule_returns_valid_iso() -> None:
    assert pd.normalize_schedule("2026-12-03T22:00:00") == "2026-12-03T22:00:00"


def test_normalize_visibility_defaults_public() -> None:
    assert pd.normalize_visibility(None) == "公开可见"
    assert pd.normalize_visibility("") == "公开可见"


def test_normalize_visibility_accepts_supported() -> None:
    assert pd.normalize_visibility("仅自己可见") == "仅自己可见"


# ─── ai_declaration 规范化 ─────────────────────────────────────────────────────


def test_normalize_ai_declaration_strict_bool() -> None:
    assert pd.normalize_ai_declaration(None) is False
    assert pd.normalize_ai_declaration(False) is False
    assert pd.normalize_ai_declaration(True) is True
    # 字符串只接受 "true"（大小写不敏感），其余一律 False
    assert pd.normalize_ai_declaration("true") is True
    assert pd.normalize_ai_declaration("TRUE") is True
    assert pd.normalize_ai_declaration("false") is False
    assert pd.normalize_ai_declaration("yes") is False
    # 数值：0 → False，非 0 → True
    assert pd.normalize_ai_declaration(0) is False
    assert pd.normalize_ai_declaration(1) is True
    # 任意其它类型不当作真
    assert pd.normalize_ai_declaration({"x": 1}) is False


def test_infer_media_kind_image_vs_video() -> None:
    assert pd.infer_media_kind([Path("a.png")]) == "image"
    assert pd.infer_media_kind([Path("a.png"), Path("b.mp4")]) == "video"
    assert pd.infer_media_kind([Path("v.mov")]) == "video"


# ─── payload 构建 ─────────────────────────────────────────────────────────────


def test_build_payload_image_kind_hashes_media_and_cover(tmp_path: Path) -> None:
    fx = _make_files(tmp_path)
    payload = pd.build_payload(
        title_file=fx["title_file"],
        content_file=fx["content_file"],
        tags_file=fx["tags_file"],
        media_paths=[fx["img1"], fx["img2"]],
        cover_path=fx["cover"],
        schedule_at="2026-12-03T22:00:00",
        visibility="公开可见",
    )
    assert payload.kind == "image"
    assert payload.title == "标题A"
    assert payload.content == "正文A"
    assert payload.tags == ["#读书", "#每日书摘", "#长安的荔枝"]
    assert len(payload.media) == 2
    assert payload.media[0].sha256 == pd._sha256(fx["img1"])
    assert payload.cover is not None
    assert payload.cover.sha256 == pd._sha256(fx["cover"])
    assert payload.schedule_at == "2026-12-03T22:00:00"
    assert payload.visibility == "公开可见"


def test_build_payload_video_kind_without_cover(tmp_path: Path) -> None:
    fx = _make_files(tmp_path)
    payload = pd.build_payload(
        title_file=fx["title_file"],
        content_file=fx["content_file"],
        tags_file=fx["tags_file"],
        media_paths=[fx["video"]],
        cover_path=None,
        schedule_at=None,
        visibility=None,
    )
    assert payload.kind == "video"
    assert payload.cover is None
    assert payload.schedule_at is None
    assert payload.visibility == "公开可见"


def test_build_payload_ai_declaration_defaults_false(tmp_path: Path) -> None:
    fx = _make_files(tmp_path)
    # 不传 ai_declaration → False（默认）
    payload = pd.build_payload(
        title_file=fx["title_file"],
        content_file=fx["content_file"],
        tags_file=fx["tags_file"],
        media_paths=[fx["img1"]],
        cover_path=None,
        schedule_at=None,
        visibility=None,
    )
    assert payload.ai_declaration is False
    assert payload.to_dict()["ai_declaration"] is False


def test_build_payload_ai_declaration_true_persists(tmp_path: Path) -> None:
    fx = _make_files(tmp_path)
    payload = pd.build_payload(
        title_file=fx["title_file"],
        content_file=fx["content_file"],
        tags_file=fx["tags_file"],
        media_paths=[fx["img1"]],
        cover_path=None,
        schedule_at=None,
        visibility=None,
        ai_declaration=True,
    )
    assert payload.ai_declaration is True
    assert payload.to_dict()["ai_declaration"] is True


# ─── validate_payload ─────────────────────────────────────────────────────────


def test_validate_payload_rejects_empty_title_or_content(tmp_path: Path) -> None:
    fx = _make_files(tmp_path)
    title_file = tmp_path / "t.txt"
    title_file.write_text("   ", encoding="utf-8")
    payload = pd.build_payload(
        title_file=title_file,
        content_file=fx["content_file"],
        tags_file=None,
        media_paths=[fx["img1"]],
        cover_path=None,
        schedule_at=None,
        visibility=None,
    )
    errors = pd.validate_payload(payload)
    assert any("标题" in e for e in errors)


def test_validate_payload_rejects_multiple_videos(tmp_path: Path) -> None:
    fx = _make_files(tmp_path)
    v2 = tmp_path / "v2.mp4"
    v2.write_bytes(b"second mp4")
    payload = pd.build_payload(
        title_file=fx["title_file"],
        content_file=fx["content_file"],
        tags_file=None,
        media_paths=[fx["video"], v2],
        cover_path=None,
        schedule_at=None,
        visibility=None,
    )
    errors = pd.validate_payload(payload)
    assert any("仅支持单个视频" in e for e in errors)


# ─── sidecar 读写 + verify ────────────────────────────────────────────────────


def test_approve_then_verify_matches(tmp_path: Path) -> None:
    fx = _make_files(tmp_path)
    draft = tmp_path / "draft.json"
    payload = pd.build_payload(
        title_file=fx["title_file"],
        content_file=fx["content_file"],
        tags_file=fx["tags_file"],
        media_paths=[fx["img1"], fx["img2"]],
        cover_path=fx["cover"],
        schedule_at="2026-12-03T22:00:00",
        visibility="公开可见",
    )
    pd.write_draft(draft, payload)
    assert draft.exists()
    doc = json.loads(draft.read_text(encoding="utf-8"))
    assert doc["schema_version"] == pd.DRAFT_SCHEMA_VERSION
    assert doc["payload"]["title"] == "标题A"

    result = pd.verify_draft(draft)
    assert result.success, result.mismatches
    assert result.payload["title"] == "标题A"
    assert "media[0].sha256" in result.matches
    assert "cover.sha256" in result.matches


def test_verify_detects_changed_media(tmp_path: Path) -> None:
    fx = _make_files(tmp_path)
    draft = tmp_path / "draft.json"
    payload = pd.build_payload(
        title_file=fx["title_file"],
        content_file=fx["content_file"],
        tags_file=fx["tags_file"],
        media_paths=[fx["img1"]],
        cover_path=None,
        schedule_at=None,
        visibility=None,
    )
    pd.write_draft(draft, payload)
    # 篡改图片内容
    fx["img1"].write_bytes(b"\x89PNG tampered")
    result = pd.verify_draft(draft)
    assert not result.success
    assert any("media[0].sha256" in m for m in result.mismatches)


def test_verify_detects_changed_title(tmp_path: Path) -> None:
    fx = _make_files(tmp_path)
    draft = tmp_path / "draft.json"
    payload = pd.build_payload(
        title_file=fx["title_file"],
        content_file=fx["content_file"],
        tags_file=None,
        media_paths=[fx["img1"]],
        cover_path=None,
        schedule_at=None,
        visibility=None,
    )
    pd.write_draft(draft, payload)
    fx["title_file"].write_text("被篡改的标题", encoding="utf-8")
    result = pd.verify_draft(draft)
    assert not result.success
    assert any("title" in m for m in result.mismatches)


def test_verify_detects_missing_media_file(tmp_path: Path) -> None:
    fx = _make_files(tmp_path)
    draft = tmp_path / "draft.json"
    payload = pd.build_payload(
        title_file=fx["title_file"],
        content_file=fx["content_file"],
        tags_file=None,
        media_paths=[fx["img1"]],
        cover_path=None,
        schedule_at=None,
        visibility=None,
    )
    pd.write_draft(draft, payload)
    fx["img1"].unlink()
    result = pd.verify_draft(draft)
    assert not result.success
    assert any("media[0]" in m and "不存在" in m for m in result.mismatches)


def test_verify_detects_changed_cover(tmp_path: Path) -> None:
    fx = _make_files(tmp_path)
    draft = tmp_path / "draft.json"
    payload = pd.build_payload(
        title_file=fx["title_file"],
        content_file=fx["content_file"],
        tags_file=None,
        media_paths=[fx["img1"]],
        cover_path=fx["cover"],
        schedule_at=None,
        visibility=None,
    )
    pd.write_draft(draft, payload)
    fx["cover"].write_bytes(b"new cover bytes")
    result = pd.verify_draft(draft)
    assert not result.success
    assert any("cover" in m for m in result.mismatches)


def test_verify_without_cover_skips_cover_check(tmp_path: Path) -> None:
    fx = _make_files(tmp_path)
    draft = tmp_path / "draft.json"
    payload = pd.build_payload(
        title_file=fx["title_file"],
        content_file=fx["content_file"],
        tags_file=None,
        media_paths=[fx["img1"]],
        cover_path=None,
        schedule_at=None,
        visibility=None,
    )
    pd.write_draft(draft, payload)
    result = pd.verify_draft(draft)
    assert result.success
    assert any("cover" in m and "跳过" in m for m in result.matches)


def test_verify_detects_changed_tags(tmp_path: Path) -> None:
    fx = _make_files(tmp_path)
    draft = tmp_path / "draft.json"
    payload = pd.build_payload(
        title_file=fx["title_file"],
        content_file=fx["content_file"],
        tags_file=fx["tags_file"],
        media_paths=[fx["img1"]],
        cover_path=None,
        schedule_at=None,
        visibility=None,
    )
    pd.write_draft(draft, payload)
    fx["tags_file"].write_text("完全不同的标签", encoding="utf-8")
    result = pd.verify_draft(draft)
    assert not result.success
    assert any("tags" in m for m in result.mismatches)


def test_read_draft_errors_on_missing_file(tmp_path: Path) -> None:
    missing = tmp_path / "nope.json"
    try:
        pd.read_draft(missing)
    except SystemExit as e:
        assert e.code == pd.EXIT_ERROR
    else:  # pragma: no cover
        raise AssertionError("应退出")


# ─── CLI 端到端（子进程级，确保独立可运行） ────────────────────────────────────


def test_cli_approve_then_verify_roundtrip(tmp_path: Path) -> None:
    import subprocess

    fx = _make_files(tmp_path)
    draft = tmp_path / "cli_draft.json"

    env = {k: v for k, v in __import__("os").environ.items()}
    py = sys.executable

    r1 = subprocess.run(
        [
            py,
            str(pd.__file__),
            "approve",
            "--draft",
            str(draft),
            "--title-file",
            str(fx["title_file"]),
            "--content-file",
            str(fx["content_file"]),
            "--tags-file",
            str(fx["tags_file"]),
            "--media",
            str(fx["img1"]),
            str(fx["img2"]),
            "--cover",
            str(fx["cover"]),
            "--schedule-at",
            "2026-12-03T22:00:00",
            "--visibility",
            "公开可见",
            "--ai-declaration",
        ],
        capture_output=True,
        text=True,
        env=env,
    )
    assert r1.returncode == 0, r1.stderr
    out1 = json.loads(r1.stdout)
    assert out1["success"] is True
    assert out1["status"] == "approved"
    assert draft.exists()
    # ai-declaration 被固化为 True
    assert out1["payload"]["ai_declaration"] is True
    doc = json.loads(draft.read_text(encoding="utf-8"))
    assert doc["payload"]["ai_declaration"] is True

    r2 = subprocess.run(
        [py, str(pd.__file__), "verify", "--draft", str(draft)],
        capture_output=True,
        text=True,
        env=env,
    )
    assert r2.returncode == 0, r2.stderr
    out2 = json.loads(r2.stdout)
    assert out2["success"] is True
    assert out2["payload"]["title"] == "标题A"
    # verify 保留审批时的 ai_declaration 值
    assert out2["payload"]["ai_declaration"] is True


def test_cli_approve_without_ai_declaration_defaults_false(tmp_path: Path) -> None:
    """不传 --ai-declaration 时 sidecar 记录 False，保持默认不勾声明。"""
    import subprocess

    fx = _make_files(tmp_path)
    draft = tmp_path / "cli_draft_nodecl.json"

    env = {k: v for k, v in __import__("os").environ.items()}
    py = sys.executable

    r = subprocess.run(
        [
            py,
            str(pd.__file__),
            "approve",
            "--draft",
            str(draft),
            "--title-file",
            str(fx["title_file"]),
            "--content-file",
            str(fx["content_file"]),
            "--media",
            str(fx["img1"]),
        ],
        capture_output=True,
        text=True,
        env=env,
    )
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["payload"]["ai_declaration"] is False
    doc = json.loads(draft.read_text(encoding="utf-8"))
    assert doc["payload"]["ai_declaration"] is False


def test_cli_verify_returns_error_code_on_mismatch(tmp_path: Path) -> None:
    import subprocess

    fx = _make_files(tmp_path)
    draft = tmp_path / "cli_draft2.json"

    env = {k: v for k, v in __import__("os").environ.items()}
    py = sys.executable

    subprocess.run(
        [
            py,
            str(pd.__file__),
            "approve",
            "--draft",
            str(draft),
            "--title-file",
            str(fx["title_file"]),
            "--content-file",
            str(fx["content_file"]),
            "--media",
            str(fx["img1"]),
        ],
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )
    fx["img1"].write_bytes(b"tampered")
    r = subprocess.run(
        [py, str(pd.__file__), "verify", "--draft", str(draft)],
        capture_output=True,
        text=True,
        env=env,
    )
    assert r.returncode == pd.EXIT_ERROR
    out = json.loads(r.stdout)
    assert out["success"] is False
    assert any("media[0]" in m for m in out["mismatches"])
