# AGENTS.md

## 工作区入口

目录和使用入口见 [README.md](README.md)。所有路径以当前工作区为基准。

## 视频制作与发布

视频制作、栏目配置、成片和发布资料都放在 `video-studio/`。处理视频任务时，先加载 `video-studio` Skill，或阅读 [video-studio/SKILL.md](video-studio/SKILL.md)，从该目录执行视频工作流。

## 图文制作与发布

从 `xiaohongshu-skills/` 运行图文命令。发布细节见 [xhs-book-publish Skill](xiaohongshu-skills/skills/xhs-book-publish/SKILL.md)。

| 脚本 | 用途 | 命令示例 |
|---|---|---|
| `publish_deep_review.py` | 深度解读 | `uv run python scripts/publish_deep_review.py ... --quotes "金句1\|\|金句2"` |
| `publish_thematic_series.py` | 主题系列 | `uv run python scripts/publish_thematic_series.py "主题" --quotes "书:作者:金句"` |

1. 用 `uv run python scripts/cli.py check-login` 检查登录。
2. 采集创作者后台状态，并用 `uv run python scripts/update_scheduled_status.py --snapshot <采集目录>/creator.json` 回填。
3. 询问用户选择深度解读或主题系列。
4. 查阅 `../xhs_output/records/published_books.json`，确认选题尚未发布。
5. 按 [README 的发布确认流程](README.md#发布确认状态核对与-48-小时复盘) 固定已确认的发布文案、素材和时间后提交。

字体默认用 `~/Library/Fonts/汇文明朝体.otf`。

### 开发与排查

在 `xiaohongshu-skills/` 执行 `uv sync` 安装依赖，使用 `uv run ruff check .` 和 `uv run pytest` 检查。遇到 Bridge server 超时可重启 Bridge，端口冲突时先用 `lsof -i :9333` 确认占用进程。缺少 `python-socks` 时执行 `uv add python-socks`。

## Git 规范

在分支上修改，通过 PR 合入主分支。`xiaohongshu-skills/` 使用独立的 Git 仓库。
