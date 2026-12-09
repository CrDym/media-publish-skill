# 文章配图引擎

代码渲染的模板化配图系统。**模板是固定的，变化的是内容**——新文章零设计成本，只填数据。

## 设计前提（已和用户确认）

1. 缩略图应有清楚的阅读重点，例如金额、关键日期或一句引文
2. 风格统一是为公众号/跨平台准备的品牌资产
3. 模板在实践中长出来，用到哪个补哪个，不一次做全
4. 专用管线，不复用视频渲染那套

## 视觉基底（第一版，已验证）

- 深色底 `#14161c`，主色刺目红 `#d42b2b` + 警示金 `#e8b23a`
- 字体统一黑体类（PingFang SC / Hiragino Sans GB），数字 weight 800
- 尺寸 1080×720，渲染时 deviceScaleFactor=2（输出 2160×1440）
- 落款水印通过 `../private/config.local.json` 的 `watermark` 注入（不进 git）；未配置时用通用占位

## 现有模板

| 模板文件 | 用途 | 必填字段 |
|---|---|---|
| `封面.html` | 文章封面 | HOOK(红标签词)、TITLE、SUBTITLE、DATE |
| `钱链解剖.html` | 进价→售价→利润 | TITLE、L1/N1、L2/N2、L3/N3(利润,金框)、SOURCE |
| `对比.html` | 承诺 vs 现实 | TITLE、LABEL1/N1(带删除线)、LABEL2/N2(红框)、DESC1/DESC2、SOURCE |
| `链条.html` | 套路流程 | TITLE、STEPS(数组,最后一步红框)、SOURCE |
| `时间线.html` | 交代事件经过、交接记录或故障修复过程 | TITLE、EVENTS、SOURCE |
| `核对清单.html` | 列出要确认的事项、材料或分工 | TITLE、ITEMS、SOURCE |
| `引文卡.html` | 突出一句有明确出处的采访、公告或记录 | TITLE、QUOTE、ATTRIBUTION、SOURCE |
| `多方案对照表.html` | 按相同维度并排比较 2–3 个方案 | TITLE、OPTIONS、ROWS、SOURCE |
| `条形图.html` | 按相同单位和统计口径比较 2–6 组数值 | TITLE、UNIT、SCOPE、BARS、SOURCE |

## 用法

```bash
cd image-engine
python3 render.py <模板名> <data.json> --out out/<名>.png
```

新模板附带样例，可直接渲染。

```bash
python3 render.py 时间线 examples/时间线.json --out out/时间线.png
python3 render.py 核对清单 examples/核对清单.json --out out/核对清单.png
python3 render.py 引文卡 examples/引文卡.json --out out/引文卡.png
python3 render.py 多方案对照表 examples/多方案对照表.json --out out/多方案对照表.png
python3 render.py 条形图 examples/条形图.json --out out/条形图.png
```

`EVENTS` 支持 1–5 条，每条填 `time` 和 `text`，按文章叙述顺序排列。`ITEMS` 支持 1–5 条字符串。标题建议约 20 字，时间标签约 10 字，单条内容约 26 字以内。`QUOTE` 建议 60 字以内，支持换行。`ATTRIBUTION` 写引文说话人、机构或文件名，`SOURCE` 写已核对的出处。样例供检查版式。

多方案对照表的 `OPTIONS` 按显示顺序填 2–3 个方案名称，`ROWS` 填 1–4 条比较维度。每条用 `label` 填维度名称，用 `values` 依次填各方案对应的文字。方案名称建议约 8 字，维度名称约 6 字，每格约 12 字。

条形图的 `BARS` 按显示顺序填 2–6 组数据。每组用 `label` 填名称（建议约 10 字），用 `value` 填非负数字，支持小数。`UNIT` 写单位，`SCOPE` 写测量时段和样本口径，`SOURCE` 写实际来源。所有条形共用零起点。

两套模板各有一份 `-长内容.json` 样例，可替换命令中的样例路径来查看内容较多时的版式。条形图的样例使用模拟数据。

## AI 味扫描

```bash
python3 ai_flavor_check.py <正文.txt>
```

三层量化检查：A 套话层（FAIL）/ B 指纹层（连接词、句长方差、真人痕迹，WARN）/ C 结构层（结尾升华、排比密度，WARN）。退出码 0=PASS 1=WARN 2=FAIL。阈值按扒皮文体校准——这类文章本身就该有口语、有判断、有梗。

数据 JSON 例子见 output 里已有文章的填充实例。`链条` 模板的 STEPS 是字符串数组。

## 选模板规则（按文章内容）

- 一串钱的传导（进价/售价/利润、成本/溢价）→ `钱链解剖`
- 宣传 vs 实际、广告词 vs 真相 → `对比`
- 3-5 步的套路链条 → `链条`
- 要读者看清事情何时发生 → `时间线`
- 要读者逐项确认材料或分工 → `核对清单`
- 有一句值得单独展示的原话 → `引文卡`
- 要读者按费用、时间等维度挑选方案 → `多方案对照表`
- 有同一口径的数据，需要一眼看出差距 → `条形图`
- 封面每篇必做

## 已知约束（踩过的坑）

- **数字必须分毫不差**——填数据前对着素材来源重核，利润口径别算错
- 中文路径在某些上传场景失败，渲染输出后拷贝到英文路径再用
- 模板高度固定 720px，`链条` 超过 5 步会溢出，4 步以内最稳

## 补新模板的规则

日常遇到在 2 篇以上文章里反复出现的信息结构时，可以提炼成模板。模板用中文命名，延用本页的视觉基底。
