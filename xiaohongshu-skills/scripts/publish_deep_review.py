"""深度解读发布：多金句卡片物料准备与已审批草稿提交。

工作流（staged-book，与 ``publish_draft.py`` 配合）：

1. ``--prepare <dir>`` —— 生成确切的标题/正文/标签/有序图片固化到该目录，
   随后用 ``publish_draft.py approve --draft <sidecar>`` 固化审批。
   不启动浏览器。
2. ``--approved-draft <sidecar>`` —— 提交已审批草稿；提交前本地校验文件
   哈希与审批一致，不一致则拒绝。
3. ``--preview-only`` —— 仅生成预览图片与正文预览，不发布、不启动浏览器。

直接发布路径已下线：交互式预览确认与 ``--no-confirm`` 绕过均已移除，
所有发布必须经由 ``--prepare`` → approve → ``--approved-draft`` 提交，
以防 agent 盲发。未指定上述任一模式时按错误退出并提示可用模式。

每张卡片是一句完整的金句（不再按 | 分行），同一帖子所有卡片使用同一模板。
"""

import argparse
import json
import os
import random
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
from gen_card_final import (
    make_main_card,
    make_question_card,
    make_quote_card,
)
from ledger import read_json_list, write_json_list
from paths import OUTPUT_DIR, PROJECT_DIR, PUBLISHED_BOOKS_FILE, ensure_output_dir
from title_utils import MAX_TITLE_LENGTH, calc_title_length

BOOKS_RECORD = PUBLISHED_BOOKS_FILE

TEMPLATES = ["dark", "dark", "white", "white", "warm"]
LAYOUTS = ["magazine", "chapter", "editorial"]
CONTENT_STRUCTURE_NAMES = [
    "book_reason_quotes",
    "question_first",
    "tags_first",
    "quotes_first",
    "dialogue_arc",
    "character_lens",
    "contrast_reflection",
]

QUOTE_OPEN = "「"
QUOTE_CLOSE = "」"

TITLE_PREFIXES = ["", "「", '"', "▎", "—— "]
TITLE_SUFFIXES = ["", "」", '"', "", ""]

REASON_PREFIXES = [""]
REASON_SUFFIXES = ["", "。", "✨"]

QUESTION_PREFIXES = [""]
QUESTION_SUFFIXES = [""]


def normalize_tags(tags: list[str]) -> list[str]:
    """Normalize tag input to unique ``#topic`` values accepted by the publisher."""
    normalized = []
    seen = set()
    for raw_tag in tags:
        tag = raw_tag.strip().lstrip("#").strip().removesuffix("[话题]#").strip()
        if not tag or tag in seen:
            continue
        normalized.append(f"#{tag}")
        seen.add(tag)
        if len(normalized) == 10:
            break
    return normalized


def load_published():
    return read_json_list(BOOKS_RECORD, allow_missing=True)


def is_published(book_name, records):
    return any(r.get("book_name") == book_name for r in records)


def classify_title_pattern(title: str) -> str:
    if "这句话" in title or "这段话" in title:
        return "quote_emotion"
    if "这本书" in title and ("让我" in title or "教会" in title):
        return "book_changed_me"
    if title.startswith("她") or "女孩" in title or "女人" in title:
        return "female_story"
    if "？" in title or "?" in title or title.startswith(("为什么", "如何", "谁")):
        return "question"
    if "不是" in title and "而是" in title:
        return "contrast"
    if title.startswith(("如果", "当", "读完")):
        return "scene_entry"
    return "declarative"


def _content_keywords(*parts: str) -> str:
    return " ".join(part or "" for part in parts)


def infer_content_profile(
    title: str,
    reason: str,
    quotes: list[str],
    question: str = "",
) -> str:
    text = _content_keywords(title, reason, " ".join(quotes), question)
    if any(k in text for k in ["爱", "恋", "想念", "情书", "婚姻", "告别", "温柔"]):
        return "intimate"
    if any(k in text for k in ["她", "女性", "女孩", "女人", "母亲", "人物", "命运"]):
        return "character"
    if any(k in text for k in ["不是", "而是", "困住", "自由", "标准", "选择", "人生"]):
        return "contrast"
    if quotes and sum(len(q) for q in quotes) / len(quotes) <= 14:
        return "quote_dense"
    if any(k in text for k in ["孤独", "内耗", "灵魂", "哲学", "意义", "精神"]):
        return "reflective"
    return "classic"


