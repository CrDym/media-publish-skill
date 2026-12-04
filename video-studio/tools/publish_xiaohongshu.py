#!/usr/bin/env python3
"""小红书视频发布适配器（video-studio）。

薄适配层：解析参数、校验路径，调用同仓库 xiaohongshu-skills/scripts/cli.py
完成实际浏览器操作（通过 ``uv run --project`` 使用该项目的独立 venv）。

- 视频默认读取 ``episodes/<episode-id>/<episode-id>.mp4``（相对当前工作
  目录，即 ``video-studio/``）；可用 ``--video`` 显式指定。
- ``--title-file`` / ``--content-file`` 必填，内容通过文件传递。
- ``--tags`` 可多次；``--visibility``、``--schedule-at`` 可选。
- 必须显式选择模式：
    * ``--fill``    仅填写表单，不发布（需浏览器/登录）。
    * ``--publish`` 填写并点击发布（需浏览器/登录）。
    * 两者都不传   干运行：解析参数、校验文件，打印命令，不启动浏览器。
- 定时发布：底层 publish-video 的点击步骤不会按定时切换按钮文字，
  因此 ``--publish`` 与 ``--schedule-at`` 同时使用视为参数错误；
  请使用 ``--fill`` 填写（含定时）后人工点击「定时发布」按钮。
- 仅使用 Python 标准库；不修改书单工具；不声称笔记已上线。

退出码：0=成功，2=参数/校验错误，3=子进程调用失败。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

# 同级仓库目录；子进程在该目录下执行，复用其 venv
XHS_SKILLS_DIR = (Path(__file__).resolve().parents[2] / "xiaohongshu-skills").resolve()
XHS_CLI = XHS_SKILLS_DIR / "scripts" / "cli.py"
PUBLISH_DRAFT = XHS_SKILLS_DIR / "scripts" / "publish_draft.py"

DEFAULT_EPISODES_DIR = Path("episodes")
SUPPORTED_VISIBILITY = {"公开可见", "仅自己可见", "仅互关好友可见"}
EPISODE_ID_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")

EXIT_OK = 0
EXIT_ERROR = 2
EXIT_SUBPROCESS = 3


def _emit(data: dict, exit_code: int = EXIT_OK) -> None:
    import json

    print(json.dumps(data, ensure_ascii=False, indent=2))
    sys.exit(exit_code)


def _error(message: str, **extra: object) -> None:
    payload: dict = {"success": False, "error": message}
    payload.update(extra)
    _emit(payload, exit_code=EXIT_ERROR)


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


def _find_episode_dir(episode_id: str) -> Path | None:
    """Locate the directory containing this episode id.

    Supports both layouts:
    - Legacy ASCII: ``episodes/<id>/``（目录名与 id 相同）。
    - 中文目录名：``episodes/<任意目录>/episode.json``，其中 ``episode.json``
      的 ``id`` 字段与 ``episode_id`` 精确相等（不做子串匹配）。

    Missing 或匹配到多个目录时返回 ``None``，由调用方走原有校验报错路径。
    """
    episodes_dir = DEFAULT_EPISODES_DIR
    if not episodes_dir.is_absolute():
        episodes_dir = Path.cwd() / episodes_dir
    if not episodes_dir.is_dir():
        return None

    # 1) 旧的精确同名目录优先（ASCII 行为保持不变）
    legacy = episodes_dir / episode_id
    if legacy.is_dir():
        return legacy

    # 2) 否则在 episodes/<子目录>/episode.json 中按 id 字段精确匹配
    matches: list[Path] = []
    for child in episodes_dir.iterdir():
        if not child.is_dir():
            continue
        config = child / "episode.json"
        if not config.is_file():
            continue
        try:
            with config.open(encoding="utf-8") as fp:
                data = json.load(fp)
        except (OSError, json.JSONDecodeError):
            continue
        if data.get("id") == episode_id:
            matches.append(child)
    if len(matches) == 1:
        return matches[0]
    return None


def _resolve_video(args: argparse.Namespace) -> Path:
    if args.video:
        video = Path(args.video).expanduser()
    else:
        if not args.episode_id:
            _error("未提供 --video，且缺少 --episode-id 无法推导默认视频路径")
        if not EPISODE_ID_RE.fullmatch(args.episode_id):
            _error(
                f"--episode-id 格式非法（需匹配 [a-z0-9][a-z0-9-]{{0,47}}）: {args.episode_id}",
                episode_id=args.episode_id,
            )
        episode_dir = _find_episode_dir(args.episode_id)
        if episode_dir is None:
            _error(
                f"未找到 id 为 {args.episode_id} 的剧集目录：既无同名目录，"
                f"也未在 {DEFAULT_EPISODES_DIR}/<子目录>/episode.json 中精确匹配到该 id",
                episode_id=args.episode_id,
            )
        video = episode_dir / f"{args.episode_id}.mp4"
    if not video.is_absolute():
        video = Path.cwd() / video
    if not video.exists():
        _error(f"视频文件不存在: {video}", video_path=str(video))
    if not video.is_file():
        _error(f"视频路径不是文件: {video}", video_path=str(video))
    return video


def _validate_schedule(schedule_at: str | None) -> str | None:
    if not schedule_at:
        return None
    from datetime import datetime

    try:
        datetime.fromisoformat(schedule_at)
    except ValueError as e:
        _error(f"--schedule-at 格式错误（需 ISO8601）: {e}", schedule_at=schedule_at)
    return schedule_at


def _validate_visibility(visibility: str | None) -> str:
    if not visibility:
        return ""
    if visibility not in SUPPORTED_VISIBILITY:
        _error(
            f"不支持的可见范围: {visibility}，支持: {'、'.join(sorted(SUPPORTED_VISIBILITY))}",
            visibility=visibility,
        )
    return visibility


def _verify_against_draft(
    *,
    draft_path: Path,
    title_file: Path,
    content_file: Path,
    video: Path,
    tags: list[str],
    schedule_at: str | None,
    visibility: str,
    cover_path: Path | None = None,
) -> dict:
    """在 --fill/--publish 前校验当前物料与已审批 draft 一致。

    通过调用 ``publish_draft.py`` 的可导入 API 完成；不触发任何浏览器或上传
    动作。返回 draft 的 payload；不一致则 ``_error`` 退出。

    封面：适配器/cli 不上传封面，但若 draft 记录了封面且调用方提供了
    --cover，则校验当前封面文件哈希与审批一致；若 draft 记录了封面而
    调用方未提供 --cover，记 mismatch（封面是审批载荷的一部分）。
    """
    import importlib.util

    if not PUBLISH_DRAFT.exists():
        _error(f"未找到 publish_draft 助手: {PUBLISH_DRAFT}", draft=str(PUBLISH_DRAFT))
    spec = importlib.util.spec_from_file_location("_publish_draft", PUBLISH_DRAFT)
    if spec is None or spec.loader is None:
        _error("无法加载 publish_draft 模块", draft=str(PUBLISH_DRAFT))
    module = importlib.util.module_from_spec(spec)
    # 注册到 sys.modules，避免 Python 3.8 dataclasses 在未注册模块上失败
    sys.modules["_publish_draft"] = module
    spec.loader.exec_module(module)  # type: ignore[union-attr]

    if not draft_path.exists():
        _error(
            f"审批草稿不存在: {draft_path}。请先运行 publish_draft.py approve。",
            draft_path=str(draft_path),
        )

    result = module.verify_draft(draft_path)
    approved = result.payload
    mismatches = list(result.mismatches)

    # verify_draft 从 draft 记录的源文件路径重算 title/content 并比对；但适配器
    # 的 --title-file/--content-file 可能指向不同路径。为确保"适配器正在使用的
    # 文件"也与审批一致，额外按规范化值比对一次；若与已有 mismatch 标签重复则跳过。
    cur_title = module.normalize_title(Path(title_file).read_text(encoding="utf-8"))
    cur_content = module.normalize_content(Path(content_file).read_text(encoding="utf-8"))
    cur_tags = module.normalize_tags(tags)
    cur_visibility = module.normalize_visibility(visibility or "")
    cur_schedule = module.normalize_schedule(schedule_at)

    def _check(label: str, cur: object, exp: object) -> None:
        if cur != exp and not any(m.startswith(f"{label}:") for m in mismatches):
            mismatches.append(f"{label}: 审批={exp!r} 当前={cur!r}")

    _check("title", cur_title, approved.get("title", ""))
    _check("content", cur_content, approved.get("content", ""))
    _check("tags", cur_tags, approved.get("tags", []))
    _check("visibility", cur_visibility, approved.get("visibility", ""))
    _check("schedule_at", cur_schedule, approved.get("schedule_at"))

    # 媒体：适配器的 video 必须出现在 draft 的 media 列表中（按哈希）
    cur_video_hash = module._sha256(video)
    approved_hashes = {m["sha256"] for m in approved.get("media", [])}
    if cur_video_hash not in approved_hashes:
        mismatches.append(
            f"video.sha256: 当前视频哈希不在审批载荷中 ({video.name})"
        )

    # 封面：draft 记录了封面时，--cover 必须提供且哈希一致
    approved_cover = approved.get("cover")
    if approved_cover:
        if cover_path is None or not cover_path.exists():
            if not any(m.startswith("cover") for m in mismatches):
                mismatches.append(
                    "cover: 审批载荷记录了封面，但当前未提供 --cover 或文件不存在"
                )
        else:
            cur_cover_hash = module._sha256(cover_path)
            if cur_cover_hash != approved_cover["sha256"] and not any(
                m.startswith("cover") for m in mismatches
            ):
                mismatches.append(
                    f"cover.sha256: 审批={approved_cover['sha256'][:12]}… "
                    f"当前={cur_cover_hash[:12]}… ({cover_path.name})"
                )
    elif cover_path is not None:
        # draft 未记录封面但调用方提供了 --cover：仅提示，不算 mismatch
        # （封面是可选元数据；适配器不上传封面）
        pass

    if mismatches:
        _error(
            "当前物料与审批草稿不一致，已阻止 --fill/--publish。请先重新 approve。",
            mismatches=mismatches,
            draft_path=str(draft_path),
            hint="运行 publish_draft.py approve --draft ... 重新固化审批载荷。",
        )
    return approved


def _build_cmd(
    *,
    subcommand: str,
    title_file: Path,
    content_file: Path,
    video: Path,
    tags: list[str],
    schedule_at: str | None,
    visibility: str,
    bridge_url: str | None,
) -> list[str]:
    """构建 uv run 命令。--bridge-url 是 cli.py 的全局参数，须置于子命令之前。"""
    cmd: list[str] = ["uv", "run", "--project", str(XHS_SKILLS_DIR), "python", str(XHS_CLI)]
    if bridge_url:
        cmd.extend(["--bridge-url", bridge_url])
    cmd.append(subcommand)
    cmd.extend(["--title-file", str(title_file), "--content-file", str(content_file)])
    cmd.extend(["--video", str(video)])
    if tags:
        cmd.extend(["--tags", *tags])
    if schedule_at:
        cmd.extend(["--schedule-at", schedule_at])
    if visibility:
        cmd.extend(["--visibility", visibility])
    return cmd


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="publish_xiaohongshu",
        description=(
            "小红书视频发布适配器（video-studio）。"
            "默认干运行，需显式 --fill 或 --publish。"
        ),
    )
    p.add_argument("--title-file", required=True, help="标题文件路径（UTF-8）")
    p.add_argument("--content-file", required=True, help="正文文件路径（UTF-8）")
    p.add_argument(
        "--episode-id",
        help=(
            "剧集 ID（ASCII，用于稳定标识）。优先查找 episodes/<id>/；"
            "否则在 episodes/<任意中文目录>/episode.json 中按 id 字段精确匹配，"
            "再读取该目录下的 <id>.mp4"
        ),
    )
    p.add_argument("--video", help="显式视频文件路径；未传则按 --episode-id 推导")
    p.add_argument("--cover", help="封面图片路径（可选；适配器不上传封面，仅校验审批一致性）")
    p.add_argument("--tags", nargs="*", default=[], help="话题标签（可多次传入）")
    p.add_argument("--visibility", help="可见范围：公开可见|仅自己可见|仅互关好友可见")
    p.add_argument(
        "--schedule-at",
        help="定时发布时间（ISO8601）；不可与 --publish 同时使用，请配合 --fill",
    )
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--fill", action="store_true", help="仅填写表单，不发布")
    mode.add_argument("--publish", action="store_true", help="填写表单并点击发布")
    p.add_argument(
        "--draft",
        help=(
            "审批草稿 sidecar 路径（publish_draft.py approve 生成）。"
            "传入后，--fill/--publish 前会校验当前物料与审批载荷严格一致；"
            "干运行时可选，仅附加校验信息。"
        ),
    )
    p.add_argument("--bridge-url", help="Bridge server WebSocket 地址（cli.py 全局参数）")
    return p


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)

    if args.fill and args.publish:
        _error("--fill 与 --publish 互斥，请二选一")
    if args.publish and args.schedule_at:
        _error(
            "--publish 与 --schedule-at 不可同时使用：底层 publish-video 的点击步骤"
            "不会按定时切换按钮文字。请改用 --fill（填写含定时设置）后人工点击"
            "「定时发布」按钮。",
            hint="使用 --fill --schedule-at <时间> 填写表单，再人工点击「定时发布」。",
        )

    if not XHS_CLI.exists():
        _error(f"未找到 xiaohongshu-skills cli: {XHS_CLI}", xhs_cli=str(XHS_CLI))
    if not XHS_SKILLS_DIR.is_dir():
        _error(
            f"xiaohongshu-skills 目录不存在: {XHS_SKILLS_DIR}",
            xhs_skills_dir=str(XHS_SKILLS_DIR),
        )

    title_file = _resolve_existing_file(args.title_file, "标题")
    content_file = _resolve_existing_file(args.content_file, "正文")
    video = _resolve_video(args)
    cover_path: Path | None = None
    if args.cover:
        cover_path = _resolve_existing_file(args.cover, "封面")
    visibility = _validate_visibility(args.visibility)
    schedule_at = _validate_schedule(args.schedule_at)
    tags = list(args.tags or [])

    # ── 审批校验门 ─────────────────────────────────────────────────────
    # 真实 --fill/--publish 必须严格匹配已审批 draft；干运行不强制。
    draft_path = Path(args.draft).expanduser() if args.draft else None
    if draft_path and not draft_path.is_absolute():
        draft_path = Path.cwd() / draft_path

    approved_payload: dict | None = None
    if args.fill or args.publish:
        if draft_path is None:
            _error(
                "--fill/--publish 必须配合 --draft <审批草稿> 使用，"
                "以确保实际操作严格匹配审批载荷。",
                hint="先运行 publish_draft.py approve --draft ... 固化审批载荷。",
            )
        approved_payload = _verify_against_draft(
            draft_path=draft_path,
            title_file=title_file,
            content_file=content_file,
            video=video,
            tags=tags,
            schedule_at=schedule_at,
            visibility=visibility,
            cover_path=cover_path,
        )
        if args.publish and approved_payload.get("cover"):
            _error("自动提交不支持上传自制封面。请在创作者后台上传确认稿的封面后提交。")

    subcommand = "publish-video" if args.publish else "fill-publish-video"

    cmd = _build_cmd(
        subcommand=subcommand,
        title_file=title_file,
        content_file=content_file,
        video=video,
        tags=tags,
        schedule_at=schedule_at,
        visibility=visibility,
        bridge_url=args.bridge_url,
    )

    if not args.fill and not args.publish:
        # 干运行：不启动浏览器，不登录，不校验/继承 VIRTUAL_ENV
        draft_info: dict = {}
        if draft_path is not None:
            if draft_path.exists():
                import importlib.util

                spec = importlib.util.spec_from_file_location("_pd_verify", PUBLISH_DRAFT)
                module = importlib.util.module_from_spec(spec)
                assert spec is not None and spec.loader is not None
                sys.modules["_pd_verify"] = module
                spec.loader.exec_module(module)
                vr = module.verify_draft(draft_path)
                draft_info = {
                    "draft_path": str(draft_path),
                    "draft_verified": vr.success,
                    "draft_mismatches": vr.mismatches,
                }
            else:
                draft_info = {
                    "draft_path": str(draft_path),
                    "draft_verified": False,
                    "draft_mismatches": ["draft 文件不存在"],
                }
        _emit(
            {
                "success": True,
                "status": "dry_run",
                "mode": "dry_run",
                "message": "干运行：参数与文件校验通过，未启动浏览器，未登录，未上传。",
                "validated": {
                    "title_file": str(title_file),
                    "content_file": str(content_file),
                    "video_path": str(video),
                    "tags": tags,
                    "visibility": visibility or "公开可见（默认）",
                    "schedule_at": schedule_at,
                },
                "command": cmd,
                "cwd": str(XHS_SKILLS_DIR),
                "draft": draft_info if draft_info else None,
                "hint": "请添加 --fill（仅填写）或 --publish（填写并发布）执行实际操作。",
            },
            exit_code=EXIT_OK,
        )

    # 实际执行：uv run --project 使用 xiaohongshu-skills 的独立 venv。
    # 清理 VIRTUAL_ENV，避免 uv 受无关环境影响；
    # 清理 __PYVENV_LAUNCHER__：macOS 下父进程的系统 python3 会设置该变量，
    # 导致子进程的 venv python 重新执行到系统解释器并丢失 venv 站点包。
    # 审批校验已在上方完成（approved_payload 非空），此处严格匹配审批后执行。
    run_env = {
        k: v
        for k, v in os.environ.items()
        if k not in {"VIRTUAL_ENV", "__PYVENV_LAUNCHER__"}
    }

    # --publish（会点击发布按钮）用 begin/finish 收据包裹，确保排他性与
    # 可追溯；子进程启动后任何非 0 结果都记为 ambiguous（click 可能已发生）。
    # --fill 不点击发布，无需收据。
    if args.publish and draft_path is not None:
        import importlib.util

        # staged_book 在同目录；加载它复用 begin_receipt/finish_receipt
        staged_path = PUBLISH_DRAFT.parent / "staged_book.py"
        spec2 = importlib.util.spec_from_file_location("_sb_staged", staged_path)
        sbook = importlib.util.module_from_spec(spec2)
        assert spec2 is not None and spec2.loader is not None
        sys.modules["_sb_staged"] = sbook
        spec2.loader.exec_module(sbook)
        try:
            receipt, receipt_path = sbook.begin_receipt(draft_path)
        except RuntimeError as e:
            _emit(
                {
                    "success": False,
                    "status": "ambiguous",
                    "error": str(e),
                    "draft_path": str(draft_path),
                },
                exit_code=EXIT_SUBPROCESS,
            )
        proc = subprocess.run(
            cmd, cwd=str(XHS_SKILLS_DIR), env=run_env, capture_output=True, text=True
        )
        # returncode==0 → succeeded；非 0 → ambiguous（click 可能已发生）
        finished = sbook.finish_receipt(
            receipt,
            receipt_path,
            returncode=proc.returncode,
            stdout=proc.stdout,
            stderr=proc.stderr,
        )
        _emit(
            {
                "success": finished.status == "succeeded",
                "status": finished.status,
                "returncode": finished.returncode,
                "receipt_path": str(receipt_path),
                "draft_path": str(draft_path),
                "stdout": finished.stdout,
                "stderr": finished.stderr,
                "message": (
                    "发布已提交（succeeded）。"
                    if finished.status == "succeeded"
                    else "发布结果不确定（ambiguous），需人工核查浏览器。"
                ),
            },
            exit_code=EXIT_OK if finished.status == "succeeded" else EXIT_SUBPROCESS,
        )

    proc = subprocess.run(cmd, cwd=str(XHS_SKILLS_DIR), env=run_env)
    sys.exit(EXIT_OK if proc.returncode == 0 else EXIT_SUBPROCESS)


if __name__ == "__main__":
    main()
