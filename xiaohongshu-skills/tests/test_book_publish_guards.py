from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from publish_deep_review import (
    _build_content,
    choose_content_structure,
    choose_visual_layout,
    classify_title_pattern,
    infer_content_profile,
    normalize_tags,
    validate_deep_review_input,
)
from publish_thematic_series import is_theme_published, validate_thematic_input
from staged_book import SubmitReceipt, clean_approved_media
from xhs.errors import CDPError
from xhs.publish import _navigate_to_publish_page


def test_deep_review_accepts_expected_shape() -> None:
    errors = validate_deep_review_input(
        "倾城之恋",
        "张爱玲",
        "因为懂得，所以慈悲",
        [
            "因为懂得，所以慈悲",
            "你年轻么？不要紧",
            "人生最大的幸福，是发现自己爱的人正好也爱着自己",
            "流苏到了这一步，反而懒得哭了",
            "香港的陷落成全了她",
            "传奇里的倾城倾国的人大抵如此",
        ],
    )

    assert errors == []


def test_deep_review_rejects_bad_quote_count_and_long_title() -> None:
    errors = validate_deep_review_input(
        "倾城之恋",
        "张爱玲",
        "这个标题真的太长太长太长太长太长太长太长了",
        ["因为懂得，所以慈悲"],
    )

    assert "深度解读需要 6-8 条金句" in errors
    assert any(error.startswith("标题过长") for error in errors)


def test_thematic_input_requires_at_least_three_quotes() -> None:
    errors = validate_thematic_input("孤独", [("百年孤独", "马尔克斯", "生命中所有的灿烂")])

    assert "主题系列至少需要 3 条金句" in errors


def test_theme_duplicate_detection() -> None:
    records = [
        {"type": "deep_review", "book_name": "活着"},
        {"type": "thematic_series", "theme": "孤独"},
    ]

    assert is_theme_published("孤独", records)
    assert not is_theme_published("成长", records)


def test_title_pattern_classification_detects_common_repeats() -> None:
    assert classify_title_pattern("毛姆这句话让我清醒") == "quote_emotion"
    assert classify_title_pattern("这本书让我不再内耗") == "book_changed_me"
    assert classify_title_pattern("她终于不再讨好所有人") == "female_story"
    assert classify_title_pattern("为什么越长大越孤独？") == "question"
    assert classify_title_pattern("自由不是逃离，而是选择") == "contrast"


def test_content_profile_drives_layout_away_from_recent() -> None:
    records = [
        {"visual_layout": "editorial"},
        {"visual_layout": "magazine"},
    ]

    layout = choose_visual_layout(
        records,
        title="爱情不是答案",
        reason="这本书写尽婚姻里的告别与想念",
        quotes=["爱不是占有", "温柔也会让人疼"],
        question="你会为了爱改变自己吗？",
    )

    assert layout == "chapter"


def test_content_structure_selection_avoids_recent_profile_choices() -> None:
    records = [
        {"content_structure": "dialogue_arc"},
        {"content_structure": "question_first"},
    ]

    structure = choose_content_structure(
        records,
        title="她终于看见自己",
        reason="女性命运和人物困境很强",
        quotes=["她不再沉默", "命运逼她醒来"],
    )

    assert structure in {"character_lens", "book_reason_quotes"}
    assert structure != "question_first"


def test_infer_content_profile_handles_short_quote_posts() -> None:
    assert infer_content_profile("六个短句读懂人生", "", ["心要自由", "人要清醒"]) in {
        "contrast",
        "quote_dense",
    }


def test_deep_review_content_uses_clean_quote_prefixes() -> None:
    content = _build_content(
        "外婆的道歉信",
        "弗雷德里克·巴克曼",
        "适合那些一直等一句道歉的人收藏。",
        ["有些爱来得笨拙", "大人也会犯错"],
        "你有没有一直等不到的一句道歉？",
        ["#读书"],
        "character_lens",
    )

    assert "\n「有些爱来得笨拙」" in content
    assert "\n「大人也会犯错」" in content
    assert "\n· " not in content
    assert "🌿" not in content
    assert "💭" not in content
    assert "💬" not in content