def _avoid_recent(candidates: list[str], recent: list[str], window: int = 2) -> list[str]:
    fresh = [item for item in candidates if item not in recent[-window:]]
    return fresh or candidates


def choose_visual_layout(
    records: list[dict],
    requested: str = "",
    title: str = "",
    reason: str = "",
    quotes: list[str] | None = None,
    question: str = "",
) -> str:
    if requested:
        return requested if requested in LAYOUTS else "magazine"
    recent = [r.get("visual_layout") for r in records[-6:] if r.get("visual_layout")]
    profile = infer_content_profile(title, reason, quotes or [], question)
    profile_layouts = {
        "intimate": ["editorial", "magazine", "chapter"],
        "character": ["editorial", "chapter", "magazine"],
        "contrast": ["chapter", "editorial", "magazine"],
        "quote_dense": ["editorial", "magazine", "chapter"],
        "reflective": ["editorial", "chapter", "magazine"],
        "classic": ["magazine", "editorial", "chapter"],
    }
    choices = _avoid_recent(profile_layouts.get(profile, LAYOUTS), recent)
    return random.choice(choices)


def choose_content_structure(
    records: list[dict],
    requested: str = "",
    title: str = "",
    reason: str = "",
    quotes: list[str] | None = None,
    question: str = "",
) -> str:
    if requested:
        return requested if requested in CONTENT_STRUCTURE_NAMES else "book_reason_quotes"
    recent = [r.get("content_structure") for r in records[-6:] if r.get("content_structure")]
    profile = infer_content_profile(title, reason, quotes or [], question)
    profile_structures = {
        "intimate": ["dialogue_arc", "question_first", "quotes_first"],
        "character": ["character_lens", "dialogue_arc", "book_reason_quotes"],
        "contrast": ["contrast_reflection", "question_first", "quotes_first"],
        "quote_dense": ["quotes_first", "tags_first", "book_reason_quotes"],
        "reflective": ["quotes_first", "contrast_reflection", "question_first"],
        "classic": ["book_reason_quotes", "question_first", "tags_first"],
    }
    choices = _avoid_recent(profile_structures.get(profile, CONTENT_STRUCTURE_NAMES), recent)
    return random.choice(choices)


def is_recent_title_pattern_repeated(title: str, records: list[dict], window: int = 3) -> bool:
    pattern = classify_title_pattern(title)
    recent = [
        r.get("title_pattern") or classify_title_pattern(r.get("title", ""))
        for r in records[-window:]
        if r.get("title") or r.get("title_pattern")
    ]
    return pattern in recent


def validate_deep_review_input(
    book_name: str,
    author: str,
    post_title: str,
    quotes: list[str],
    schedule_time: str = "",
) -> list[str]:
    """Return validation errors for a deep-review post."""
    errors = []
    if not book_name.strip():
        errors.append("书名不能为空")
    if not author.strip():
        errors.append("作者不能为空")
    if not post_title.strip():
        errors.append("标题不能为空")
    title_len = calc_title_length(post_title)
    if title_len > MAX_TITLE_LENGTH:
        errors.append(f"标题过长：{title_len}/{MAX_TITLE_LENGTH}")
    if len(quotes) < 6 or len(quotes) > 8:
        errors.append("深度解读需要 6-8 条金句")
    long_quotes = [q for q in quotes if calc_title_length(q) > 30]
    if long_quotes:
        errors.append(f"有 {len(long_quotes)} 条金句超过建议长度 30")
    if schedule_time and len(schedule_time) < 16:
        errors.append("定时时间格式应类似 2026-05-21T22:00:00")
    return errors


def _format_reason(reason: str) -> str:
    if any(prefix in reason for prefix in REASON_PREFIXES):
        return reason
    return f"{random.choice(REASON_PREFIXES)}{reason}"


def _format_question(question: str) -> str:
    if any(question.startswith(p) for p in QUESTION_PREFIXES):
        return question
    q_prefix = random.choice(QUESTION_PREFIXES)
    q_suffix = random.choice(QUESTION_SUFFIXES)
    if q_prefix and not q_prefix.isalpha():
        return f'{q_prefix}"{question}"{q_suffix}'
    return f"{q_prefix}{question}{q_suffix}"


