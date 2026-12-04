# 视频工作目录

每期的配置、成片、封面与发布资料都在 `episodes/第NN期－中文主题/`。从选题到发布按 [video-studio Skill](SKILL.md) 操作。

## 环境

```bash
uv sync
npm ci
npx playwright-core install chromium
```

渲染需要 Node、FFmpeg 和 ffprobe。可用 `CHROME_EXE` 指定本机 Chromium。

## 单集目录

```text
episodes/第NN期－中文主题/
├── episode.json     # 标题、对白、画幅、时间轴和键盘配置
├── index.html       # 可播放预览
├── <id>.mp4         # 验收后的成片
├── cover.html       # 封面源文件（如有）
├── cover.png        # 封面图片（如有）
└── publish/         # title.txt、content.txt、tags.txt、status.md（按发布进度补齐）
```

从 `video-studio/` 运行命令。

```bash
uv run --locked python tools/episode.py 'episodes/第04期－我爸第一次来我家/episode.json' --preview
uv run --locked python tools/episode.py 'episodes/第04期－我爸第一次来我家/episode.json'
```

`--preview` 在本集目录生成 `index.html`。正式制作也生成 `<id>.mp4`，文件名取自 `episode.json` 中的 `id`。`--output-root out/qa` 可把本次输出写入临时目录。新竖屏可参考第 04 期的 `format: "portrait"` 和 `appearance: "replay"` 设置。

## 发布视频

主流程用 `ego-browser` 操作小红书创作者后台，使用单集目录中的成片、封面和发布资料。也可用以下命令在本地检查发布文件路径。

```bash
uv run --locked python tools/publish_xiaohongshu.py \
  --episode-id 04-doorstep \
  --title-file 'episodes/第04期－我爸第一次来我家/publish/title.txt' \
  --content-file 'episodes/第04期－我爸第一次来我家/publish/content.txt'
```

渲染分段、临时上传版本和质检截图使用 `out/` 或批准的临时目录。用完后核对成片与发布记录，再清理这些临时文件。
