# AGENTS.md

## 工作区入口

目录和使用入口见 [README.md](README.md)。所有路径以当前工作区为基准。这是一个多平台内容工作区，覆盖**小红书**（图文+视频）和**今日头条**（长文）。

## 今日头条制作与发布

头条号写作、配图与发布系统放在 `toutiao-writing/`。处理头条任务时，先读 [toutiao-writing/SKILL.md](toutiao-writing/SKILL.md)。

| 环节 | 入口 | 说明 |
|---|---|---|
| 写作方法 | [toutiao-writing/SKILL.md](toutiao-writing/SKILL.md) | 扒皮文体配方、红线、工作流 |
| 配图 | [toutiao-writing/image-engine/README.md](toutiao-writing/image-engine/README.md) | 选择模板，填数据渲染 |
| 发布 | [toutiao-writing/publish.md](toutiao-writing/publish.md) | ego-browser 后台流程、踩坑规则 |

关键边界：
- 案例必须真实检索并写入 `素材来源.txt`，查不到就删论断，**禁止编造**
- 配图数字必须分毫不差，填数据前对着素材来源重核
- AI 负责到「填好后台」，**发布按钮永远用户确认后点**
- 发布时必勾「引用AI」声明；「头条首发」默认不勾，用户坚持时提示一次风险

## 小红书视频制作与发布

视频制作、栏目配置、成片和发布资料都放在 `video-studio/`。处理视频任务时，先加载 `video-studio` Skill，或阅读 [video-studio/SKILL.md](video-studio/SKILL.md)，从该目录执行视频工作流。

## 小红书图文制作与发布

从 `xiaohongshu-skills/` 运行图文命令。发布细节见 [xhs-book-publish Skill](xiaohongshu-skills/skills/xhs-book-publish/SKILL.md)。

| 脚本 | 用途 | 命令示例 |
|---|---|---|
| `publish_deep_review.py` | 深度解读 | `uv run python scripts/publish_deep_review.py "书名" "作者" "标题" --quotes "金句1\|\|金句2" --prepare ../xhs_output/drafts/当前书单` |
| `publish_thematic_series.py` | 主题系列 | `uv run python scripts/publish_thematic_series.py "主题" --quotes "书:作者:金句" --prepare ../xhs_output/drafts/当前主题` |

1. 用 `uv run python scripts/cli.py check-login` 检查登录。
2. 采集创作者后台状态，并用 `uv run python scripts/update_scheduled_status.py --snapshot <采集目录>/creator.json` 回填。
3. 询问用户选择深度解读或主题系列。
4. 查阅 `../xhs_output/records/published_books.json`，确认选题尚未发布。
5. 按 [README 的发布确认流程](README.md#发布确认状态核对与-48-小时复盘) 固定已确认的发布文案、素材和时间后提交。

字体默认用 `~/Library/Fonts/汇文明朝体.otf`。

### 开发与排查

在 `xiaohongshu-skills/` 执行 `uv sync` 安装依赖，使用 `uv run ruff check .` 和 `uv run pytest` 检查。遇到 Bridge server 超时可重启 Bridge，端口冲突时先用 `lsof -i :9333` 确认占用进程。缺少 `python-socks` 时执行 `uv add python-socks`。

## Git 规范

主仓库 `git@github.com:CrDym/media-publish-skill.git`（分支 `main`）。代码与台账进主仓库；产物（视频、图片、草稿）、依赖、本地工具配置、`xiaohongshu-skills` 独立子仓库不进。`xiaohongshu-skills/` 使用独立的 Git 仓库。