def _build_content(
    book_name,
    author,
    reason,
    quotes,
    question,
    tags,
    structure_name: str = "",
):
    """构建帖子正文，每条摘录使用中文引号包裹，保持克制书摘感。"""
    tag_str = " ".join(normalize_tags(tags))
    reason_with_prefix = _format_reason(reason)
    question_formatted = _format_question(question)

    content_lines = []
    for q in quotes:
        content_lines.append(f"{QUOTE_OPEN}{q}{QUOTE_CLOSE}")

    structure = structure_name or random.choice(CONTENT_STRUCTURE_NAMES)
    if structure == "question_first":
        return (
            f"📖《{book_name}》- {author}\n{question_formatted}\n\n"
            + "\n".join(content_lines)
            + f"\n\n{reason_with_prefix}\n\n{tag_str}"
        )
    if structure == "tags_first":
        return (
            f"📖《{book_name}》- {author}\n\n"
            + "\n".join(content_lines)
            + f"\n\n{reason_with_prefix}\n{question_formatted}\n\n{tag_str}"
        )
    if structure == "quotes_first":
        return (
            "\n".join(content_lines)
            + f"\n\n📖《{book_name}》- {author}\n\n"
            + f"{reason_with_prefix}\n{question_formatted}\n\n{tag_str}"
        )
    if structure == "dialogue_arc":
        first = content_lines[0] if content_lines else ""
        rest = "\n".join(content_lines[1:])
        return (
            f"📖《{book_name}》- {author}\n\n"
            f"一开始我以为：{first}\n\n"
            f"后来才懂：\n{rest}\n\n"
            f"{reason_with_prefix}\n{question_formatted}\n\n{tag_str}"
        )
    if structure == "character_lens":
        return (
            f"📖《{book_name}》- {author}\n\n"
            f"如果只看故事，会错过这本书最痛的地方。\n\n"
            + "\n".join(content_lines)
            + f"\n\n{reason_with_prefix}\n{question_formatted}\n\n{tag_str}"
        )
    if structure == "contrast_reflection":
        midpoint = max(1, len(content_lines) // 2)
        before = "\n".join(content_lines[:midpoint])
        after = "\n".join(content_lines[midpoint:])
        return (
            f"📖《{book_name}》- {author}\n\n"
            f"读之前：\n{before}\n\n"
            f"读之后：\n{after}\n\n"
            f"{reason_with_prefix}\n{question_formatted}\n\n{tag_str}"
        )
    return (
        f"📖《{book_name}》- {author}\n{reason_with_prefix}\n\n"
        + "\n".join(content_lines)
        + f'\n\n💬"{question}"\n\n{tag_str}'
    )


def main():
    parser = argparse.ArgumentParser(description="深度解读发布书单帖子")
    # positionals 可选：--approved-draft 单独使用时从 sidecar 读取一切，
    # 无需书名/作者/标题。--prepare 路径仍需这些参数（下方校验）。
    parser.add_argument("book_name", nargs="?", default="", help="书名")
    parser.add_argument("author", nargs="?", default="", help="作者")
    parser.add_argument("title", nargs="?", default="", help="帖子标题（≤20字）")
    parser.add_argument(
        "--quotes",
        default="",
        help="金句列表，格式：每条金句之间用 || 分隔",
    )
    parser.add_argument("--reason", default="", help="推荐理由")
    parser.add_argument("--question", default="", help="互动提问")
    parser.add_argument("--tags", default="", help="标签，逗号分隔")
    parser.add_argument("--schedule-at", default="", help="定时发布时间（ISO8601）")
    parser.add_argument("--template", default="", help="指定模板（dark/white/warm），不指定则随机")
    parser.add_argument(
        "--layout",
        default="",
        help="指定版式（magazine/chapter/editorial），不指定则按文案自动选择",
    )
    parser.add_argument(
        "--content-structure",
        default="",
        help="指定正文结构，不指定则按文案自动选择并避开近期重复",
    )
    parser.add_argument(
        "--clean-media",
        action="store_true",
        help=(
            "提交成功后删除审批载荷中记录的媒体文件（01.png..NN.png 等）。"
            "注意：删除后图片无法按原样重新生成（模板/随机版式每次不同）。"
            "仅在 --approved-draft 提交成功时生效，与 --prepare 互斥。"
        ),
    )
    # ── 工作模式（互斥，必选其一） ──────────────────────────────────────
    # --prepare/--approved-draft 为 staged-book 工作流；--preview-only 为
    # 只读预览。三者互斥且必选其一：缺失或冲突均在解析阶段拒绝，早于任何
    # 浏览器启动或状态写入。直接发布路径已下线。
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
            "与 --prepare/--preview-only 互斥。"
        ),
    )
    mode.add_argument(
        "--preview-only",
        action="store_true",
        help="仅生成预览图片与正文预览，不发布、不启动浏览器",
    )

    args = parser.parse_args()

    quotes = [q.strip() for q in args.quotes.split("||") if q.strip()]

    tags = None
    if args.tags:
        tags = [t.strip() for t in args.tags.split(",")]

    # ensure_output_dir() 仅 --preview-only 需要（写入 OUTPUT_DIR/preview）。
    # --prepare 写调用方提供的目录；--approved-draft 由 ledger 自建父目录。
    if args.preview_only:
        ensure_output_dir()

    validation_errors = validate_deep_review_input(
        args.book_name,
        args.author,
        args.title,
        quotes,
        args.schedule_at,
    )
    if validation_errors and not args.approved_draft:
        # --prepare 与 --preview-only 都依赖书名/作者/标题/金句；
        # --approved-draft 从 sidecar 读取，跳过参数校验。
        print("❌ 发布参数不合法：")
        for error in validation_errors:
            print(f"  - {error}")
        sys.exit(2)

    template_names = {"warm": "暖米色", "dark": "暗夜金", "white": "极简白"}
    layout_names = {
        "magazine": "杂志封面",
        "chapter": "章节目录",
        "editorial": "文学内页",
    }

    # ── staged-book: --approved-draft 提交已审批草稿 ────────────────────
    if args.approved_draft:
        import staged_book

        # 从 sidecar 读取 meta，做 ledger 去重与快照
        try:
            meta = staged_book.load_meta_from_sidecar(args.approved_draft)
            approved = staged_book.load_approved_payload(args.approved_draft)
            if not meta or not meta.get("book_name") or not meta.get("author"):
                raise ValueError("确认稿缺少书名或作者，请先运行 --prepare")
        except (OSError, ValueError) as error:
            sys.exit(f"❌ {error}")
        records = load_published()
        if meta:
            book_name = meta.get("book_name", "")
            if book_name and is_published(book_name, records):
                print(f"❌ 《{book_name}》已发布过，拒绝提交")
                sys.exit(2)

        receipt = staged_book.run_approved_submit(
            draft_sidecar=args.approved_draft,
            subcommand="publish",
            project_dir=PROJECT_DIR,
        )

        # 仅在 succeeded 时更新本地 ledger（用 expected 快照防止并发覆盖）
        if receipt.status == "succeeded" and meta:
            from datetime import datetime
            from zoneinfo import ZoneInfo

            book_name = meta.get("book_name", "")
            author = meta.get("author", "")
            post_title = approved["title"]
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
                "book_name": book_name,
                "author": author,
                "title": post_title,
                "date": pub_date,
                "status": status,
                "scheduled_at": scheduled_at,
                "type": "deep_review",
                "visual_template": meta.get("visual_template", ""),
                "visual_layout": meta.get("visual_layout", ""),
                "content_structure": meta.get("content_structure", ""),
                "quotes": meta.get("quotes", []),
            }
            try:
                write_json_list(BOOKS_RECORD, [*records, new_record], expected=records)
            except Exception as e:  # ledger 写入失败不影响收据，但需提示
                print(f"⚠️  本地记录写入失败（提交已完成，需人工补记）: {e}")

        print(json.dumps(receipt.to_dict(), ensure_ascii=False, indent=2))
        if args.clean_media and receipt.status == "succeeded":
            removed = staged_book.clean_approved_media(approved, receipt)
            print(f"🧹 已清理 {removed} 个媒体文件（图片无法按原样重新生成）")
        sys.exit(0 if receipt.status == "succeeded" else 2)

    # ── staged-book: --prepare 仅准备物料 ──────────────────────────────
    if args.prepare:
        import staged_book

        if args.clean_media:
            print("❌ --clean-media 不能与 --prepare 同时使用")
            sys.exit(2)

        reason = args.reason or "用最深刻的文字触动灵魂，献给每一个在文字中寻找共鸣的人。"
        question = args.question or "哪一句话最打动你？"
        records = load_published()
        selected_template = args.template or random.choice(TEMPLATES)
        selected_layout = choose_visual_layout(
            records, args.layout, args.title, reason, quotes, question
        )
        selected_structure = choose_content_structure(
            records, args.content_structure, args.title, reason, quotes, question
        )
        final_tags = normalize_tags(
            tags or ["#读书", "#每日书摘", f"#{args.book_name}", f"#{args.author}"]
        )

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
            make_main_card(
                main_path,
                args.title,
                args.book_name,
                args.author,
                template=selected_template,
                layout=selected_layout,
            )
            image_paths.append(main_path)
            for i, quote in enumerate(quotes):
                p = os.path.join(str(staging_dir), f"quote_{i:02d}.png")
                make_quote_card(
                    p,
                    args.title,
                    args.book_name,
                    args.author,
                    quote,
                    template=selected_template,
                    layout=selected_layout,
                    index=i,
                )
                image_paths.append(p)
            q_path = os.path.join(str(staging_dir), "question.png")
            make_question_card(q_path, question, template=selected_template, layout=selected_layout)
            image_paths.append(q_path)

            content = _build_content(
                args.book_name,
                args.author,
                reason,
                quotes,
                question,
                final_tags,
                selected_structure,
            )

            prepared = staged_book.prepare_book_draft(
                prepare_dir,
                title=args.title,
                content=content,
                tags=final_tags,
                image_paths=image_paths,
                schedule_at=args.schedule_at or None,
                meta={
                    "book_name": args.book_name,
                    "author": args.author,
                    "quotes": quotes,
                    "visual_template": selected_template,
                    "visual_layout": selected_layout,
                    "content_structure": selected_structure,
                },
            )
        finally:
            # 只删除渲染临时子目录，绝不删 prepare_dir 本身。
            # 校验：staging_dir 必须是 prepare_dir 的真子目录。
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

    if args.preview_only:
        preview_dir = os.path.join(str(OUTPUT_DIR), "preview")
        os.makedirs(preview_dir, exist_ok=True)

        preview_layouts = [args.layout] if args.layout else LAYOUTS
        preview_templates = ["warm", "dark", "white"] if not args.template else [args.template]

        for layout_name in preview_layouts:
            for tpl_name in preview_templates:
                tpl_dir = os.path.join(preview_dir, f"{args.book_name}_{layout_name}_{tpl_name}")
                os.makedirs(tpl_dir, exist_ok=True)

                make_main_card(
                    os.path.join(tpl_dir, "0_main.png"),
                    args.title,
                    args.book_name,
                    args.author,
                    template=tpl_name,
                    layout=layout_name,
                )
                for i, quote in enumerate(quotes):
                    p = os.path.join(tpl_dir, f"{i + 1}_quote.png")
                    make_quote_card(
                        p,
                        args.title,
                        args.book_name,
                        args.author,
                        quote,
                        template=tpl_name,
                        layout=layout_name,
                        index=i,
                    )

                question = args.question or "哪一句话最打动你？"
                q_path = os.path.join(tpl_dir, f"{len(quotes) + 1}_question.png")
                make_question_card(q_path, question, template=tpl_name, layout=layout_name)

        for layout_name in preview_layouts:
            for tpl_name in preview_templates:
                tpl_dir = os.path.join(preview_dir, f"{args.book_name}_{layout_name}_{tpl_name}")
                layout_label = layout_names.get(layout_name, layout_name)
                template_label = template_names[tpl_name]
                print(f"\n🎨 {layout_label} / {template_label} 预览:")
                for fname in sorted(os.listdir(tpl_dir)):
                    print(f"  {os.path.join(tpl_dir, fname)}")

        print(f"\n✅ 预览图片已生成到: {preview_dir}")

        print("\n📝 正文预览:")
        reason = args.reason or "用最深刻的文字触动灵魂，献给每一个在文字中寻找共鸣的人。"
        question = args.question or "哪一句话最打动你？"
        records = load_published()
        selected_layout = args.layout or choose_visual_layout(
            records, "", args.title, reason, quotes, question
        )
        selected_structure = choose_content_structure(
            records, args.content_structure, args.title, reason, quotes, question
        )
        title_pattern = classify_title_pattern(args.title)
        print(f"🎯 内容画像: {infer_content_profile(args.title, reason, quotes, question)}")
        print(f"🎨 推荐版式: {layout_names.get(selected_layout, selected_layout)}")
        print(f"🧱 正文结构: {selected_structure}")
        print(f"🔤 标题句式: {title_pattern}")
        if is_recent_title_pattern_repeated(args.title, records):
            print("⚠️ 标题句式与近期发布重复，真实发布前建议改标题。")
        content = _build_content(
            args.book_name,
            args.author,
            reason,
            quotes,
            question,
            tags or ["#读书", f"#{args.book_name}", f"#{args.author}"],
            selected_structure,
        )
        print(content)
        return


if __name__ == "__main__":
    main()