def test_normalize_tags_adds_hash_deduplicates_and_limits_to_ten() -> None:
    tags = normalize_tags(
        ["读书", "#每日书摘", "#读书", "长安的荔枝[话题]#"] + [f"标签{i}" for i in range(20)]
    )

    assert tags[:3] == ["#读书", "#每日书摘", "#长安的荔枝"]
    assert len(tags) == 10
    assert all(tag.startswith("#") for tag in tags)


def test_deep_review_content_normalizes_bare_tags() -> None:
    content = _build_content(
        "长安的荔枝",
        "马伯庸",
        "写透普通人在荒唐差事里的坚持。",
        ["一颗荔枝，压弯一个小吏"],
        "你接过最荒唐的任务是什么？",
        ["读书", "#职场", "马伯庸"],
        "book_reason_quotes",
    )

    assert content.endswith("#读书 #职场 #马伯庸")


def test_tags_first_structure_keeps_extractable_tags_on_last_line() -> None:
    content = _build_content(
        "长安的荔枝",
        "马伯庸",
        "写透普通人在荒唐差事里的坚持。",
        ["一颗荔枝，压弯一个小吏"],
        "你接过最荒唐的任务是什么？",
        ["读书", "职场"],
        "tags_first",
    )

    assert content.splitlines()[-1] == "#读书 #职场"


def test_publish_command_passes_normalized_tags_to_cli() -> None:
    # 直接发布路径已下线；staged 提交由 staged_book.build_publish_command
    # 基于 sidecar 构建命令（其行为由 tests/test_staged_book.py 覆盖）。
    # 这里改为回归：normalized 标签仍可由 _build_content 写入正文末行，
    # 确保 staged 准备阶段产出的正文带规范化标签。
    content = _build_content(
        "长安的荔枝",
        "马伯庸",
        "写透普通人在荒唐差事里的坚持。",
        ["一颗荔枝，压弯一个小吏"],
        "你接过最荒唐的任务是什么？",
        ["读书", "#职场", "马伯庸"],
        "book_reason_quotes",
    )

    assert content.endswith("#读书 #职场 #马伯庸")


@pytest.mark.parametrize(
    ("module", "extra_argv"),
    [
        # 缺失工作模式：deep_review
        (
            "publish_deep_review",
            ["倾城之恋", "张爱玲", "标题", "--quotes", "q1||q2||q3||q4||q5||q6"],
        ),
        # 缺失工作模式：thematic
        (
            "publish_thematic_series",
            ["意难平", "--quotes", "a:b:c||d:e:f||g:h:i"],
        ),
        # deep_review: --preview-only 与 --approved-draft 互斥
        (
            "publish_deep_review",
            [
                "倾城之恋",
                "张爱玲",
                "标题",
                "--quotes",
                "q1||q2||q3||q4||q5||q6",
                "--preview-only",
                "--approved-draft",
                "APPROVED",
            ],
        ),
        # deep_review: --preview-only 与 --prepare 互斥
        (
            "publish_deep_review",
            [
                "倾城之恋",
                "张爱玲",
                "标题",
                "--quotes",
                "q1||q2||q3||q4||q5||q6",
                "--preview-only",
                "--prepare",
                "PREPARE",
            ],
        ),
        # deep_review: --prepare 与 --approved-draft 互斥
        (
            "publish_deep_review",
            [
                "倾城之恋",
                "张爱玲",
                "标题",
                "--quotes",
                "q1||q2||q3||q4||q5||q6",
                "--prepare",
                "PREPARE",
                "--approved-draft",
                "APPROVED",
            ],
        ),
        # thematic: --prepare 与 --approved-draft 互斥
        (
            "publish_thematic_series",
            [
                "意难平",
                "--quotes",
                "a:b:c||d:e:f||g:h:i",
                "--prepare",
                "PREPARE",
                "--approved-draft",
                "APPROVED",
            ],
        ),
    ],
    ids=[
        "deep-missing-mode",
        "thematic-missing-mode",
        "deep-preview-approved-conflict",
        "deep-preview-prepare-conflict",
        "deep-prepare-approved-conflict",
        "thematic-prepare-approved-conflict",
    ],
)
def test_invalid_mode_rejected_before_browser_or_writes(
    monkeypatch, tmp_path, module: str, extra_argv: list[str]
) -> None:
    """缺失或冲突的工作模式必须在 argparse 解析阶段被拒绝（exit 2），
    早于任何浏览器启动、提交或文件写入。

    用 tmp_path 占位 PREPARE/APPROVED 标记，避免真实路径副作用；这些路径
    在冲突/缺失场景下根本不会被读取——argparse 先于 main 主体退出。
    """
    main_mod = __import__(module)
    prepare_path = str(tmp_path / "prepare_dir")
    approved_path = str(tmp_path / "draft.json")
    argv = [
        s.replace("PREPARE", prepare_path).replace("APPROVED", approved_path) for s in extra_argv
    ]

    monkeypatch.setattr(sys, "argv", [module, *argv])

    with pytest.raises(SystemExit) as exc:
        main_mod.main()

    # argparse 解析错误（缺失/互斥）一律 exit 2。
    assert exc.value.code == 2
    # 解析阶段拒绝：不应创建任何占位文件或目录。
    assert not (tmp_path / "prepare_dir").exists()
    assert not (tmp_path / "draft.json").exists()


