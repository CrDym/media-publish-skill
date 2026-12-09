"""数据分析：从创作者后台导出数据文件并分析

流程：
  1. 打开创作者后台数据看板
  2. 点击"导出数据"按钮
  3. 读取下载的 xlsx 文件
  4. 输出分析报告

用法：
  python scripts/analyze_performance.py                     # 导出+分析
  python scripts/analyze_performance.py --file /path/to.xlsx # 直接分析已有文件
  python scripts/analyze_performance.py --top 10            # TOP 10
  python scripts/analyze_performance.py --recent 7          # 近7天
  python scripts/analyze_performance.py --json              # JSON 输出
"""

from __future__ import annotations

import argparse
import contextlib
import json
import logging
import os
import sys
import time
from datetime import datetime, timedelta

sys.path.insert(0, __file__.rsplit("/", 1)[0])

from paths import PUBLISHED_BOOKS_FILE
from xhs.bridge import BridgePage

logger = logging.getLogger(__name__)

BOOKS_RECORD = PUBLISHED_BOOKS_FILE
DASHBOARD_URL = "https://creator.xiaohongshu.com/statistics/data-analysis"
DOWNLOAD_DIR = os.path.expanduser(os.environ.get("XHS_DOWNLOAD_DIR", "~/Downloads"))


def _find_downloaded_file(base_name: str = "笔记列表明细表") -> str | None:
    """在下载目录中找到最新导出的文件。"""
    if not os.path.exists(DOWNLOAD_DIR):
        return None
    candidates = []
    for f in os.listdir(DOWNLOAD_DIR):
        if f.startswith(base_name) and f.endswith(".xlsx"):
            full = os.path.join(DOWNLOAD_DIR, f)
            candidates.append((os.path.getmtime(full), full))
    if not candidates:
        return None
    candidates.sort(reverse=True)
    return candidates[0][1]


def _export_data(page: BridgePage) -> str:
    """点击导出按钮，等待文件下载，返回文件路径。"""
    page.navigate(DASHBOARD_URL)
    time.sleep(5)
    page.wait_for_load()
    page.wait_dom_stable()

    logger.info("点击导出数据按钮...")
    js = """
    (() => {
        const buttons = document.querySelectorAll('button');
        for (const btn of buttons) {
            if (btn.innerText.trim() === '导出数据') {
                btn.click();
                return 'clicked';
            }
        }
        return 'not_found';
    })()
    """
    result = page.evaluate(js)
    if result != "clicked":
        raise RuntimeError("未找到导出按钮")

    logger.info("等待文件下载...")
    for _i in range(15):
        time.sleep(2)
        f = _find_downloaded_file()
        if f:
            return f

    raise RuntimeError("导出超时，未找到下载文件")


def _parse_xlsx(filepath: str) -> list[dict]:
    """解析导出的 xlsx 文件。"""
    import openpyxl

    wb = openpyxl.load_workbook(filepath)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))

    if len(rows) < 3:
        return []

    headers = [str(h).strip() if h else "" for h in rows[1]]
    header_map = {
        "笔记标题": "title",
        "首次发布时间": "date",
        "体裁": "type",
        "曝光": "impressions",
        "观看量": "views",
        "封面点击率": "ctr",
        "点赞": "likes",
        "评论": "comments",
        "收藏": "collects",
        "涨粉": "followers",
        "分享": "shares",
        "人均观看时长": "watch_time",
        "弹幕": "danmaku",
    }

    col_indices = {}
    for i, h in enumerate(headers):
        mapped = header_map.get(h)
        if mapped:
            col_indices[mapped] = i

    result = []
    for row in rows[2:]:
        if not row or not row[0]:
            continue

        current_row = row

        def get_val(
            key: str,
            raw: bool = False,
            row_values=current_row,
        ) -> int | float | str:
            idx = col_indices.get(key)
            if idx is None or idx >= len(row_values):
                return 0
            v = row_values[idx]
            if v is None:
                return 0 if not raw else ""
            if raw:
                return str(v)
            if isinstance(v, str):
                return v
            try:
                iv = int(v)
                return iv
            except (ValueError, TypeError):
                pass
            try:
                return float(v)
            except (ValueError, TypeError):
                return 0

        title = get_val("title", raw=True)
        if not title:
            continue

        date_raw = get_val("date")
        if isinstance(date_raw, str) and date_raw:
            date_str = (
                date_raw.replace("年", "-")
                .replace("月", "-")
                .replace("日", " ")
                .replace("时", ":")
                .replace("分", ":")
                .replace("秒", "")
            )
            with contextlib.suppress(Exception):
                date_str = date_str.split(".")[0]
        else:
            date_str = str(date_raw)

        result.append(
            {
                "title": str(title),
                "date": date_str,
                "impressions": int(get_val("impressions")),
                "views": int(get_val("views")),
                "ctr": get_val("ctr"),
                "likes": int(get_val("likes")),
                "comments": int(get_val("comments")),
                "collects": int(get_val("collects")),
                "followers": int(get_val("followers")),
                "shares": int(get_val("shares")),
                "watch_time": get_val("watch_time"),
            }
        )

    return result


