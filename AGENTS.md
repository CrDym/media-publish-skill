# AGENTS.md

## 项目：xiaohongshu-skills

小红书自动化 Skills，使用真实浏览器操作小红书。

**工作目录**：`/Users/rockche/xiaomi-test`，项目在 `xiaohongshu-skills/` 子目录

## 常用命令

```bash
cd xiaohongshu-skills
uv sync                    # 安装依赖
uv run ruff check .        # Lint（ruff 通过 uv 运行）
uv run pytest              # 测试
```

## 发布脚本（均在 `xiaohongshu-skills/` 下运行）

| 脚本 | 用途 | 命令示例 |
|------|------|----------|
| `publish_book.py` | 传统书单 | `python scripts/publish_book.py "书名" "作者" "标题" "摘录1\|\|摘录2"` |
| `publish_deep_review.py` | 深度解读 | `python scripts/publish_deep_review.py ... --quotes "金句1\|\|金句2"` |
| `publish_thematic_series.py` | 主题系列 | `python scripts/publish_thematic_series.py "主题" --quotes "书:作者:金句"` |

**所有脚本必须从 `xiaohongshu-skills/` 目录执行**

## 重要路径

- 已发布记录：`/Users/rockche/xiaomi-test/xhs_output/published_books.json`
- SKILL.md（主指南）：`/Users/rockche/xiaomi-test/xiaohongshu-skills/skills/xhs-book-publish/SKILL.md`
- 字体：`/Users/rockche/Library/Fonts/汇文明朝体.otf`

## 常见问题

- **python-socks 缺失**：执行 `uv add python-socks`
- **端口 9333 被占用**：杀掉占用进程 `lsof -ti :9333 | xargs kill`
- **Bridge server 超时**：重启 bridge_server

## 发布流程

1. 检查登录：`uv run python scripts/cli.py check-login`
2. 更新定时状态：`uv run python scripts/update_scheduled_status.py`
3. 询问用户选择模式（1深度解读/2主题系列/3传统书单）
4. 查看已发布：`cat xhs_output/published_books.json | jq '.[].book_name'`
5. 执行发布（加 `--no-confirm` 供 Agent 调用）

## Git 规范

- 所有修改在分支进行，禁止直接推送 main
- 通过 PR 合入 main
