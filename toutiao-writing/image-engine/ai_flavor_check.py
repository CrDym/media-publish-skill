#!/usr/bin/env python3
"""AI 味扫描器：量化检查中文文章的 AI 写作痕迹。

三层检查：
  A. 套话层：AI 高频套话/禁用词命中（FAIL 级）
  B. 指纹层：连接词指纹、对称结构、句长方差（WARN 级）
  C. 结构层：结尾升华、排比密度、口语缺失（WARN 级）

用法：python3 ai_flavor_check.py <正文.txt>
退出码：0=PASS 1=有WARN 2=有FAIL
"""
import re
import sys
from pathlib import Path

# ─── A 层：套话库（命中即 FAIL）───────────────────────────────────
BANNED = [
    # 连接词套话
    "首先", "其次", "综上所述", "总而言之", "总的来说", "值得注意的是",
    "由此可见", "众所周知", "毫无疑问", "不可否认", "显而易见",
    # 空洞大词
    "赋能", "抓手", "闭环", "生态化反", "底层逻辑", "顶层设计",
    "心智模型", "认知升级", "降本增效", "提质增效",
    # 夸大象征
    "深刻改变", "彻底颠覆", "重塑格局", "重新定义", "范式转移",
    "历史性时刻", "划时代", "里程碑式",
    # 开头结尾套话
    "在当今", "在这个", "随着.*的不断", "在.*的时代",
    "未来可期", "让我们共同期待", "一起向未来", "携手共进",
    "让我们一起", "希望对你有所帮助", "希望对你有所启发",
]

# 「不仅……更……」「不是……而是……」排比（拆开单独查）
PARALLEL = [
    (r"不仅.{0,12}(?:更|还|也|而且)", "不仅…更… 排比"),
    (r"不仅仅是.{0,15}而是", "不仅仅是…而是… 升华"),
    (r"不是.{0,10}而是.{0,10}(?:的|了|是)", "不是…而是… 假靶子"),
]

# ─── B 层：指纹特征 ─────────────────────────────────────────────
# 高频 AI 连接词（按密度计）
CONNECTORS = [
    "然而", "因此", "此外", "与此同时", "另一方面", "值得一提的是",
    "事实上", "实际上", "显然", "当然", "确实", "无疑",
    "更加重要", "最为关键", "不可忽视", "毋庸置疑",
]

# 口语/真人痕迹（密度过低则 WARN）
HUMAN_MARKERS = [
    "你", "我", "咱", "妈", "爸", "孩子", "老人",
    "说白了", "讲真", "说实话", "你看", "你想", "别急", "好家伙",
    "回事", "玩意儿", "家伙", "搁", "咋", "啥",
]

# ─── C 层：结构特征 ─────────────────────────────────────────────
END_CLICHES = [
    "未来可期", "一起向未来", "携手共进", "共创美好",
    "愿每一个", "愿你", "希望我们都能", "让世界更美好",
    "时间会给出答案", "让我们拭目以待",
]


def load_text(path: str):
    lines = Path(path).read_text(encoding="utf-8").split("\n")
    title = lines[0].strip() if lines else ""
    body = "\n".join(lines[1:])
    return title, body


def check_a(text):
    hits = []
    for pat in BANNED:
        for m in re.finditer(re.escape(pat) if ".*" not in pat else pat, text):
            ctx = text[max(0, m.start()-15):m.end()+15].replace("\n", " ")
            hits.append((pat, ctx))
            break  # 同词只记一次
    for pat, name in PARALLEL:
        for m in re.finditer(pat, text):
            ctx = text[max(0, m.start()-10):m.end()+10].replace("\n", " ")
            hits.append((name, ctx))
            break
    return hits


def check_b(text):
    # 连接词指纹：命中不同连接词的种类数
    found = {c for c in CONNECTORS if c in text}
    # 句长方差：AI 文句子长度均匀（低方差）
    sentences = re.split(r"[。！？!?\n]", text)
    lengths = [len(s.strip()) for s in sentences if len(s.strip()) >= 4]
    if len(lengths) >= 8:
        mean = sum(lengths) / len(lengths)
        var = sum((x - mean) ** 2 for x in lengths) / len(lengths)
        cv = (var ** 0.5) / mean if mean else 0  # 变异系数
    else:
        cv = None
    # 真人痕迹密度
    human_hits = sum(text.count(m) for m in HUMAN_MARKERS)
    return {"connectors": sorted(found), "conn_count": len(found),
            "sent_cv": cv, "human_hits": human_hits, "sentences": len(lengths)}


def check_c(text, title):
    # 结尾升华：最后 200 字命中结尾套话
    tail = text[-250:]
    end_hits = [c for c in END_CLICHES if c in tail]
    # 排比密度：「，」「、」连续并列（粗略检测对称列举）
    parallel_dense = len(re.findall(r"[，、][^，。！？]{1,8}[、]", text))
    # 全角引号「」使用（你的风格里有，但不是 AI 味指标）
    return {"end_hits": end_hits, "parallel_dense": parallel_dense}


def report(path):
    title, body = load_text(path)
    a = check_a(body)
    b = check_b(body)
    c = check_c(body, title)

    fails = a
    warns = []
    if b["conn_count"] >= 6:
        warns.append(f"连接词指纹过密：命中 {b['conn_count']} 种 → {b['connectors']}")
    if b["sent_cv"] is not None and b["sent_cv"] < 0.55:
        warns.append(f"句长过于均匀：变异系数 {b['sent_cv']:.2f}（AI 文常 <0.55）")
    if b["human_hits"] < 15:
        warns.append(f"真人痕迹过少：仅 {b['human_hits']} 处（扒皮文体应有较多口语/称呼）")
    if c["end_hits"]:
        warns.append(f"结尾升华命中：{c['end_hits']}")
    if c["parallel_dense"] >= 8:
        warns.append(f"并列排比密度偏高：{c['parallel_dense']} 处")

    print(f"# AI 味扫描报告\n")
    print(f"文件：{path}")
    print(f"标题：{title}\n")
    print(f"## A 套话层（FAIL）：{len(fails)} 处")
    for pat, ctx in fails:
        print(f"  ❌ {pat} → 「{ctx}」")
    if not fails:
        print("  ✅ 无命中")
    print(f"\n## B 指纹层（WARN）：{len(warns)} 项")
    for w in warns:
        print(f"  ⚠️  {w}")
    if not warns:
        print("  ✅ 无命中")
    print(f"\n## 量化指标")
    print(f"  连接词种类: {b['conn_count']}")
    print(f"  句长变异系数: {b['sent_cv']:.2f}" if b['sent_cv'] else "  句长变异系数: 样本不足")
    print(f"  真人痕迹词: {b['human_hits']} 处")
    print(f"  并列排比密度: {c['parallel_dense']} 处")

    print(f"\n## 结论")
    if fails:
        print("  ❌ FAIL —— 有 AI 套话，必须改")
        return 2
    if warns:
        print("  ⚠️  WARN —— 有可疑痕迹，建议人工复核")
        return 1
    print("  ✅ PASS")
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(0)
    sys.exit(report(sys.argv[1]))
