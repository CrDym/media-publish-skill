#!/usr/bin/env python3
"""发布转换器：正文.txt → 头条 ProseMirror 可粘贴的 HTML。

规则：
- 第一行是标题，不进正文 HTML（标题单独填 textarea）
- 空行分段
- 「第X幕」式小标题行 → <h1>
- **加粗** → <strong>
- 图片位置用占位注释标出，供人工插图参考

用法：python3 to_publish_html.py <正文.txt> [--out publish.html]
"""
import re
import sys
from pathlib import Path

def convert(text: str):
    lines = text.split("\n")
    title = lines[0].strip()
    body_lines = lines[1:]

    html_parts = []
    para_buf = []

    def flush_para():
        if para_buf:
            content = " ".join(para_buf)
            content = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", content)
            html_parts.append(f"<p>{content}</p>")
            para_buf.clear()

    for raw in body_lines:
        line = raw.strip()
        if not line:
            flush_para()
            continue
        # 小标题：短行、以幕/节/步/条/招/部分等开头，或独立的防割指南标题
        if re.match(r"^(第[一二三四五六七八九十\d]+[幕节步条招部分章]|[一二三四五六七八九十]、|防割指南|[^\s，。]{2,20}：)", line) and len(line) < 40:
            flush_para()
            html_parts.append(f"<h1>{line}</h1>")
            continue
        para_buf.append(line)

    flush_para()
    return title, "\n".join(html_parts)


def main() -> None:
    if len(sys.argv) < 2:
        print(__doc__)
        return
    src = Path(sys.argv[1])
    text = src.read_text(encoding="utf-8")
    title, html = convert(text)

    out = None
    if "--out" in sys.argv:
        out = Path(sys.argv[sys.argv.index("--out") + 1])
    else:
        out = src.with_name("publish.html")

    # 包一层完整 html 方便浏览器预览
    page = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>{title}</title>
<style>body{{max-width:700px;margin:40px auto;font-family:sans-serif;line-height:1.8;padding:0 20px}}</style>
</head><body>
{html}
</body></html>"""
    out.write_text(page, encoding="utf-8")
    print(f"标题: {title}")
    print(f"HTML: {out}")


if __name__ == "__main__":
    main()
