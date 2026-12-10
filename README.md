# 内容创作与发布工作区

多平台内容生产工作区。当前覆盖**小红书**（图文+视频）和**今日头条**（长文）两个平台。

```text
xhs_publish/
├── toutiao-writing/       头条号扒皮文写作、配图与发布系统
│   ├── SKILL.md           写作方法与文体配方
│   ├── publish.md         头条后台发布流程
│   ├── image-engine/      代码渲染的模板化配图引擎
│   └── output/            文章交付物（产物，不进 git）
├── xiaohongshu-skills/    小红书图文生成、发布和浏览器扩展
├── video-studio/          小红书视频制作、预览和发布
│   ├── episodes/          按期保存成片、封面和发布记录（产物，不进 git）
│   ├── series/            栏目模板
│   └── tools/             渲染和发布工具
└── xhs_output/            小红书图文工作资料
    ├── records/           已发布书单和已评论笔记的台账
    ├── drafts/            图文草稿
    └── preview/           待检查的图文预览
```

## 今日头条发布

在 `toutiao-writing/` 执行头条写作与发布。全流程：选题 → 案例检索 → 成稿 → 模板配图 → 排版转换 → ego-browser 填进头条后台。

- 写作方法与文体配方：[toutiao-writing/SKILL.md](toutiao-writing/SKILL.md)
- 配图引擎提供封面、钱链解剖、对比、链条、时间线、核对清单、引文卡、多方案对照表和条形图。[模板与用法](toutiao-writing/image-engine/README.md)
- 后台发布流程（含全部踩坑规则）：[toutiao-writing/publish.md](toutiao-writing/publish.md)

核心边界：**AI 负责到「填好后台」，发布按钮永远用户确认后点**。发布时必勾「引用AI」声明。

## 小红书图文发布

在 `xiaohongshu-skills/` 执行书单脚本。单本书用 `scripts/publish_deep_review.py`，跨书主题用 `scripts/publish_thematic_series.py`。登录检查、查重和定时发布步骤见[书单发布指南](xiaohongshu-skills/skills/xhs-book-publish/SKILL.md)。

书单发布记录保存在本地 `xhs_output/records/published_books.json`。换机器时，从自己的备份恢复这份台账后再执行发布查重。[已评论笔记](xhs_output/records/commented_posts.json)

## 小红书视频发布

在 `video-studio/` 制作视频。每期的 `episode.json`、封面、成片和 `publish/status.md` 放在同一个单集目录。通过 `ego-browser` 在创作者后台发布，核对状态后写回该集记录。[视频工作指南](video-studio/README.md)

## 发布确认、状态核对与 48 小时复盘

从 `xiaohongshu-skills/` 执行下列命令。图文用书单脚本的 `--prepare <目录>` 生成预览和提交文件。视频使用单集目录里的成片、封面和发布文案。备齐素材后，和用户一起确认标题、正文、话题、图片顺序或视频、封面、可见范围、发布时间和内容类型声明。内部期数放在单集目录与归档记录里。用 `publish_draft.py approve` 保存确认稿，用 `verify` 核对当前文件。确认稿选择「笔记含AI合成内容」时，在 `approve` 命令中加 `--ai-declaration`。

```sh
uv run python scripts/publish_draft.py approve --help
uv run python scripts/publish_draft.py verify --draft <确认稿.json>
```

图文用原书单脚本的 `--approved-draft <确认稿.json>` 提交。视频通过 `ego-browser` 按 `verify` 输出填写表单，核对画面和设置后，在点击发布前运行 `uv run python scripts/staged_book.py --begin <确认稿.json>` 登记提交。表单确认稿有变化时重新确认。提交超时就按笔记 ID 或完整标题核对后台记录，核实结果后再处理。同一份确认稿已有提交记录时，脚本会拒绝再次提交。

提交成功后如果不再需要图片，可在 `--approved-draft` 命令后加 `--clean-media`。脚本只在收据为成功状态时删除确认稿列出的图片，保留文案、确认稿和回执；图片删掉后无法按原样重新生成。采集快照默认只保留最近 5 份，可用 `--keep` 调整，含 48 小时复盘的目录不会被清理。

```sh
node scripts/capture_creator.mjs --out ../xhs_output/reviews
uv run python scripts/update_scheduled_status.py --snapshot <采集目录>/creator.json --title '确认后的标题'
uv run python scripts/update_scheduled_status.py --snapshot <采集目录>/creator.json --episodes ../video-studio/episodes --dry-run
uv run python scripts/update_scheduled_status.py --snapshot <采集目录>/creator.json --episodes ../video-studio/episodes
```

状态以创作者后台回填，图文写入发布台账，视频写入单集 `publish/platform.json`。查询结果为空时，扩大采集页数或到后台复核该笔记。台账 `.bak` 保留上一个有效版本，写入相关测试使用临时目录。

需要做 48 小时复盘时，在发布后 48–54 小时运行采集，再用快照目录中的发布清单和指标生成报告。报告按笔记 ID 匹配最接近 48 小时的观测。图文看曝光、封面点击率和收藏数，视频看 2 秒退出率、平均观看时长和完播率。平台未提供的字段显示为缺失。

```sh
uv run python scripts/review_48h.py --manifest <采集目录>/publications.json --metrics <采集目录>/metrics.json --records ../xhs_output/reviews/review_history.json
```

## Git

主仓库 `git@github.com:CrDym/media-publish-skill.git`（分支 `main`）管理代码，包括 `xiaohongshu-skills/`。书单发布记录、视频、图片、草稿、依赖与本地工具配置由 Git 忽略。小红书工具源自 `autoclaw-cc/xiaohongshu-skills`，署名和许可证见 [MIT LICENSE](xiaohongshu-skills/LICENSE)。