class _PublishPageReadyAfterTimeout:
    def __init__(
        self,
        failed_readiness_checks: int = 0,
        initial_ready_checks: list[bool] | None = None,
    ) -> None:
        self.calls: list[str] = []
        self.failed_readiness_checks = failed_readiness_checks
        self.initial_ready_checks = initial_ready_checks or []

    def navigate(self, url: str, timeout: float = 90.0) -> None:
        self.calls.append(f"navigate:{url}")
        raise CDPError("Bridge 错误: 页面加载超时")

    def wait_for_load(self, timeout: float = 60.0) -> None:
        self.calls.append(f"wait_for_load:{timeout}")

    def wait_dom_stable(self, timeout: float = 10.0, interval: float = 0.5) -> None:
        self.calls.append("wait_dom_stable")

    def evaluate(self, expression: str, timeout: float = 30.0) -> bool:
        self.calls.append(f"evaluate:{timeout}")
        if self.initial_ready_checks:
            return self.initial_ready_checks.pop(0)
        if self.failed_readiness_checks:
            self.failed_readiness_checks -= 1
            raise CDPError("无法连接到 bridge server（ws://localhost:9333）: timed out")
        return True


def test_publish_navigation_continues_when_bridge_timeout_but_page_ready() -> None:
    page = _PublishPageReadyAfterTimeout(initial_ready_checks=[False])

    _navigate_to_publish_page(page)  # type: ignore[arg-type]

    assert any(call.startswith("evaluate:") for call in page.calls)
    assert "wait_dom_stable" in page.calls


def test_publish_navigation_retries_readiness_after_bridge_connection_timeout() -> None:
    page = _PublishPageReadyAfterTimeout(
        failed_readiness_checks=1,
        initial_ready_checks=[False],
    )

    _navigate_to_publish_page(page)  # type: ignore[arg-type]

    assert page.calls.count("evaluate:10.0") == 3
    assert "wait_dom_stable" in page.calls


def test_publish_navigation_skips_reload_when_already_on_publish_page() -> None:
    page = _PublishPageReadyAfterTimeout()

    _navigate_to_publish_page(page)  # type: ignore[arg-type]

    assert not any(call.startswith("navigate:") for call in page.calls)
    assert not any(call.startswith("wait_for_load:") for call in page.calls)


# ─── --prepare 不留重复图片（STEP 1） ────────────────────────────────────────