def print_report(stats: list[dict], top_n: int = 0, recent_days: int = 0) -> None:
    filtered = stats

    if recent_days > 0:
        cutoff = (datetime.now() - timedelta(days=recent_days)).strftime("%Y-%m-%d")
        filtered = [s for s in filtered if s.get("date", "") >= cutoff]
        print(f"\n📅 近 {recent_days} 天的帖子（共 {len(filtered)} 条）")

    filtered.sort(key=lambda x: x.get("views", 0), reverse=True)

    if top_n > 0:
        filtered = filtered[:top_n]

    if not filtered:
        print("没有数据")
        return

    print(f"\n{'=' * 82}")
    print(f"📊 帖子数据报告（共 {len(filtered)} 条）")
    print(f"{'=' * 82}")
    print(
        f"{'#':>3s}  {'曝光':>6s} {'观看':>5s} {'点击率':>6s} "
        f"{'赞':>4s} {'评':>3s} {'藏':>3s} {'粉':>3s} {'分':>3s}  标题"
    )
    print(
        f"{'─' * 3}  {'─' * 6} {'─' * 5} {'─' * 6} {'─' * 4} "
        f"{'─' * 3} {'─' * 3} {'─' * 3} {'─' * 3}  {'─' * 42}"
    )

    for i, s in enumerate(filtered, 1):
        ctr_str = (
            f"{s['ctr'] * 100:.1f}%"
            if isinstance(s.get("ctr"), (int, float)) and s["ctr"] > 0
            else "-"
        )
        print(
            f"{i:>3d}  {s.get('impressions', 0):>6d} {s.get('views', 0):>5d} "
            f"{ctr_str:>6s} "
            f"{s.get('likes', 0):>4d} {s.get('comments', 0):>3d} "
            f"{s.get('collects', 0):>3d} {s.get('followers', 0):>3d} "
            f"{s.get('shares', 0):>3d}  {s.get('title', '')[:42]}"
        )

    n = len(filtered)
    total_imp = sum(s.get("impressions", 0) for s in filtered)
    total_views = sum(s.get("views", 0) for s in filtered)
    total_likes = sum(s.get("likes", 0) for s in filtered)
    total_collects = sum(s.get("collects", 0) for s in filtered)
    total_comments = sum(s.get("comments", 0) for s in filtered)
    total_shares = sum(s.get("shares", 0) for s in filtered)
    total_followers = sum(s.get("followers", 0) for s in filtered)
    total_interact = total_likes + total_collects + total_comments + total_shares

    avg_views = total_views / n if n > 0 else 0
    avg_interact = total_interact / n if n > 0 else 0

    ctr_values = [
        s["ctr"] for s in filtered if isinstance(s.get("ctr"), (int, float)) and s["ctr"] > 0
    ]
    avg_ctr = f"{sum(ctr_values) / len(ctr_values) * 100:.1f}%" if ctr_values else "N/A"

    zero_views = sum(1 for s in filtered if s.get("views", 0) == 0)

    print(f"\n{'=' * 82}")
    print("📈 统计概览")
    print(f"{'=' * 82}")
    print(f"  总曝光:     {total_imp:,}")
    print(f"  总观看:     {total_views:,}")
    print(f"  平均观看:   {avg_views:.1f}/帖")
    print(f"  平均点击率: {avg_ctr}")
    print(f"  总点赞:     {total_likes}")
    print(f"  总收藏:     {total_collects}")
    print(f"  总评论:     {total_comments}")
    print(f"  总分享:     {total_shares}")
    print(f"  总涨粉:     {total_followers}")
    print(f"  平均互动:   {avg_interact:.1f}/帖")
    print(f"  零观看帖:   {zero_views}/{n} ({zero_views / n * 100:.0f}%)")

    if total_views > 0:
        print(f"  互动率:     {total_interact / total_views * 100:.2f}%")
        print(f"  收藏率:     {total_collects / total_views * 100:.2f}%")

    print("\n💡 观看量分布:")
    for t in [0, 10, 50, 100, 200, 500, 1000]:
        c = sum(1 for s in filtered if s.get("views", 0) >= t)
        print(f"  ≥ {t:>4d} 观看: {c:>3d} 条 ({c / n * 100:.0f}%)")

    print("\n💡 互动率分布（互动/观看）:")
    buckets: dict[str, int] = {}
    for s in filtered:
        views = s.get("views", 0)
        if views == 0:
            buckets["无观看"] = buckets.get("无观看", 0) + 1
            continue
        interact = s.get("likes", 0) + s.get("collects", 0) + s.get("comments", 0)
        rate = interact / views * 100
        if rate >= 20:
            b = "≥20%"
        elif rate >= 10:
            b = "10-20%"
        elif rate >= 5:
            b = "5-10%"
        elif rate > 0:
            b = "0-5%"
        else:
            b = "0%"
        buckets[b] = buckets.get(b, 0) + 1
    for b in ["≥20%", "10-20%", "5-10%", "0-5%", "0%", "无观看"]:
        c = buckets.get(b, 0)
        if c > 0:
            print(f"  {b:>8s}: {c:>3d} 条")

    print("\n🏆 最佳曝光:")
    for s in sorted(filtered, key=lambda x: x.get("impressions", 0), reverse=True)[:3]:
        title = s.get("title", "")[:38]
        print(
            f"  {s.get('impressions', 0):>5d} 曝光 | "
            f"{s.get('views', 0):>4d} 观看 | {title}"
        )

    print("\n🏆 最佳互动率（观看≥10）:")
    qualified = [s for s in filtered if s.get("views", 0) >= 10]
    for s in sorted(
        qualified,
        key=lambda x: (
            (x.get("likes", 0) + x.get("collects", 0) + x.get("comments", 0))
            / max(x.get("views", 1), 1)
        ),
        reverse=True,
    )[:3]:
        rate = (
            (s.get("likes", 0) + s.get("collects", 0) + s.get("comments", 0))
            / s.get("views", 1)
            * 100
        )
        print(f"  {rate:>5.1f}% 互动率 | {s.get('views', 0):>4d} 观看 | {s.get('title', '')[:38]}")

    try:
        with BOOKS_RECORD.open(encoding="utf-8") as f:
            published = json.load(f)

        print("\n📋 按发布类型统计:")
        type_stats: dict[str, dict] = {}
        for s in filtered:
            title = s.get("title", "")
            pub_type = "unknown"
            for item in published:
                item_title = item.get("title", "") or item.get("theme", "")
                if item_title == title:
                    pub_type = item.get("type", "unknown")
                    break
            if pub_type not in type_stats:
                type_stats[pub_type] = {"count": 0, "views": 0, "interact": 0}
            type_stats[pub_type]["count"] += 1
            type_stats[pub_type]["views"] += s.get("views", 0)
            type_stats[pub_type]["interact"] += (
                s.get("likes", 0) + s.get("collects", 0) + s.get("comments", 0) + s.get("shares", 0)
            )

        type_names = {
            "deep_review": "深度解读",
            "thematic_series": "主题系列",
            "unknown": "未分类",
        }
        for pub_type, data in sorted(type_stats.items()):
            name = type_names.get(pub_type, pub_type)
            avg_v = data["views"] / data["count"] if data["count"] > 0 else 0
            avg_i = data["interact"] / data["count"] if data["count"] > 0 else 0
            print(
                f"  {name}: {data['count']} 条, "
                f"平均观看 {avg_v:.0f}, 平均互动 {avg_i:.1f}, "
                f"总观看 {data['views']}"
            )
    except Exception:
        pass

    print()


def main():
    parser = argparse.ArgumentParser(description="从小红书创作者后台导出并分析帖子数据")
    parser.add_argument("--file", default="", help="直接分析已有的 xlsx 文件")
    parser.add_argument("--top", type=int, default=0, help="只看 TOP N")
    parser.add_argument("--recent", type=int, default=0, help="只看近 N 天")
    parser.add_argument("--json", action="store_true", help="JSON 输出")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    if args.file:
        filepath = args.file
        logger.info("读取文件: %s", filepath)
    else:
        page = BridgePage("ws://localhost:9333")
        if not page.is_server_running():
            print("Bridge server 未运行", file=sys.stderr)
            sys.exit(1)
        if not page.is_extension_connected():
            print("浏览器扩展未连接", file=sys.stderr)
            sys.exit(1)

        filepath = _export_data(page)
        logger.info("导出完成: %s", filepath)

    stats = _parse_xlsx(filepath)
    logger.info("解析到 %d 条帖子数据", len(stats))

    if args.json:
        print(json.dumps(stats, ensure_ascii=False, indent=2))
    else:
        print_report(stats, top_n=args.top, recent_days=args.recent)


if __name__ == "__main__":
    main()
