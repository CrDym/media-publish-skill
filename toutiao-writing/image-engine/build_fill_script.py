#!/usr/bin/env python3
"""生成头条填充脚本：读正文.txt + publish.html，产出可执行的 ego 脚本。

用法：
  python3 build_fill_script.py <文章目录>
  # 生成 <文章目录>/fill_run.js，然后:
  ego-browser nodejs < <文章目录>/fill_run.js
"""
import base64
import json
import re
import sys
from pathlib import Path

ENGINE = Path(__file__).parent


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    article_dir = Path(sys.argv[1])
    txt = article_dir / "正文.txt"
    pub = article_dir / "publish.html"
    if not txt.exists() or not pub.exists():
        raise SystemExit(f"缺少 正文.txt 或 publish.html，先跑 to_publish_html.py")

    text = txt.read_text(encoding="utf-8")
    title = text.split("\n")[0].strip()

    html_page = pub.read_text(encoding="utf-8")
    body = html_page.split("<body>")[1].split("</body>")[0].strip()

    plain = re.sub(r"<h1>(.*?)</h1>", r"\n\1\n", body)
    plain = re.sub(r"<strong>(.*?)</strong>", r"\1", plain)
    plain = re.sub(r"<p>(.*?)</p>", r"\1\n", plain)
    plain = re.sub(r"<[^>]+>", "", plain)

    payload = {"title": title, "html": body, "plain": plain,
               "publishUrl": "https://mp.toutiao.com/profile_v4/graphic/publish"}
    b64 = base64.b64encode(json.dumps(payload, ensure_ascii=False).encode()).decode()

    template = (ENGINE / "fill_article.js").read_text(encoding="utf-8")
    script = template.replace("__PAYLOAD_B64__", b64)

    out = article_dir / "fill_run.js"
    out.write_text(script, encoding="utf-8")
    print(f"已生成: {out}")
    print(f"执行: ego-browser nodejs < {out}")
    print(f"标题: {title}")


if __name__ == "__main__":
    main()