def test_deep_review_prepare_leaves_only_numbered_media(tmp_path: Path) -> None:
    """--prepare 后目录只含 01.png..NN.png + 文本/json，无 main.png/quote_*.png/question.png 残留。

    通过 subprocess 运行真实脚本，但所有外部路径（输出目录/已发布书单）隔离到
    tmp_path。渲染使用真实 PIL（离线，无浏览器）。
    """
    import subprocess

    prepare_dir = tmp_path / "prepare"
    env = {
        **os.environ,
        "XHS_OUTPUT_DIR": str(tmp_path / "xhs_output"),
        "XHS_PUBLISHED_BOOKS_FILE": str(tmp_path / "published_books.json"),
    }
    quotes = "||".join(f"金句{i}" for i in range(6))
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS_DIR / "publish_deep_review.py"),
            "倾城之恋",
            "张爱玲",
            "因为懂得",
            "--quotes",
            quotes,
            "--prepare",
            str(prepare_dir),
            "--template",
            "warm",
            "--layout",
            "magazine",
            "--content-structure",
            "book_reason_quotes",
        ],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr

    names = set(p.name for p in prepare_dir.iterdir())
    # 必须有编号图片（main + 6 quotes + question = 8 张 → 01..08）
    numbered = sorted(n for n in names if n.endswith(".png") and n[:2].isdigit())
    assert len(numbered) == 8
    # 文本与 meta
    assert {"title.txt", "content.txt", "tags.txt", "meta.json"} <= names
    # 关键：不应留下原始命名
    assert "main.png" not in names
    assert "question.png" not in names
    assert not any(n.startswith("quote_") for n in names)
    # 不应留下 .render-* 临时子目录
    leftovers = [n for n in names if n.startswith(".render-")]
    assert leftovers == []
    # 也不应有任何子目录
    subdirs = [p for p in prepare_dir.iterdir() if p.is_dir()]
    assert subdirs == []


def test_thematic_prepare_leaves_only_numbered_media(tmp_path: Path) -> None:
    """主题系列 --prepare 同样只留下编号图片。"""
    import subprocess

    prepare_dir = tmp_path / "prepare"
    env = {
        **os.environ,
        "XHS_OUTPUT_DIR": str(tmp_path / "xhs_output"),
        "XHS_PUBLISHED_BOOKS_FILE": str(tmp_path / "published_books.json"),
    }
    quotes = (
        "百年孤独:马尔克斯:生命中所有的灿烂"
        "||围城:钱钟书:城外的人想冲进去"
        "||活着:余华:人是为活着本身而活着"
    )
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS_DIR / "publish_thematic_series.py"),
            "意难平",
            "--quotes",
            quotes,
            "--prepare",
            str(prepare_dir),
            "--template",
            "warm",
        ],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr

    names = set(p.name for p in prepare_dir.iterdir())
    numbered = sorted(n for n in names if n.endswith(".png") and n[:2].isdigit())
    # main + 3 quotes + question = 5 张 → 01..05
    assert len(numbered) == 5
    assert {"title.txt", "content.txt", "tags.txt", "meta.json"} <= names
    assert "main.png" not in names
    assert "question.png" not in names
    assert not any(n.startswith("quote_") for n in names)
    assert [n for n in names if n.startswith(".render-")] == []
    subdirs = [p for p in prepare_dir.iterdir() if p.is_dir()]
    assert subdirs == []


# ─── --clean-media（STEP 2） ─────────────────────────────────────────────────


def _fake_succeeded_receipt() -> SubmitReceipt:
    return SubmitReceipt(
        draft_sidecar="/tmp/draft.json",
        receipt_path="/tmp/draft.json.receipt.json",
        status="succeeded",
        returncode=0,
        stdout="",
        stderr="",
        begun_at="",
        finished_at="",
        error=None,
    )


def _fake_failed_receipt() -> SubmitReceipt:
    return SubmitReceipt(
        draft_sidecar="/tmp/draft.json",
        receipt_path="/tmp/draft.json.receipt.json",
        status="failed",
        returncode=None,
        stdout="",
        stderr="",
        begun_at="",
        finished_at="",
        error="校验失败",
    )


