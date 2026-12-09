"""自动评论：根据帖子内容生成个性化评论

用法：
  python scripts/auto_comment.py                              # 最新帖（跳过定时帖）
  python scripts/auto_comment.py --feed-id xxx --xsec-token y # 指定帖子
  python scripts/auto_comment.py --comment "自定义评论"         # 自定义内容
  python scripts/auto_comment.py --all-recent                   # 最近未评论的帖子都评论
"""

from __future__ import annotations

import json
import logging
import os
import random
import sys
import time
from datetime import datetime

sys.path.insert(0, __file__.rsplit("/", 1)[0])

from ledger import read_json_list, write_json_list
from paths import COMMENTED_POSTS_FILE, PUBLISHED_BOOKS_FILE
from xhs.comment import post_comment
from xhs.feed_detail import get_feed_detail
from xhs.user_profile import get_user_profile

logger = logging.getLogger(__name__)

BOOKS_RECORD = PUBLISHED_BOOKS_FILE
USER_ID = os.environ.get("XHS_USER_ID", "")
DEFAULT_XSEC_TOKEN = os.environ.get("XHS_XSEC_TOKEN", "")

COMMENTED_LOG = COMMENTED_POSTS_FILE


def _load_commented() -> set[str]:
    return set(read_json_list(COMMENTED_LOG, item_type=str, allow_missing=True))


def _save_commented(ids: set[str]) -> None:
    write_json_list(COMMENTED_LOG, sorted(ids), item_type=str)


def _load_published() -> list[dict]:
    return read_json_list(BOOKS_RECORD, allow_missing=True)


def _is_scheduled(title: str, published: list[dict]) -> bool:
    for item in published:
        item_title = item.get("title", "") or item.get("theme", "")
        status = item.get("status", "")
        if item_title == title and ("定时" in status or status == "已排期"):
            return True
    return False


def _is_published_today(title: str, published: list[dict]) -> bool:
    today = datetime.now().strftime("%Y-%m-%d")
    for item in published:
        item_title = item.get("title", "") or item.get("theme", "")
        if item_title == title and item.get("date", "") == today:
            status = item.get("status", "")
            if status in {"已发布", "已公开"}:
                return True
    return False


def generate_comment(
    title: str,
    desc: str = "",
    book_name: str = "",
    used_comments: set[str] | None = None,
) -> str:
    """根据帖子内容生成个性化评论。"""
    used = used_comments or set()
    templates = []

    if book_name:
        templates.extend(
            [
                f"读完《{book_name}》最大的感受是，有些书不需要读完，一句话就够了",
                f"《{book_name}》这种书，适合在深夜一个人慢慢翻",
                f"有人和我一样是因为一句话入坑《{book_name}》的吗？",
            ]
        )

    if desc:
        for tag in ["治愈", "焦虑", "孤独", "破防", "深夜", "泪", "哭", "沉默"]:
            if tag in desc:
                templates.extend(
                    [
                        "看到这里的你，是不是也经历过类似的时刻？",
                        "有些文字不是用来读的，是用来认出自己的",
                        "这句话让我想起了很多事，你们呢？",
                    ]
                )
                break

    if any(w in title for w in ["破防", "泪", "哭", "痛", "扎醒", "失眠"]):
        templates.extend(
            [
                "看到这条的时候我正在地铁上，差点没忍住",
                "有些书就是这样，你以为你准备好了，结果还是被击中",
                "有没有人和我一样，是深夜刷到这本书的？",
            ]
        )
    elif any(w in title for w in ["治愈", "热爱", "温暖", "力量", "勇气"]):
        templates.extend(
            [
                "最近状态不太好，这条来得刚刚好",
                "收藏了，等心情低落的时候再拿出来看",
                "有些文字就是有这种力量，让你看完觉得还能再撑一下",
            ]
        )
    elif any(w in title for w in ["明白", "懂得", "看清", "真相", "残酷"]):
        templates.extend(
            [
                "年轻时觉得矫情，现在再看句句扎心",
                "有些道理，非要经历过才能懂",
                "这本书建议每年重读一遍，每次感受都不一样",
            ]
        )

    templates.extend(
        [
            "你们是因为哪句话点进来的？我先说：第三张",
            "这本书我看了两遍，第二遍比第一遍更难受",
            "推荐给所有在深夜还睡不着的人",
            "评论区蹲一个同样喜欢这本书的朋友",
            "看到这里的都是真书虫，最近在读什么？",
        ]
    )

    available = [t for t in templates if t not in used]
    if not available:
        available = templates

    return random.choice(available)


def _connect():
    import argparse

    from cli import _connect

    args = argparse.Namespace(
        host="127.0.0.1", port=9222, account="", bridge_url="ws://localhost:9333"
    )
    return _connect(args)


