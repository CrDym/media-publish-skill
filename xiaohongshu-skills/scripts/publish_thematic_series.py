"""主题系列发布：同一主题跨书串联物料准备与已审批草稿提交。

工作流（staged-book，与 ``publish_draft.py`` 配合）：

1. ``--prepare <dir>`` —— 生成确切的标题/正文/标签/有序图片固化到该目录，
   随后用 ``publish_draft.py approve --draft <sidecar>`` 固化审批。
   不启动浏览器。
2. ``--approved-draft <sidecar>`` —— 提交已审批草稿；提交前本地校验文件
   哈希与审批一致，不一致则拒绝。

直接发布路径已下线：交互式预览确认与 ``--no-confirm`` 绕过均已移除，
所有发布必须经由 ``--prepare`` → approve → ``--approved-draft`` 提交，
以防 agent 盲发。未指定上述任一模式时按错误退出并提示可用模式。

每张卡片是同一主题下不同书的金句，
如「文学作品中的意难平」，每张卡片来自不同的书。
"""

import argparse
import os
import random
import sys

sys.path.insert(0, os.path.dirname(__file__))
from gen_card_final import (
    make_question_card,
    make_quote_card,
    make_theme_main_card,
)
from ledger import read_json_list, write_json_list
from paths import PROJECT_DIR, PUBLISHED_BOOKS_FILE
from title_utils import MAX_TITLE_LENGTH, calc_title_length

BOOKS_RECORD = PUBLISHED_BOOKS_FILE

TEMPLATES = ["dark", "dark", "white", "white", "warm"]


def _theme_tagline(theme):
    """根据主题返回主图的副标题"""
    taglines = {
        "意难平": "那些让人心碎的文字",
        "孤独": "一个人的夜里，学会和自己相处",
        "成长": "每个人都在失去中长大",
        "爱情": "爱而不得，是常态",
        "原生家庭": "有些人用童年治愈一生，有些人用一生治愈童年",
        "自我认知": "认识自己，是最难的事",
    }
    return taglines.get(theme, "文字里的共鸣")


def load_published():
    return read_json_list(BOOKS_RECORD, allow_missing=True)


def is_theme_published(theme: str, records: list[dict]) -> bool:
    return any(r.get("type") == "thematic_series" and r.get("theme") == theme for r in records)


def validate_thematic_input(
    theme: str,
    quotes: list[tuple[str, str, str]],
    schedule_time: str = "",
) -> list[str]:
    """Return validation errors for a thematic-series post."""
    errors = []
    if not theme.strip():
        errors.append("主题不能为空")
    title_len = calc_title_length(theme)
    if title_len > MAX_TITLE_LENGTH:
        errors.append(f"主题标题过长：{title_len}/{MAX_TITLE_LENGTH}")
    if len(quotes) < 3:
        errors.append("主题系列至少需要 3 条金句")
    for idx, (book, author, quote) in enumerate(quotes, 1):
        if not book or not author or not quote:
            errors.append(f"第 {idx} 条金句缺少书名、作者或内容")
    if schedule_time and len(schedule_time) < 16:
        errors.append("定时时间格式应类似 2026-05-21T22:00:00")
    return errors


