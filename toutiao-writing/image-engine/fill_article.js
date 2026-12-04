#!/usr/bin/env node
// 头条后台填充器：标题 + 正文 HTML 粘贴。
// 用法: echo '<payload json>' | ego-browser nodejs < fill_article.js
// payload 在文件头部以 base64 嵌入（见 build_fill_script.py 生成器）
//
// 这个文件是模板——实际执行时用 build_fill_script.py 把数据注入后运行。

const PAYLOAD_B64 = "__PAYLOAD_B64__";

async function main() {
  const payload = JSON.parse(Buffer.from(PAYLOAD_B64, "base64").toString("utf8"));
  const { title, html, plain, publishUrl } = payload;

  const t = await taskSpace("头条发布");
  const p = t.page("p1");
  await p.goto(publishUrl || "https://mp.toutiao.com/profile_v4/graphic/publish");
  await new Promise((r) => setTimeout(r, 5000));

  const result = await p.evaluate(async ({ html, plain, title }) => {
    // 1. 标题
    const titleEl =
      document.querySelector("textarea[placeholder*='标题']") ||
      document.querySelector("textarea");
    const setter = Object.getOwnPropertyDescriptor(
      window.HTMLTextAreaElement.prototype,
      "value"
    ).set;
    setter.call(titleEl, title);
    titleEl.dispatchEvent(new Event("input", { bubbles: true }));

    // 2. 正文粘贴
    const editor =
      document.querySelector(".ProseMirror[contenteditable=true]") ||
      document.querySelector(".ProseMirror");
    editor.focus();
    const dt = new DataTransfer();
    dt.setData("text/html", html);
    dt.setData("text/plain", plain);
    editor.dispatchEvent(
      new ClipboardEvent("paste", { clipboardData: dt, bubbles: true, cancelable: true })
    );
    await new Promise((r) => setTimeout(r, 1200));

    const h1s = [...editor.querySelectorAll("h1")].map((h) => h.innerText);
    return {
      titleFilled: titleEl.value,
      editorChars: editor.innerText.length,
      h1Count: h1s.length,
      h1s,
      strongs: editor.querySelectorAll("strong").length,
      wordCount: (document.body.innerText.match(/共\s*[\d,]+\s*字/) || [""])[0],
    };
  }, { html, plain, title });

  console.log(JSON.stringify(result, null, 1));
}

main();
