#!/usr/bin/env python3
"""文章配图渲染引擎：固定模板 + YAML 数据 → PNG。

用法：
  render.py <template> <data.json> [--out out.png]
  render.py --batch images.yaml --outdir out/

模板在 templates/ 下，HTML 中用 {{KEY}} 占位，数据 JSON/YAML 提供值。
"""
import json
import re
import sys
from pathlib import Path

ENGINE = Path(__file__).parent
TEMPLATES = ENGINE / "templates"


def fill(template_html: str, data: dict) -> str:
    def repl(m):
        key = m.group(1)
        if key not in data:
            raise SystemExit(f"模板占位 {{{{{key}}}}} 缺少数据")
        return str(data[key])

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

    return re.sub(r"\{\{(\w+)\}\}", repl, template_html)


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