def auto_comment_latest(
    user_id: str = "",
    xsec_token: str = "",
    comment: str = "",
) -> dict:
    """在最新帖子下发表评论，跳过定时帖。"""
    published = _load_published()
    commented = _load_commented()

    browser, page = _connect()
    try:
        if not user_id:
            user_id = USER_ID
        if not xsec_token:
            xsec_token = DEFAULT_XSEC_TOKEN
        if not user_id or not xsec_token:
            return {
                "success": False,
                "error": "缺少 user_id 或 xsec_token，请传参数或设置 XHS_USER_ID/XHS_XSEC_TOKEN",
            }

        profile = get_user_profile(page, user_id, xsec_token)
        if not profile.feeds:
            return {"success": False, "error": "未找到帖子"}

        feed = profile.feeds[0]
        title = feed.note_card.display_title

        if _is_scheduled(title, published):
            return {"success": False, "skipped": True, "reason": "定时帖子，跳过"}

        if feed.id in commented:
            return {"success": False, "skipped": True, "reason": "已评论过"}

        if not comment:
            comment = generate_comment(title)

        post_comment(page, feed.id, feed.xsec_token, comment)

        commented.add(feed.id)
        _save_commented(commented)

        return {
            "success": True,
            "post_title": title,
            "post_id": feed.id,
            "comment": comment,
        }

    except Exception as e:
        return {"success": False, "error": str(e)}
    finally:
        browser.close()


def auto_comment_post(feed_id: str, xsec_token: str, comment: str = "") -> dict:
    """在指定帖子下发表评论。"""
    browser, page = _connect()
    try:
        if not comment:
            try:
                detail = get_feed_detail(page, feed_id, xsec_token)
                title = detail.note.title
                desc = detail.note.desc
                comment = generate_comment(title, desc)
            except Exception:
                comment = random.choice(
                    [
                        "看到这里的都是真书虫，最近在读什么？",
                        "你们是因为哪句话点进来的？评论区聊聊",
                    ]
                )

        post_comment(page, feed_id, xsec_token, comment)

        commented = _load_commented()
        commented.add(feed_id)
        _save_commented(commented)

        return {"success": True, "post_id": feed_id, "comment": comment}
    except Exception as e:
        return {"success": False, "error": str(e)}
    finally:
        browser.close()


def auto_comment_all_recent(
    user_id: str = "",
    xsec_token: str = "",
    max_posts: int = 3,
) -> list[dict]:
    """对最近发布的帖子逐个评论，跳过定时帖和已评论帖。"""
    published = _load_published()
    commented = _load_commented()
    results = []

    browser, page = _connect()
    try:
        if not user_id:
            user_id = USER_ID
        if not xsec_token:
            xsec_token = DEFAULT_XSEC_TOKEN
        if not user_id or not xsec_token:
            return [
                {
                    "success": False,
                    "error": (
                        "缺少 user_id 或 xsec_token，"
                        "请传参数或设置 XHS_USER_ID/XHS_XSEC_TOKEN"
                    ),
                }
            ]

        profile = get_user_profile(page, user_id, xsec_token)
        count = 0
        used_comments: set[str] = set()

        for feed in profile.feeds:
            if count >= max_posts:
                break
            if not feed.id or not feed.xsec_token:
                continue

            title = feed.note_card.display_title

            if _is_scheduled(title, published):
                logger.info("跳过定时帖: %s", title)
                continue

            if feed.id in commented:
                logger.info("跳过已评论: %s", title)
                continue

            comment = generate_comment(title, used_comments=used_comments)
            try:
                post_comment(page, feed.id, feed.xsec_token, comment)
                commented.add(feed.id)
                used_comments.add(comment)
                count += 1
                logger.info("已评论: %s → %s", title, comment)
                results.append(
                    {
                        "success": True,
                        "post_title": title,
                        "post_id": feed.id,
                        "comment": comment,
                    }
                )
            except Exception as e:
                logger.error("评论失败 %s: %s", title, e)
                results.append(
                    {
                        "success": False,
                        "post_title": title,
                        "error": str(e),
                    }
                )

            time.sleep(3)

        _save_commented(commented)

    finally:
        browser.close()

    return results


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="自动发表个性化评论")
    parser.add_argument("--user-id", default="", help="用户ID")
    parser.add_argument("--xsec-token", default="", help="xsec_token")
    parser.add_argument("--feed-id", default="", help="指定帖子ID")
    parser.add_argument("--comment", default="", help="自定义评论内容")
    parser.add_argument("--all-recent", action="store_true", help="评论最近未评论的帖子")

    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    if args.all_recent:
        results = auto_comment_all_recent(args.user_id, args.xsec_token)
        print(json.dumps(results, ensure_ascii=False, indent=2))
    elif args.feed_id and args.xsec_token:
        result = auto_comment_post(args.feed_id, args.xsec_token, args.comment)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        result = auto_comment_latest(args.user_id, args.xsec_token, args.comment)
        print(json.dumps(result, ensure_ascii=False, indent=2))
