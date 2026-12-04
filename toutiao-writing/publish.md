# 头条后台发布流程

用 ego-browser 把成品送进头条后台。**最后一步发布永远留给用户确认，不自行点击。**

## 前置事实（已侦察验证）

- 后台：`https://mp.toutiao.com/profile_v4/graphic/publish`，需已登录
- 标题：普通 textarea，2-30 字，用原生 setter + dispatchEvent 填
- 正文：ProseMirror 富文本编辑器，**支持粘贴 HTML**——`<h1>` `<strong>` `<p>` 全部保留；`h2` 被降级为 `h1`（头条只有一级标题）
- 发布成功标志：跳转 `/graphic/articles` 作品管理页 + 「发布成功」提示；有**二次确认弹窗**（预览并发布 → 确认发布）

## 步骤

### 1. 转换正文

```bash
python3 image-engine/to_publish_html.py <正文.txt> --out publish.html
```

提取 `<body>` 内容备用（同时备一份去标签纯文本做 fallback）。验证：h1 数、strong 数、无残留 `**`。

### 2. 填标题 + 粘贴正文

```
- textarea 填标题（原生 setter + input 事件）
- 正文编辑器 focus，构造 DataTransfer 同时 setData('text/html') 和 setData('text/plain')，
  dispatch ClipboardEvent('paste')
- 验证：字数统计、6 个小标题、加粗数——全部对得上再继续
```

### 3. 上传插图（核心难点，规则都是踩坑换来的）

上传机制：**点图片按钮 → 上传面板 → CDP 注入文件到隐藏 file input → 等 CDN 完成 → 点确定**。

规则（全部是坑）：

1. **先把图片拷到纯英文路径**（`/tmp/xx.png`）——中文路径上传会失败
2. 光标定位用「**按小标题文本内容定位**」，不用索引——插入图片后 DOM 索引会漂移，按索引必错位
3. 文件注入用 CDP `DOM.setFileInputFiles`，目标是 `.upload-handler-drag input[type=file]`（本地上传那个，不是 btn-upload-handle）
4. **注入后必须等**：blob 预览（上传中）→ toutiao CDN 链接（上传完成），此时「确定」按钮才从 disabled 变可用。轮询最多 8 次每次 1.5 秒，别提前点
5. 每次插入后立即读编辑器验证 img 数增加了再插下一张
6. 若位置错了：找到对应 img hash 的容器 DIV，用 `目标h1.after(图片div)` 搬动，别拖拽

编辑器里每张图有原图+缩略图两个 img 节点（CDN hash 相同），数图时按 hash 去重。

### 4. 封面

- 「展示封面」选「单图」→ 点封面图的「替换」→ 切「上传图片」tab → 同样的 CDP 注入流程
- 系统默认会抓正文第一张图当封面，必须手动替换成专用封面

### 5. 声明与选项

- 「引用AI」：作品声明区，**必须点真正的 checkbox input**（点文字无效），验证 `checked===true`
- 「头条首发」：默认不勾。用户要求时同样点 checkbox input
- 「投放广告赚收益」通常默认已选，不动

### 6. 发布（用户确认后才执行）

```
点「预览并发布」→ 出现二次确认弹窗 → 点「确认发布」
验证：跳转 /graphic/articles + 列表里出现该文「审核中·首发」
```

**点「预览并发布」之前，必须停下里等用户明确说「确认」。**

## 交付汇报模板

发布后向用户报告：标题、字数、图片数与位置、封面、声明勾选状态、最终列表状态（审核中/已发布）、文章在作品列表的位置。
