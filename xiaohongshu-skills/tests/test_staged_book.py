"""staged_book.py 共享 staged-book 工作流助手的单元测试。

所有测试在 ``tmp_path`` 下隔离；绝不写 ``xhs_output/``；绝不调用真实
浏览器/上传；绝不写 ledger。仅覆盖纯本地逻辑（准备、收据、命令构建、
校验门）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import publish_draft as pd
import staged_book as sb


def _make_images(d: Path, n: int = 2) -> list[Path]:
    imgs = []
    for i in range(n):
        p = d / f"src_{i}.png"
        p.write_bytes(f"img{i}-data".encode())
        imgs.append(p)
    return imgs


# ─── prepare_book_draft ──────────────────────────────────────────────────────


def test_prepare_writes_normalized_text_and_ordered_images(tmp_path: Path) -> None:
    imgs = _make_images(tmp_path, 3)
    prep = sb.prepare_book_draft(
        tmp_path / "prep",
        title="  测试标题  ",
        content="正文\n第二行",
        tags=["读书", "#书摘", "读书", "长安的荔枝[话题]#"],
        image_paths=imgs,
        schedule_at="2026-12-03T22:00:00",
    )
    assert prep.title_file.read_text(encoding="utf-8") == "测试标题"
    assert prep.content_file.read_text(encoding="utf-8") == "正文\n第二行"
    assert prep.tags_file.read_text(encoding="utf-8") == "#读书\n#书摘\n#长安的荔枝"
    assert len(prep.media_files) == 3
    assert [p.name for p in prep.media_files] == ["01.png", "02.png", "03.png"]
    # 图片内容被复制
    assert prep.media_files[0].read_bytes() == imgs[0].read_bytes()
    assert prep.cover_file is None


def test_prepare_copies_cover(tmp_path: Path) -> None:
    imgs = _make_images(tmp_path, 1)
    cover = tmp_path / "cover.png"
    cover.write_bytes(b"cover-data")
    prep = sb.prepare_book_draft(
        tmp_path / "prep",
        title="T",
        content="C",
        tags=["读书"],
        image_paths=imgs,
        cover_path=cover,
    )
    assert prep.cover_file is not None
    assert prep.cover_file.name == "cover.png"
    assert prep.cover_file.read_bytes() == b"cover-data"


def test_prepare_raises_on_missing_image(tmp_path: Path) -> None:
    try:
        sb.prepare_book_draft(
            tmp_path / "prep",
            title="T",
            content="C",
            tags=["读书"],
            image_paths=[tmp_path / "nope.png"],
        )
    except FileNotFoundError:
        return
    raise AssertionError("应抛 FileNotFoundError")


def test_prepare_writes_meta_json_with_metadata_and_local_date(tmp_path: Path) -> None:
    imgs = _make_images(tmp_path, 2)
    prep = sb.prepare_book_draft(
        tmp_path / "prep",
        title="测试标题",
        content="C",
        tags=["读书"],
        image_paths=imgs,
        schedule_at="2026-12-03T22:00:00",
        meta={
            "book_name": "倾城之恋",
            "author": "张爱玲",
            "quotes": ["q1", "q2"],
            "visual_template": "dark",
        },
    )
    assert prep.meta_file.exists()
    meta = json.loads(prep.meta_file.read_text(encoding="utf-8"))
    assert meta["book_name"] == "倾城之恋"
    assert meta["author"] == "张爱玲"
    assert meta["quotes"] == ["q1", "q2"]
    assert meta["title"] == "测试标题"
    assert meta["schedule_at"] == "2026-12-03T22:00:00"
    assert meta["visibility"] == "公开可见"
    # local_date 形如 YYYY-MM-DD
    assert len(meta["local_date"]) == 10
    assert "prepared_at" in meta


def test_load_prepared_meta_reads_meta(tmp_path: Path) -> None:
    imgs = _make_images(tmp_path, 1)
    prep = sb.prepare_book_draft(
        tmp_path / "prep", title="T", content="C", tags=["读书"], image_paths=imgs,
        meta={"theme": "孤独"},
    )
    meta = sb.load_prepared_meta(prep.dest_dir)
    assert meta["theme"] == "孤独"


def test_load_meta_from_sidecar_derives_prepare_dir(tmp_path: Path) -> None:
    import publish_draft as pd

    imgs = _make_images(tmp_path, 1)
    prep = sb.prepare_book_draft(
        tmp_path / "prep", title="T", content="C", tags=["读书"], image_paths=imgs,
        meta={"book_name": "书A"},
    )
    sidecar = tmp_path / "draft.json"
    payload = pd.build_payload(
        title_file=prep.title_file, content_file=prep.content_file,
        tags_file=prep.tags_file, media_paths=prep.media_files,
        cover_path=None, schedule_at=None, visibility=None,
    )
    pd.write_draft(sidecar, payload)
    meta = sb.load_meta_from_sidecar(sidecar)
    assert meta is not None
    assert meta["book_name"] == "书A"


def test_load_meta_from_sidecar_returns_none_without_meta(tmp_path: Path) -> None:
    """sidecar 指向的目录无 meta.json 时返回 None（兼容旧 sidecar）。"""
    import publish_draft as pd

    title_f = tmp_path / "t.txt"
    title_f.write_text("T", encoding="utf-8")
    content_f = tmp_path / "c.txt"
    content_f.write_text("C", encoding="utf-8")
    img = tmp_path / "i.png"
    img.write_bytes(b"x")
    sidecar = tmp_path / "draft.json"
    payload = pd.build_payload(
        title_file=title_f, content_file=content_f, tags_file=None,
        media_paths=[img], cover_path=None, schedule_at=None, visibility=None,
    )
    pd.write_draft(sidecar, payload)
    assert sb.load_meta_from_sidecar(sidecar) is None


# ─── load_approved_payload / build_publish_command ────────────────────────────


def _make_sidecar(tmp_path: Path) -> tuple[Path, dict]:
    imgs = _make_images(tmp_path, 2)
    prep = sb.prepare_book_draft(
        tmp_path / "prep", title="T", content="C", tags=["读书"], image_paths=imgs
    )
    sidecar = tmp_path / "draft.json"
    payload = pd.build_payload(
        title_file=prep.title_file,
        content_file=prep.content_file,
        tags_file=prep.tags_file,
        media_paths=prep.media_files,
        cover_path=None,
        schedule_at="2026-12-03T22:00:00",
        visibility=None,
    )
    pd.write_draft(sidecar, payload)
    return sidecar, payload.to_dict()


def test_load_approved_payload_reads_sidecar(tmp_path: Path) -> None:
    sidecar, _payload = _make_sidecar(tmp_path)
    loaded = sb.load_approved_payload(sidecar)
    assert loaded["title"] == "T"
    assert loaded["schedule_at"] == "2026-12-03T22:00:00"


def test_build_publish_command_uses_exact_sidecar_paths(tmp_path: Path) -> None:
    _sidecar, payload = _make_sidecar(tmp_path)
    cmd = sb.build_publish_command(payload, subcommand="publish", project_dir=tmp_path)
    assert cmd[:4] == ["uv", "run", "python", "scripts/cli.py"]
    assert cmd[4] == "publish"
    assert "--title-file" in cmd
    ti = cmd.index("--title-file")
    assert cmd[ti + 1] == payload["title_file"]
    ci = cmd.index("--content-file")
    assert cmd[ci + 1] == payload["content_file"]
    ii = cmd.index("--images")
    assert cmd[ii + 1 : ii + 1 + len(payload["media"])] == [
        m["path"] for m in payload["media"]
    ]
    # tags 用 normalized 值
    tgi = cmd.index("--tags")
    assert cmd[tgi + 1] == "#读书"
    # schedule
    si = cmd.index("--schedule-at")
    assert cmd[si + 1] == "2026-12-03T22:00:00"
    # visibility 默认公开可见也会被加入
    if "--visibility" in cmd:
        vi = cmd.index("--visibility")
        assert cmd[vi + 1] == "公开可见"


def test_build_publish_command_video_uses_single_video(tmp_path: Path) -> None:
    video = tmp_path / "v.mp4"
    video.write_bytes(b"mp4")
    title_f = tmp_path / "t.txt"
    title_f.write_text("T", encoding="utf-8")
    content_f = tmp_path / "c.txt"
    content_f.write_text("C", encoding="utf-8")
    payload = pd.build_payload(
        title_file=title_f, content_file=content_f, tags_file=None,
        media_paths=[video], cover_path=None, schedule_at=None, visibility=None,
    ).to_dict()
    cmd = sb.build_publish_command(payload, subcommand="publish-video", project_dir=tmp_path)
    vi = cmd.index("--video")
    assert cmd[vi + 1] == payload["media"][0]["path"]
    assert "--images" not in cmd


def test_build_publish_command_rejects_unsupported_subcommand(tmp_path: Path) -> None:
    _sidecar, payload = _make_sidecar(tmp_path)
    try:
        sb.build_publish_command(payload, subcommand="bogus", project_dir=tmp_path)
    except ValueError:
        return
    raise AssertionError("应抛 ValueError")


# ─── ai_declaration 转发 ──────────────────────────────────────────────────────


def test_build_publish_command_forwards_ai_declaration_true(tmp_path: Path) -> None:
    """审批载荷 ai_declaration=True 时命令追加 --ai-declaration。"""
    _sidecar, payload = _make_sidecar(tmp_path)
    payload["ai_declaration"] = True
    cmd = sb.build_publish_command(payload, subcommand="publish", project_dir=tmp_path)
    assert "--ai-declaration" in cmd
    # 该 flag 为 store_true，无值跟随
    idx = cmd.index("--ai-declaration")
    # 下一个 token 应是 --visibility（或命令末尾），不是声明值
    assert idx + 1 >= len(cmd) or cmd[idx + 1].startswith("--")


def test_build_publish_command_omits_ai_declaration_when_false(tmp_path: Path) -> None:
    """ai_declaration=False 时不追加 --ai-declaration（保持默认）。"""
    _sidecar, payload = _make_sidecar(tmp_path)
    payload["ai_declaration"] = False
    cmd = sb.build_publish_command(payload, subcommand="publish", project_dir=tmp_path)
    assert "--ai-declaration" not in cmd


def test_build_publish_command_legacy_payload_without_ai_declaration(tmp_path: Path) -> None:
    """旧 sidecar 缺 ai_declaration 字段时按 False 处理，命令不含该 flag。"""
    _sidecar, payload = _make_sidecar(tmp_path)
    payload.pop("ai_declaration", None)
    cmd = sb.build_publish_command(payload, subcommand="publish", project_dir=tmp_path)
    assert "--ai-declaration" not in cmd


def test_build_publish_command_ai_declaration_video_subcommand(tmp_path: Path) -> None:
    """publish-video 同样支持转发 ai_declaration=True。"""
    video = tmp_path / "v.mp4"
    video.write_bytes(b"mp4")
    title_f = tmp_path / "t.txt"
    title_f.write_text("T", encoding="utf-8")
    content_f = tmp_path / "c.txt"
    content_f.write_text("C", encoding="utf-8")
    payload = pd.build_payload(
        title_file=title_f,
        content_file=content_f,
        tags_file=None,
        media_paths=[video],
        cover_path=None,
        schedule_at=None,
        visibility=None,
        ai_declaration=True,
    ).to_dict()
    cmd = sb.build_publish_command(payload, subcommand="publish-video", project_dir=tmp_path)
    assert "--ai-declaration" in cmd


# ─── receipts ────────────────────────────────────────────────────────────────


def test_begin_receipt_writes_begun_and_rejects_any_existing(tmp_path: Path) -> None:
    sidecar = tmp_path / "draft.json"
    sidecar.write_text('{"payload":{}}', encoding="utf-8")
    r1, rp = sb.begin_receipt(sidecar)
    assert r1.status == "begun"
    assert Path(rp).exists()
    data = json.loads(Path(rp).read_text(encoding="utf-8"))
    assert data["status"] == "begun"
    # 重复 begin 被拒（即使仍是 begun）
    try:
        sb.begin_receipt(sidecar)
    except RuntimeError as e:
        assert "拒绝重复提交" in str(e)
    else:
        raise AssertionError("应抛 RuntimeError")


def test_begin_receipt_blocks_succeeded_failed_ambiguous_receipts(
    tmp_path: Path,
) -> None:
    """任何已存在的收据（含 succeeded/failed/ambiguous/损坏）都阻止新 begin，
    且保留原收据不覆盖。"""
    sidecar = tmp_path / "draft.json"
    sidecar.write_text('{"payload":{}}', encoding="utf-8")

    for prev_status in ("succeeded", "ambiguous", "failed"):
        rp = sidecar.with_name(sidecar.name + ".receipt.json")
        rp.write_text(
            json.dumps({"status": prev_status, "begun_at": "2026-01-01T00:00:00"}),
            encoding="utf-8",
        )
        try:
            sb.begin_receipt(sidecar)
        except RuntimeError as e:
            assert "拒绝重复提交" in str(e)
            # 原收据保留未被覆盖
            assert json.loads(rp.read_text(encoding="utf-8"))["status"] == prev_status
        else:
            raise AssertionError(f"prev_status={prev_status} 应被阻止")


def test_begin_receipt_blocks_malformed_receipt_and_preserves(tmp_path: Path) -> None:
    sidecar = tmp_path / "draft.json"
    sidecar.write_text('{"payload":{}}', encoding="utf-8")
    rp = sidecar.with_name(sidecar.name + ".receipt.json")
    rp.write_text("not valid json {{{", encoding="utf-8")
    try:
        sb.begin_receipt(sidecar)
    except RuntimeError as e:
        assert "拒绝重复提交" in str(e)
        # 原损坏收据保留
        assert rp.read_text(encoding="utf-8") == "not valid json {{{"
    else:
        raise AssertionError("损坏收据应被阻止")


def test_finish_receipt_marks_succeeded_ambiguous(tmp_path: Path) -> None:
    sidecar = tmp_path / "draft.json"
    sidecar.write_text('{"payload":{}}', encoding="utf-8")
    r, rp = sb.begin_receipt(sidecar)

    fin = sb.finish_receipt(r, rp, returncode=0, stdout="ok", stderr="")
    assert fin.status == "succeeded"
    assert json.loads(Path(rp).read_text(encoding="utf-8"))["status"] == "succeeded"

    # succeeded 后再 begin 被拒（排他：任何已存在收据都阻止）
    try:
        sb.begin_receipt(sidecar)
    except RuntimeError:
        pass
    else:
        raise AssertionError("succeeded 收据应阻止新 begin")

    # 手动清理后测试非 0 → ambiguous
    Path(rp).unlink()
    r3, rp3 = sb.begin_receipt(sidecar)
    fin3 = sb.finish_receipt(r3, rp3, returncode=2, stdout="", stderr="boom")
    assert fin3.status == "ambiguous"

    Path(rp3).unlink()
    r4, rp4 = sb.begin_receipt(sidecar)
    fin4 = sb.finish_receipt(r4, rp4, returncode=None, ambiguous=True)
    assert fin4.status == "ambiguous"


# ─── run_approved_submit ─────────────────────────────────────────────────────


def test_run_approved_submit_blocks_on_mismatch(tmp_path: Path) -> None:
    sidecar, _ = _make_sidecar(tmp_path)
    # 篡改第一张图片
    prep_dir = tmp_path / "prep"
    (prep_dir / "01.png").write_bytes(b"tampered")

    r = sb.run_approved_submit(
        draft_sidecar=sidecar, subcommand="publish", project_dir=tmp_path
    )
    assert r.status == "failed"
    assert r.returncode is None
    assert "审批校验失败" in (r.error or "")
    # 未启动子进程 → 不写收据文件（可安全重新 approve）
    receipt_path = Path(str(sidecar) + ".receipt.json")
    assert not receipt_path.exists()


def test_run_approved_submit_no_auto_retry_on_begun(tmp_path: Path) -> None:
    sidecar, _ = _make_sidecar(tmp_path)
    # 预先植入 begun 收据
    sb.begin_receipt(sidecar)
    # 现在 verify 会通过（文件未改），但 begin 应拒绝
    r = sb.run_approved_submit(
        draft_sidecar=sidecar, subcommand="publish", project_dir=tmp_path
    )
    # begin_receipt 在 run_approved_submit 内部抛 RuntimeError → 会被外层
    # except Exception 捕获并记为 ambiguous
    assert r.status in {"ambiguous", "failed"}
    assert r.returncode is None


def test_run_approved_submit_builds_command_from_payload(tmp_path: Path) -> None:
    """验证通过校验后会构建命令；由于 project_dir 无 cli.py，子进程会失败，
    但子进程已启动 → 记为 ambiguous（click 可能已发生），而非 failed。"""
    sidecar, _payload = _make_sidecar(tmp_path)
    r = sb.run_approved_submit(
        draft_sidecar=sidecar, subcommand="publish", project_dir=tmp_path
    )
    # 无 cli.py → uv 报错，returncode 非 0；子进程已启动 → ambiguous
    assert r.status == "ambiguous"
    assert r.returncode is not None and r.returncode != 0
