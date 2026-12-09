#!/usr/bin/env python3
"""文章配图渲染引擎：固定模板 + YAML 数据 → PNG。

用法：
  render.py <template> <data.json> [--out out.png]
  render.py --batch images.yaml --outdir out/

模板在 templates/ 下，HTML 中用 {{KEY}} 占位，数据 JSON/YAML 提供值。
"""
import json
import math
import re
import sys
from html import escape
from pathlib import Path

ENGINE = Path(__file__).parent
TEMPLATES = ENGINE / "templates"


def _read_rows(data: dict, key: str, minimum: int = 1, maximum: int = 5) -> list:
    rows = data.get(key)
    if not isinstance(rows, list) or not minimum <= len(rows) <= maximum:
        raise SystemExit(f"{key} 必须是包含 {minimum}–{maximum} 项的数组")
    return rows


def _is_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _comparison_table(data: dict) -> str:
    options = _read_rows(data, "OPTIONS", 2, 3)
    if not all(_is_text(option) for option in options):
        raise SystemExit("OPTIONS 的每个方案名称必须是非空字符串")

    rows = []
    for i, row in enumerate(_read_rows(data, "ROWS", 1, 4), 1):
        if not isinstance(row, dict) or not _is_text(row.get("label")):
            raise SystemExit(f"ROWS 第 {i} 项需要非空字符串 label")
        values = row.get("values")
        if (
            not isinstance(values, list)
            or len(values) != len(options)
            or not all(_is_text(value) for value in values)
        ):
            raise SystemExit(f"ROWS 第 {i} 项的 values 必须有 {len(options)} 个非空字符串")
        cells = "".join(f"<td>{escape(value)}</td>" for value in values)
        rows.append(f'<tr><th scope="row">{escape(row["label"])}</th>{cells}</tr>')

    headings = "".join(f'<th scope="col">{escape(option)}</th>' for option in options)
    body = "\n".join(rows)
    return (
        '<table class="comparison-table">'
        f'<thead><tr><th scope="col">维度</th>{headings}</tr></thead>'
        f"<tbody>{body}</tbody></table>"
    )


def _bar_rows(data: dict) -> str:
    bars = _read_rows(data, "BARS", 2, 6)
    for i, bar in enumerate(bars, 1):
        if not isinstance(bar, dict) or not _is_text(bar.get("label")):
            raise SystemExit(f"BARS 第 {i} 项需要非空字符串 label")
        value = bar.get("value")
        if (
            type(value) not in (int, float)
            or value < 0
            or (isinstance(value, float) and not math.isfinite(value))
        ):
            raise SystemExit(f"BARS 第 {i} 项的 value 必须是有限的非负数字")

    maximum = max(bar["value"] for bar in bars)
    rows = []
    for bar in bars:
        value = bar["value"]
        width = value / maximum * 100 if maximum else 0
        rows.append(
            '<div class="bar-row">'
            f'<span class="bar-label">{escape(bar["label"])}</span>'
            '<span class="bar-track">'
            f'<span class="bar-fill" style="--bar-width:{width:.8f}%"></span></span>'
            f'<span class="bar-value">{value}</span></div>'
        )
    return "\n".join(rows)


def fill(template_html: str, data: dict) -> str:
    has_comparison = "<!--COMPARISON-->" in template_html
    has_bars = "<!--BARS-->" in template_html
    required_text_fields = {"TITLE", "SOURCE", "UNIT", "SCOPE"}

    def repl(m):
        key = m.group(1)
        if key not in data:
            raise SystemExit(f"模板占位 {{{{{key}}}}} 缺少数据")
        value = data[key]
        if has_comparison or has_bars:
            if key in required_text_fields and not _is_text(value):
                raise SystemExit(f"{key} 必须是非空字符串")
            return escape(str(value))
        value = str(value)
        return escape(value) if key in ("QUOTE", "ATTRIBUTION") else value

    # 水印：优先数据里的 WATERMARK，其次本地私密配置，最后通用占位
    if "WATERMARK" not in data:
        data["WATERMARK"] = _load_watermark()

    # 链条模板：STEPS 数组渲染为步骤节点
    if "STEPS" in data:
        steps = data["STEPS"]
        if not isinstance(steps, list):
            raise SystemExit("STEPS 必须是数组")
        html_parts = []
        for i, step in enumerate(steps, 1):
            cls = "step final" if i == len(steps) else "step"
            html_parts.append(
                f'<div class="{cls}"><div class="box">'
                f'<span class="idx">{i:02d}</span><span>{step}</span></div></div>'
            )
            if i < len(steps):
                html_parts.append('<div class="conn">↓</div>')
        template_html = template_html.replace("<!--STEPS-->", "\n".join(html_parts))

    html = re.sub(r"\{\{(\w+)\}\}", repl, template_html)

    if "<!--EVENTS-->" in template_html:
        events = []
        for i, event in enumerate(_read_rows(data, "EVENTS"), 1):
            if not isinstance(event, dict) or not all(
                isinstance(event.get(key), str) and event[key].strip()
                for key in ("time", "text")
            ):
                raise SystemExit(f"EVENTS 第 {i} 项需要非空字符串 time 和 text")
            events.append(
                '<div class="timeline-event">'
                f'<span class="event-time">{escape(event["time"])}</span>'
                f'<span class="event-text">{escape(event["text"])}</span></div>'
            )
        html = html.replace("<!--EVENTS-->", "\n".join(events))

    if "<!--ITEMS-->" in template_html:
        items = []
        for i, item in enumerate(_read_rows(data, "ITEMS"), 1):
            if not isinstance(item, str) or not item.strip():
                raise SystemExit(f"ITEMS 第 {i} 项必须是非空字符串")
            items.append(
                '<div class="checklist-item">'
                f'<span class="item-index">{i:02d}</span>'
                f'<span class="item-text">{escape(item)}</span></div>'
            )
        html = html.replace("<!--ITEMS-->", "\n".join(items))

    if has_comparison:
        return html.replace("<!--COMPARISON-->", _comparison_table(data))
    if has_bars:
        return html.replace("<!--BARS-->", _bar_rows(data))
    return html


def _load_watermark() -> str:
    """读本地私密水印配置（不进 git）。没有则用通用占位。"""
    cfg = ENGINE.parent / "private" / "config.local.json"
    if cfg.exists():
        try:
            return json.loads(cfg.read_text(encoding="utf-8"))["watermark"]
        except (json.JSONDecodeError, KeyError):
            pass
    return "套路拆解"


def render(template: str, data: dict, out: Path) -> None:
    from playwright.sync_api import sync_playwright

    html_path = TEMPLATES / f"{template}.html"
    if not html_path.exists():
        raise SystemExit(f"模板不存在: {html_path}")
    html = fill(html_path.read_text(encoding="utf-8"), data)

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1080, "height": 720}, device_scale_factor=2)
        page.set_content(html, wait_until="networkidle")
        page.wait_for_timeout(400)  # 字体加载
        out.parent.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(out))
        browser.close()


def main() -> None:
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return
    if args[0] == "--batch":
        raise SystemExit("--batch 暂未实现，先单张渲染")
    template = args[0]
    data = json.loads(Path(args[1]).read_text(encoding="utf-8"))
    out = Path(args[args.index("--out") + 1]) if "--out" in args else Path(f"{template}.png")
    render(template, data, out)
    print(f"已生成: {out}")


if __name__ == "__main__":
    main()