def main():
    parser = argparse.ArgumentParser(description="主题系列发布")
    # positional 可选：--approved-draft 单独使用时从 sidecar 读取一切
    parser.add_argument("theme", nargs="?", default="", help="主题名称，如 意难平")
    parser.add_argument(
        "--quotes",
        default="",
        help="金句列表，格式：书名:作者:金句内容||书名:作者:金句内容\n"
        "示例：倾城之恋:张爱玲:因为懂得，所以慈悲||围城:钱钟书:婚姻是围城||活着:余华:人是为活着本身而活着",
    )
    parser.add_argument("--tags", default="", help="标签，逗号分隔")
    parser.add_argument("--schedule-at", default="", help="定时发布时间（ISO8601）")
    parser.add_argument("--question", default="", help="互动提问（默认自动生成）")
    parser.add_argument(
        "--template",
        choices=["warm", "dark", "white"],
        default="",
        help="指定视觉配色，不指定则随机",
    )
    parser.add_argument(
        "--clean-media",
        action="store_true",
        help=(
            "提交成功后删除审批载荷中记录的媒体文件（01.png..NN.png 等）。"
            "注意：删除后图片无法按原样重新生成（模板/随机配色每次不同）。"
            "仅在 --approved-draft 提交成功时生效，与 --prepare 互斥。"
        ),
    )

    # ── 工作模式（互斥，必选其一） ──────────────────────────────────────
    # --prepare/--approved-draft 为 staged-book 工作流。两者互斥且必选其一：
    # 缺失或冲突均在解析阶段拒绝，早于任何浏览器启动或状态写入。
    # 直接发布路径已下线。
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--prepare",
        default="",
        help=(
            "仅准备物料，不发布：把确切的标题/正文/标签/有序图片固化到该目录，"
            "随后用 publish_draft.py approve --draft <sidecar> 固化审批，"
            "再用 --approved-draft <sidecar> 提交。不启动浏览器。"
        ),
    )
    mode.add_argument(
        "--approved-draft",
        default="",
        help=(
            "提交已审批草稿：跳过重新生成，使用 sidecar 记录的确切文件提交。"
            "提交前会本地校验文件哈希与审批一致；不一致则拒绝。"
            "与 --prepare 互斥。"
        ),
    )

    args = parser.parse_args()

    # 解析金句
    quotes = []
    if args.quotes:
        for item in args.quotes.split("||"):
            parts = item.split(":")
            if len(parts) >= 3:
                book = parts[0].strip()
                author = parts[1].strip()
                quote = ":".join(parts[2:]).strip()
                quotes.append((book, author, quote))

    tags = None
    if args.tags:
        tags = [t.strip() for t in args.tags.split(",")]

    # --prepare 写调用方提供的目录；--approved-draft 由 ledger 自建父目录。
    # 两者均不写 OUTPUT_DIR，故无需 ensure_output_dir()。

    validation_errors = validate_thematic_input(args.theme, quotes, args.schedule_at)
    if validation_errors and not args.approved_draft:
        # --prepare 依赖主题/金句；--approved-draft 从 sidecar 读取，跳过参数校验。
        print("❌ 发布参数不合法：")
        for error in validation_errors:
            print(f"  - {error}")
        sys.exit(2)

    # ── staged-book: --approved-draft 提交已审批草稿 ────────────────────
    if args.approved_draft:
        import json

        import staged_book

        # 从 sidecar 读取 meta，做 ledger 去重
        try:
            meta = staged_book.load_meta_from_sidecar(args.approved_draft)
            approved = staged_book.load_approved_payload(args.approved_draft)
            if not meta or not meta.get("theme"):
                raise ValueError("确认稿缺少主题，请先运行 --prepare")
        except (OSError, ValueError) as error:
            sys.exit(f"❌ {error}")
        records = load_published()
        if meta:
            theme = meta.get("theme", "")
            if theme and is_theme_published(theme, records):
                print(f"❌ 主题「{theme}」已发布过，拒绝提交")
                sys.exit(2)

        receipt = staged_book.run_approved_submit(
            draft_sidecar=args.approved_draft,
            subcommand="publish",
            project_dir=PROJECT_DIR,
        )

        # 仅在 succeeded 时更新本地 ledger
        if receipt.status == "succeeded" and meta:
            from datetime import datetime
            from zoneinfo import ZoneInfo

            theme = meta.get("theme", "")
            schedule_at = approved.get("schedule_at")
            pub_date = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
            status = "提交待核对"
            scheduled_at = None
            if schedule_at:
                pub_date = (
                    datetime.fromisoformat(schedule_at)
                    .astimezone(ZoneInfo("Asia/Shanghai"))
                    .date()
                    .isoformat()
                )
                scheduled_at = schedule_at
            new_record = {
                "theme": theme,
                "title": approved["title"],
                "quotes": meta.get("quotes", []),
                "date": pub_date,
                "status": status,
                "scheduled_at": scheduled_at,
                "type": "thematic_series",
                "visual_template": meta.get("visual_template", ""),
            }
            try:
                write_json_list(BOOKS_RECORD, [*records, new_record], expected=records)
            except Exception as e:
                print(f"⚠️  本地记录写入失败（提交已完成，需人工补记）: {e}")

        print(json.dumps(receipt.to_dict(), ensure_ascii=False, indent=2))
        if args.clean_media and receipt.status == "succeeded":
            removed = staged_book.clean_approved_media(approved, receipt)
            print(f"🧹 已清理 {removed} 个媒体文件（图片无法按原样重新生成）")
        sys.exit(0 if receipt.status == "succeeded" else 2)

    # ── staged-book: --prepare 仅准备物料 ──────────────────────────────
    if args.prepare:
        import json
        from pathlib import Path

        import staged_book

        if args.clean_media:
            print("❌ --clean-media 不能与 --prepare 同时使用")
            sys.exit(2)

        question = args.question or "你读过其中哪本书？哪一句最戳你？"
        final_tags = tags or ["#读书", "#每日书摘", f"#{args.theme}"]
        # normalize via publish_deep_review's normalize_tags (shared semantics)
        from publish_deep_review import normalize_tags as _norm_tags

        final_tags = _norm_tags(final_tags)

        selected_template = args.template or random.choice(TEMPLATES)
        prepare_dir = Path(args.prepare).expanduser()
        prepare_dir.mkdir(parents=True, exist_ok=True)

        # 卡片先渲染到 prepare_dir 内的临时子目录，再由 prepare_book_draft
        # 复制为 01.png..NN.png；避免在 prepare_dir 留下 main.png/quote_*.png/
        # question.png 等重复文件名。渲染完成后删除该子目录（finally）。
        import shutil
        import tempfile

        staging_dir = Path(
            tempfile.mkdtemp(prefix=".render-", dir=str(prepare_dir))
        )
        image_paths: list[str] = []
        try:
            main_path = os.path.join(str(staging_dir), "main.png")
            make_theme_main_card(
                main_path, args.theme, _theme_tagline(args.theme), template=selected_template
            )
            image_paths.append(main_path)
            for i, (book, author, quote) in enumerate(quotes):
                p = os.path.join(str(staging_dir), f"quote_{i:02d}.png")
                make_quote_card(p, args.theme, book, author, quote, template=selected_template)
                image_paths.append(p)
            q_path = os.path.join(str(staging_dir), "question.png")
            make_question_card(q_path, question, template=selected_template)
            image_paths.append(q_path)

            quotes_text = ""
            for book, author, quote in quotes:
                quotes_text += f"📖《{book}》- {author}\n🌿 {quote}\n\n"
            content = f'{args.theme}\n\n{quotes_text}\n💬"{question}"\n\n{" ".join(final_tags)}'

            prepared = staged_book.prepare_book_draft(
                prepare_dir,
                title=args.theme,
                content=content,
                tags=final_tags,
                image_paths=image_paths,
                schedule_at=args.schedule_at or None,
                meta={
                    "theme": args.theme,
                    "quotes": [{"book": b, "author": a, "quote": q} for b, a, q in quotes],
                    "visual_template": selected_template,
                },
            )
        finally:
            # 只删除渲染临时子目录，绝不删 prepare_dir 本身。
            try:
                _is_sub = (
                    staging_dir.resolve().is_relative_to(prepare_dir.resolve())
                    and staging_dir.resolve() != prepare_dir.resolve()
                )
            except AttributeError:  # py<3.9 fallback（不应触发）
                _is_sub = str(staging_dir.resolve()).startswith(
                    str(prepare_dir.resolve())
                ) and staging_dir.resolve() != prepare_dir.resolve()
            if _is_sub and staging_dir.exists():
                shutil.rmtree(staging_dir, ignore_errors=True)
        print(json.dumps(prepared.to_dict(), ensure_ascii=False, indent=2))
        print(
            "\n下一步：publish_draft.py approve"
            f" --draft <sidecar> --title-file {prepared.title_file}"
            f" --content-file {prepared.content_file}"
            f" --tags-file {prepared.tags_file}"
            f" --media {' '.join(str(p) for p in prepared.media_files)}"
            + (f" --schedule-at {args.schedule_at}" if args.schedule_at else "")
        )
        return


if __name__ == "__main__":
    main()