def test_clean_approved_media_deletes_only_listed_media_on_success(tmp_path: Path) -> None:
    media_a = tmp_path / "01.png"
    media_b = tmp_path / "02.png"
    title_f = tmp_path / "title.txt"
    content_f = tmp_path / "content.txt"
    tags_f = tmp_path / "tags.txt"
    meta_f = tmp_path / "meta.json"
    receipt_f = tmp_path / "draft.json.receipt.json"
    approved_f = tmp_path / "approved.json"
    for p in (media_a, media_b, title_f, content_f, tags_f, meta_f, receipt_f, approved_f):
        p.write_bytes(b"x")

    payload = {
        "media": [
            {"path": str(media_a), "sha256": "h", "size": 1, "suffix": ".png"},
            {"path": str(media_b), "sha256": "h", "size": 1, "suffix": ".png"},
        ],
        "title_file": str(title_f),
        "content_file": str(content_f),
    }

    removed = clean_approved_media(payload, _fake_succeeded_receipt())

    assert removed == 2
    assert not media_a.exists()
    assert not media_b.exists()
    # 非媒体文件保留
    assert title_f.exists()
    assert content_f.exists()
    assert tags_f.exists()
    assert meta_f.exists()
    assert receipt_f.exists()
    assert approved_f.exists()


def test_clean_approved_media_deletes_nothing_on_failure(tmp_path: Path) -> None:
    media_a = tmp_path / "01.png"
    media_a.write_bytes(b"x")
    payload = {"media": [{"path": str(media_a), "sha256": "h", "size": 1, "suffix": ".png"}]}

    removed = clean_approved_media(payload, _fake_failed_receipt())

    assert removed == 0
    assert media_a.exists()


def test_clean_approved_media_skips_directories_and_missing(tmp_path: Path) -> None:
    media_file = tmp_path / "01.png"
    media_dir = tmp_path / "02.png"  # 名字像文件但其实是目录
    media_file.write_bytes(b"x")
    media_dir.mkdir()
    payload = {
        "media": [
            {"path": str(media_file), "sha256": "h", "size": 1, "suffix": ".png"},
            {"path": str(media_dir), "sha256": "h", "size": 1, "suffix": ".png"},
            {"path": str(tmp_path / "missing.png"), "sha256": "h", "size": 1, "suffix": ".png"},
        ]
    }

    removed = clean_approved_media(payload, _fake_succeeded_receipt())

    assert removed == 1
    assert not media_file.exists()
    # 目录保留，绝不递归删除
    assert media_dir.exists() and media_dir.is_dir()


def test_clean_approved_media_missing_ok_true(tmp_path: Path) -> None:
    """已不存在的文件以 missing_ok=True 静默跳过，不报错。"""
    payload = {
        "media": [
            {"path": str(tmp_path / "gone.png"), "sha256": "h", "size": 1, "suffix": ".png"},
        ]
    }
    removed = clean_approved_media(payload, _fake_succeeded_receipt())
    assert removed == 0


# ─── --clean-media 与 --prepare 互斥（CLI 层） ─────────────────────────────


def test_deep_review_clean_media_rejected_with_prepare(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(
        sys, "argv",
        [
            "publish_deep_review.py",
            "倾城之恋", "张爱玲", "标题",
            "--quotes", "q1||q2||q3||q4||q5||q6",
            "--prepare", str(tmp_path / "prep"),
            "--clean-media",
        ],
    )
    import publish_deep_review as pdr

    with pytest.raises(SystemExit) as exc:
        pdr.main()
    assert exc.value.code == 2
    # 不应创建 prepare 目录
    assert not (tmp_path / "prep").exists()


def test_thematic_clean_media_rejected_with_prepare(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(
        sys, "argv",
        [
            "publish_thematic_series.py",
            "意难平",
            "--quotes", "a:b:c||d:e:f||g:h:i",
            "--prepare", str(tmp_path / "prep"),
            "--clean-media",
        ],
    )
    import publish_thematic_series as pts

    with pytest.raises(SystemExit) as exc:
        pts.main()
    assert exc.value.code == 2
    assert not (tmp_path / "prep").exists()
