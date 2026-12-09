"""生成参考风格卡片：主图 + 摘录卡 + 提问卡"""

import os
import random
from functools import lru_cache

from paths import FONT_PATH as SHARED_FONT_PATH
from paths import OUTPUT_DIR as SHARED_OUTPUT_DIR
from PIL import Image, ImageDraw, ImageFont

# ── 模板1：暖米色（默认） ──
TEMPLATE_WARM = {
    "bg": (210, 201, 187),
    "text": (152, 47, 46),
    "accent": (180, 120, 80),
    "line": (200, 180, 160),
    "name": "暖米色",
}

# ── 模板2：暗夜金 ──
TEMPLATE_DARK = {
    "bg": (25, 25, 30),
    "text": (218, 165, 32),
    "accent": (180, 140, 60),
    "line": (60, 60, 70),
    "name": "暗夜金",
}

# ── 模板3：极简白 ──
TEMPLATE_WHITE = {
    "bg": (250, 250, 250),
    "text": (30, 30, 30),
    "accent": (120, 120, 120),
    "line": (220, 220, 220),
    "name": "极简白",
}

FONT_PATH = str(SHARED_FONT_PATH)
OUTPUT_DIR = str(SHARED_OUTPUT_DIR)
BG = (210, 201, 187)
RED = (152, 47, 46)
W, H = 1080, 1443
LEFT = 110


@lru_cache(maxsize=12)
def _effect_overlay(template, size):
    """Cache subtle texture overlays so preview batches do not redraw pixels per card."""
    width, height = size
    scale = 6
    small_size = (max(1, width // scale), max(1, height // scale))
    overlay = Image.new("RGBA", small_size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    if template == "dark":
        for y in range(small_size[1]):
            intensity = max(0, int(40 * (1 - y / small_size[1]) ** 1.2))
            for x in range(small_size[0]):
                dx = abs(x - small_size[0] / 2) / (small_size[0] / 2)
                a = max(0, int(intensity * (1 - dx * 0.2)))
                if a > 0:
                    draw.point((x, y), fill=(255, 215, 0, a))
    elif template == "white":
        for y in range(small_size[1]):
            intensity = max(0, int(10 * (1 - y / small_size[1])))
            for x in range(small_size[0]):
                dx = abs(x - small_size[0] / 2) / (small_size[0] / 2)
                a = max(0, int(intensity * (1 - dx * 0.1)))
                if a > 0:
                    draw.point((x, y), fill=(200, 200, 200, a))
    else:
        for y in range(small_size[1]):
            intensity = max(0, int(28 * (1 - y / small_size[1]) ** 1.5))
            for x in range(small_size[0]):
                dx = abs(x - small_size[0] / 2) / (small_size[0] / 2)
                a = max(0, int(intensity * (1 - dx * 0.3)))
                if a > 0:
                    draw.point((x, y), fill=(255, 250, 240, a))

    vignette = Image.new("RGBA", small_size, (0, 0, 0, 0))
    vdraw = ImageDraw.Draw(vignette)
    cx, cy = small_size[0] / 2, small_size[1] / 2
    md = (cx**2 + cy**2) ** 0.5
    strength = 30 if template == "dark" else 18
    if template != "white":
        for y in range(small_size[1]):
            for x in range(small_size[0]):
                d = ((x - cx) ** 2 + (y - cy) ** 2) ** 0.5
                a = max(0, int(strength * (d / md) ** 2))
                if a > 0:
                    color = (0, 0, 0, a) if template == "dark" else (30, 20, 10, a)
                    vdraw.point((x, y), fill=color)
        overlay = Image.alpha_composite(overlay, vignette)

    if template == "warm":
        grain = Image.new("RGBA", small_size, (0, 0, 0, 0))
        gdraw = ImageDraw.Draw(grain)
        rng = random.Random(42)
        for _ in range(small_size[0] * small_size[1] // 4):
            x, y = rng.randint(0, small_size[0] - 1), rng.randint(0, small_size[1] - 1)
            shade = 128 + rng.randint(-12, 12)
            gdraw.point((x, y), fill=(shade, shade, shade, rng.randint(2, 10)))
        overlay = Image.alpha_composite(overlay, grain)

    return overlay.resize(size, Image.Resampling.BILINEAR)


def get_template(name="warm"):
    """获取模板配置"""
    templates = {
        "warm": TEMPLATE_WARM,
        "dark": TEMPLATE_DARK,
        "white": TEMPLATE_WHITE,
    }
    return templates.get(name, TEMPLATE_WARM)


def soften_layout_template(tpl, template="warm"):
    """Use gentler warm tones for framed layouts so layers do not feel pasted on."""
    if template != "warm":
        return tpl
    softened = dict(tpl)
    softened.update(
        {
            "text": (138, 58, 54),
            "accent": (151, 113, 88),
            "line": (190, 177, 158),
        }
    )
    return softened


def get_paper_color(template="warm"):
    if template == "dark":
        return (38, 37, 42)
    if template == "warm":
        return (222, 215, 202)
    return (248, 248, 245)


def add_light_effect(img):
    base = img.convert("RGBA")
    base = Image.alpha_composite(base, _effect_overlay("warm", img.size))
    return base.convert("RGB")


def add_dark_effect(img):
    """暗夜金模板特效"""
    base = img.convert("RGBA")
    base = Image.alpha_composite(base, _effect_overlay("dark", img.size))
    return base.convert("RGB")


def add_white_effect(img):
    """极简白模板特效"""
    base = img.convert("RGBA")
    base = Image.alpha_composite(base, _effect_overlay("white", img.size))
    return base.convert("RGB")


def center_x(draw, text, font):
    bbox = draw.textbbox((0, 0), text, font=font)
    return (W - (bbox[2] - bbox[0])) // 2


def wrap_text(draw, text, font, max_width):
    """按最大宽度换行，返回行列表"""
    lines = []
    current = ""
    for ch in text:
        test = current + ch
        bbox = draw.textbbox((0, 0), test, font=font)
        if bbox[2] - bbox[0] > max_width and current:
            lines.append(current)
            current = ch
        else:
            current = test
    if current:
        lines.append(current)
    return lines


def draw_centered_lines(draw, lines, font, start_y, color, line_spacing=10):
    """居中绘制多行文字"""
    y = start_y
    for line in lines:
        draw.text((center_x(draw, line, font), y), line, fill=color, font=font)
        bbox = draw.textbbox((0, 0), line, font=font)
        y += (bbox[3] - bbox[1]) + line_spacing
    return y


def draw_left_lines(draw, lines, font, left, start_y, color, line_spacing=10):
    """左对齐绘制多行文字"""
    y = start_y
    for line in lines:
        draw.text((left, y), line, fill=color, font=font)
        bbox = draw.textbbox((0, 0), line, font=font)
        y += (bbox[3] - bbox[1]) + line_spacing
    return y


def draw_card_footer(draw, text, font, color, y=H - 165):
    bbox = draw.textbbox((0, 0), text, font=font)
    draw.text((W - (bbox[2] - bbox[0]) - 70, y), text, fill=color, font=font)


def draw_label_bar(draw, label, font, tpl, y=118):
    draw.text((LEFT, y), label, fill=tpl["accent"], font=font)
    draw.line([(LEFT, y + 58), (W - LEFT, y + 58)], fill=tpl["line"], width=2)


def draw_editorial_frame(draw, tpl, label, index_text="", label_font=None, index_font=None):
    top = 126
    bottom = H - 170
    draw.line([(LEFT, top), (W - LEFT, top)], fill=tpl["line"], width=2)
    draw.line([(LEFT, bottom), (W - LEFT, bottom)], fill=tpl["line"], width=2)
    if label_font:
        draw.text((LEFT, top + 36), label, fill=tpl["accent"], font=label_font)
    if index_text and index_font:
        bbox = draw.textbbox((0, 0), index_text, font=index_font)
        draw.text(
            (W - LEFT - (bbox[2] - bbox[0]), top + 18),
            index_text,
            fill=tpl["line"],
            font=index_font,
        )


def apply_template_effect(img, template="warm"):
    if template == "dark":
        return add_dark_effect(img)
    if template == "white":
        return add_white_effect(img)
    return add_light_effect(img)


def save_card(img, out_path, template="warm"):
    img = apply_template_effect(img, template)
    img.save(out_path, "PNG")
    print(out_path)


def extract_question(content):
    """从正文中提取 💮 之后的提问文字"""
    for line in content.split("\n"):
        if "💬" in line:
            q = line.split("💬", 1)[1].strip()
            q = q.strip('"').strip('"').strip('"').strip("「").strip("」")
            if q:
                return q
    return "哪一句话让你看到了自己的影子？"


# ── 主图：大标题(加大字号+上移+装饰线) → 书名+作者(缩小下移) → 萤火金句居中 ──
def make_main_card(out_path, title, book_name, author, template="warm", layout="magazine"):
    tpl = get_template(template)
    img = Image.new("RGB", (W, H), tpl["bg"])
    draw = ImageDraw.Draw(img)
    try:
        ft = ImageFont.truetype(FONT_PATH, 100)
        fb = ImageFont.truetype(FONT_PATH, 32)
        fw = ImageFont.truetype(FONT_PATH, 24)
    except Exception:
        ft = fb = fw = ImageFont.load_default()

    if layout == "chapter":
        tpl = soften_layout_template(tpl, template)
        try:
            ft = ImageFont.truetype(FONT_PATH, 88)
            fb = ImageFont.truetype(FONT_PATH, 34)
            fw = ImageFont.truetype(FONT_PATH, 24)
            label_font = ImageFont.truetype(FONT_PATH, 30)
        except Exception:
            ft = fb = fw = label_font = ImageFont.load_default()
        draw.rectangle([0, 0, 18, H], fill=tpl["line"])
        draw.text((LEFT, 126), "01", fill=tpl["accent"], font=ft)
        draw.text((LEFT + 138, 156), "BOOK NOTES", fill=tpl["accent"], font=label_font)
        draw.line([(LEFT, 260), (W - LEFT, 260)], fill=tpl["line"], width=1)
        title_lines = wrap_text(draw, title, ft, W - LEFT * 2)
        end_y = draw_left_lines(draw, title_lines, ft, LEFT, 390, tpl["text"], 16)
        draw.line([(LEFT, end_y + 46), (W - LEFT, end_y + 46)], fill=tpl["line"], width=1)
        draw.text((LEFT, end_y + 84), f"《{book_name}》", fill=tpl["text"], font=fb)
        draw.text((LEFT, end_y + 134), author, fill=tpl["accent"], font=fb)
        draw.text((center_x(draw, "萤火金句", fw), H - 80), "萤火金句", fill=tpl["text"], font=fw)
        save_card(img, out_path, template)
        return

    if layout == "editorial":
        tpl = soften_layout_template(tpl, template)
        try:
            ft = ImageFont.truetype(FONT_PATH, 100)
            fb = ImageFont.truetype(FONT_PATH, 34)
            fw = ImageFont.truetype(FONT_PATH, 24)
            fl = ImageFont.truetype(FONT_PATH, 30)
            fi = ImageFont.truetype(FONT_PATH, 66)
        except Exception:
            ft = fb = fw = fl = fi = ImageFont.load_default()
        draw_editorial_frame(draw, tpl, "本期选书", "01", fl, fi)
        title_lines = wrap_text(draw, title, ft, W - LEFT * 2)
        total_h = len(title_lines) * 112
        start_y = max(325, (H - total_h) // 2 - 70)
        end_y = draw_left_lines(draw, title_lines, ft, LEFT, start_y, tpl["text"], 18)
        meta_y = end_y + 78
        draw.text((LEFT, meta_y), f"《{book_name}》", fill=tpl["text"], font=fb)
        draw.text((LEFT, meta_y + 54), author, fill=tpl["accent"], font=fb)
        draw.text((center_x(draw, "萤火金句", fw), H - 80), "萤火金句", fill=tpl["text"], font=fw)
        save_card(img, out_path, template)
        return

    if layout == "quote_wall":
        try:
            ft = ImageFont.truetype(FONT_PATH, 76)
            fb = ImageFont.truetype(FONT_PATH, 34)
            fw = ImageFont.truetype(FONT_PATH, 24)
            fl = ImageFont.truetype(FONT_PATH, 28)
        except Exception:
            ft = fb = fw = fl = ImageFont.load_default()
        draw.text((LEFT, 110), "QUOTE WALL", fill=tpl["accent"], font=fl)
        draw.line([(LEFT, 168), (W - LEFT, 168)], fill=tpl["line"], width=2)
        for x, y in [(95, 255), (560, 410), (120, 720), (560, 900)]:
            draw.rounded_rectangle(
                [x, y, x + 390, y + 190],
                radius=20,
                outline=tpl["line"],
                width=2,
            )
        title_lines = wrap_text(draw, title, ft, W - LEFT * 2)
        draw_left_lines(draw, title_lines, ft, LEFT, 520, tpl["text"], 14)
        draw.text((LEFT, H - 205), f"《{book_name}》 · {author}", fill=tpl["text"], font=fb)
        draw.text((center_x(draw, "萤火金句", fw), H - 82), "萤火金句", fill=tpl["text"], font=fw)
        save_card(img, out_path, template)
        return

    # 顶部装饰线
    line_y = 120
    draw.line([(LEFT, line_y), (W - LEFT, line_y)], fill=tpl["line"], width=3)

    # 大标题 左对齐，超宽自动换行，字号100px（平衡大小和换行）
    max_w = W - LEFT * 2
    title_lines = wrap_text(draw, title, ft, max_w)
    # 标题垂直居中偏上
    start_y = 260
    end_y = draw_left_lines(draw, title_lines, ft, LEFT, start_y, tpl["text"], line_spacing=16)

    # 底部装饰线
    line_y2 = end_y + 50
    draw.line([(LEFT, line_y2), (W - LEFT, line_y2)], fill=tpl["line"], width=2)

    # 书名+作者 缩小字号，放在底部偏上，使用主文字色而非强调色
    book_line = f"《{book_name}》· {author}"
    draw.text((LEFT, line_y2 + 25), book_line, fill=tpl["text"], font=fb)

    # 萤火金句 居中底部
    wm = "萤火金句"
    draw.text((center_x(draw, wm, fw), H - 70), wm, fill=tpl["text"], font=fw)

    save_card(img, out_path, template)


# ── 摘录卡：摘录正文(左对齐可换行) → 底部居右书名+作者 → 底部居中萤火金句 ──
def make_quote_card(
    out_path,
    title,
    book_name,
    author,
    quote_text,
    template="warm",
    layout="magazine",
    index=0,
):
    tpl = get_template(template)
    img = Image.new("RGB", (W, H), tpl["bg"])
    draw = ImageDraw.Draw(img)
    try:
        fq = ImageFont.truetype(FONT_PATH, 80)
        fb = ImageFont.truetype(FONT_PATH, 38)
        fw = ImageFont.truetype(FONT_PATH, 26)
    except Exception:
        fq = fb = fw = ImageFont.load_default()

    if layout == "chapter":
        tpl = soften_layout_template(tpl, template)
        try:
            fq = ImageFont.truetype(FONT_PATH, 72)
            fb = ImageFont.truetype(FONT_PATH, 32)
            fw = ImageFont.truetype(FONT_PATH, 24)
            label_font = ImageFont.truetype(FONT_PATH, 30)
        except Exception:
            fq = fb = fw = label_font = ImageFont.load_default()
        draw.rectangle([0, 0, 18, H], fill=tpl["line"])
        draw.text((LEFT, 120), f"{index + 1:02d}", fill=tpl["accent"], font=fq)
        draw.text((LEFT + 120, 148), "QUOTE", fill=tpl["accent"], font=label_font)
        draw.line([(LEFT, 260), (W - LEFT, 260)], fill=tpl["line"], width=1)
        wrapped = wrap_text(draw, quote_text, fq, W - LEFT * 2)
        end_y = draw_left_lines(draw, wrapped, fq, LEFT, 430, tpl["text"], 18)
        draw.line([(LEFT, end_y + 70), (W - LEFT, end_y + 70)], fill=tpl["line"], width=1)
        draw.text((LEFT, H - 190), f"《{book_name}》 · {author}", fill=tpl["text"], font=fb)
        draw.text((center_x(draw, "萤火金句", fw), H - 80), "萤火金句", fill=tpl["text"], font=fw)
        save_card(img, out_path, template)
        return

    if layout == "editorial":
        tpl = soften_layout_template(tpl, template)
        try:
            fq = ImageFont.truetype(FONT_PATH, 80)
            fb = ImageFont.truetype(FONT_PATH, 32)
            fw = ImageFont.truetype(FONT_PATH, 24)
            fl = ImageFont.truetype(FONT_PATH, 30)
            fi = ImageFont.truetype(FONT_PATH, 58)
        except Exception:
            fq = fb = fw = fl = fi = ImageFont.load_default()
        draw_editorial_frame(draw, tpl, "精选摘录", f"{index + 1:02d}", fl, fi)
        wrapped = wrap_text(draw, quote_text, fq, W - LEFT * 2)
        total_h = len(wrapped) * 92
        start_y = max(360, (H - total_h) // 2 - 20)
        end_y = draw_left_lines(draw, wrapped, fq, LEFT, start_y, tpl["text"], 16)
        source_y = max(end_y + 84, H - 270)
        draw.text((LEFT, source_y), f"《{book_name}》 · {author}", fill=tpl["accent"], font=fb)
        draw.text((center_x(draw, "萤火金句", fw), H - 80), "萤火金句", fill=tpl["text"], font=fw)
        save_card(img, out_path, template)
        return

    if layout == "quote_wall":
        try:
            fq = ImageFont.truetype(FONT_PATH, 62)
            fb = ImageFont.truetype(FONT_PATH, 30)
            fw = ImageFont.truetype(FONT_PATH, 24)
        except Exception:
            fq = fb = fw = ImageFont.load_default()
        draw.text((LEFT, 118), f"QUOTE {index + 1:02d}", fill=tpl["accent"], font=fb)
        x_offsets = [90, 150, 110, 190]
        y = 260
        for block_index, line in enumerate(wrap_text(draw, quote_text, fq, W - LEFT * 2 - 60)):
            x = x_offsets[block_index % len(x_offsets)]
            draw.rounded_rectangle(
                [x, y - 30, W - x, y + 92],
                radius=20,
                outline=tpl["line"],
                width=2,
            )
            draw.text((x + 30, y), line, fill=tpl["text"], font=fq)
            y += 150
        draw.text((LEFT, H - 190), f"《{book_name}》 · {author}", fill=tpl["accent"], font=fb)
        draw.text((center_x(draw, "萤火金句", fw), H - 80), "萤火金句", fill=tpl["text"], font=fw)
        save_card(img, out_path, template)
        return

    # 摘录正文 左对齐，超宽自动换行（整句话自动换行，不断句）
    max_w = W - LEFT * 2  # 左右边距
    y = 480
    wrapped = wrap_text(draw, quote_text, fq, max_w)
    y = draw_left_lines(draw, wrapped, fq, LEFT, y, tpl["text"], line_spacing=10)

    # 底部居右：书名+作者（往上移）
    book_line = f"《{book_name}》 {author}"
    bbox = draw.textbbox((0, 0), book_line, font=fb)
    bw = bbox[2] - bbox[0]
    draw.text((W - bw - 60, H - 170), book_line, fill=tpl["text"], font=fb)

    # 底部居中：萤火金句
    wm = "萤火金句"
    draw.text((center_x(draw, wm, fw), H - 70), wm, fill=tpl["text"], font=fw)

    save_card(img, out_path, template)


# ── 提问卡：大字提问居中 → 萤火金句居中底部 ──


def make_question_card(out_path, question, template="warm", layout="magazine"):
    tpl = get_template(template)
    img = Image.new("RGB", (W, H), tpl["bg"])
    draw = ImageDraw.Draw(img)
    try:
        ft = ImageFont.truetype(FONT_PATH, 80)
        fw = ImageFont.truetype(FONT_PATH, 26)
    except Exception:
        ft = fw = ImageFont.load_default()

    # 去掉引号
    question = question.strip().strip('"').strip('"').strip('"').strip("「").strip("」")

    if layout == "chapter":
        tpl = soften_layout_template(tpl, template)
        try:
            ft = ImageFont.truetype(FONT_PATH, 74)
            fw = ImageFont.truetype(FONT_PATH, 24)
            label_font = ImageFont.truetype(FONT_PATH, 34)
        except Exception:
            ft = fw = label_font = ImageFont.load_default()
        draw.rectangle([0, 0, 18, H], fill=tpl["line"])
        draw.text((LEFT, 142), "END", fill=tpl["accent"], font=label_font)
        draw.line([(LEFT, 235), (W - LEFT, 235)], fill=tpl["line"], width=1)
        q_lines = wrap_text(draw, question, ft, W - LEFT * 2)
        total_h = len(q_lines) * 88
        draw_left_lines(draw, q_lines, ft, LEFT, (H - total_h) // 2, tpl["text"], 18)
        draw.line([(LEFT, H - 210), (W - LEFT, H - 210)], fill=tpl["line"], width=1)
        draw.text((center_x(draw, "萤火金句", fw), H - 80), "萤火金句", fill=tpl["text"], font=fw)
        save_card(img, out_path, template)
        return

    if layout == "editorial":
        tpl = soften_layout_template(tpl, template)
        try:
            ft = ImageFont.truetype(FONT_PATH, 80)
            fw = ImageFont.truetype(FONT_PATH, 24)
            fl = ImageFont.truetype(FONT_PATH, 30)
            fi = ImageFont.truetype(FONT_PATH, 58)
        except Exception:
            ft = fw = fl = fi = ImageFont.load_default()
        draw_editorial_frame(draw, tpl, "留给你", "末页", fl, fi)
        q_lines = wrap_text(draw, question, ft, W - LEFT * 2)
        total_h = len(q_lines) * 94
        draw_left_lines(draw, q_lines, ft, LEFT, (H - total_h) // 2 - 20, tpl["text"], 18)
        draw.text((center_x(draw, "萤火金句", fw), H - 80), "萤火金句", fill=tpl["text"], font=fw)
        save_card(img, out_path, template)
        return

    if layout == "quote_wall":
        try:
            ft = ImageFont.truetype(FONT_PATH, 68)
            fw = ImageFont.truetype(FONT_PATH, 24)
            fl = ImageFont.truetype(FONT_PATH, 30)
        except Exception:
            ft = fw = fl = ImageFont.load_default()
        draw.text((LEFT, 130), "YOUR TURN", fill=tpl["accent"], font=fl)
        draw.line([(LEFT, 190), (W - LEFT, 190)], fill=tpl["line"], width=2)
        q_lines = wrap_text(draw, question, ft, W - LEFT * 2)
        y = 405
        for line in q_lines:
            draw.rounded_rectangle(
                [LEFT, y - 30, W - LEFT, y + 94],
                radius=18,
                outline=tpl["line"],
                width=2,
            )
            draw.text((LEFT + 30, y), line, fill=tpl["text"], font=ft)
            y += 150
        draw.text((center_x(draw, "萤火金句", fw), H - 80), "萤火金句", fill=tpl["text"], font=fw)
        save_card(img, out_path, template)
        return

    # 提问文字 居中，超宽自动换行
    max_w = W - LEFT * 2
    q_lines = wrap_text(draw, question, ft, max_w)
    # 垂直居中
    total_h = len(q_lines) * 94 - 14
    start_y = (H - total_h) // 2
    draw_centered_lines(draw, q_lines, ft, start_y, tpl["text"], line_spacing=14)

    # 萤火金句 居中底部
    wm = "萤火金句"
    draw.text((center_x(draw, wm, fw), H - 80), wm, fill=tpl["text"], font=fw)

    save_card(img, out_path, template)


# ── 洞察卡：顶部标签 + 主洞察语（居中大字）+ 解读副文本（较小） ──
def make_insight_card(out_path, insight, book_name, author, template="warm"):
    tpl = get_template(template)
    img = Image.new("RGB", (W, H), tpl["bg"])
    draw = ImageDraw.Draw(img)
    try:
        ft = ImageFont.truetype(FONT_PATH, 70)
        fb = ImageFont.truetype(FONT_PATH, 34)
        fw = ImageFont.truetype(FONT_PATH, 24)
        fl = ImageFont.truetype(FONT_PATH, 28)
    except Exception:
        ft = fb = fw = fl = ImageFont.load_default()

    # 顶部装饰线
    line_y = 80
    draw.line([(LEFT, line_y), (W - LEFT, line_y)], fill=tpl["line"], width=2)

    # 顶部标签
    label = "📖 洞察"
    draw.text((LEFT, 100), label, fill=tpl["accent"], font=fl)

    # 主洞察语：居中大字，超宽自动换行
    max_w = W - LEFT * 2
    wrapped = wrap_text(draw, insight, ft, max_w)
    total_h = len(wrapped) * 80 - 14
    start_y = (H - total_h) // 2 - 20
    draw_centered_lines(draw, wrapped, ft, start_y, tpl["text"], line_spacing=16)

    # 底部装饰线
    line_y2 = H - 200
    draw.line([(LEFT, line_y2), (W - LEFT, line_y2)], fill=tpl["line"], width=2)

    # 底部居中：书名+作者
    book_line = f"《{book_name}》· {author}"
    draw.text((center_x(draw, book_line, fb), H - 170), book_line, fill=tpl["text"], font=fb)

    # 底部水印
    wm = "萤火金句"
    draw.text((center_x(draw, wm, fw), H - 70), wm, fill=tpl["text"], font=fw)

    if template == "dark":
        img = add_dark_effect(img)
    elif template == "white":
        img = add_white_effect(img)
    else:
        img = add_light_effect(img)
    img.save(out_path, "PNG")
    print(out_path)


# ── 人物卡：顶部标签 + 人物名（居中大字）+ 经典台词（左对齐）+ 人物标签 ──
def make_character_card(out_path, character_text, book_name, author, template="warm"):
    tpl = get_template(template)
    img = Image.new("RGB", (W, H), tpl["bg"])
    draw = ImageDraw.Draw(img)
    try:
        fn = ImageFont.truetype(FONT_PATH, 80)
        fq = ImageFont.truetype(FONT_PATH, 52)
        ft = ImageFont.truetype(FONT_PATH, 32)
        fw = ImageFont.truetype(FONT_PATH, 24)
        fl = ImageFont.truetype(FONT_PATH, 28)
    except Exception:
        fn = fq = ft = fw = fl = ImageFont.load_default()

    # 顶部装饰线
    draw.line([(LEFT, 80), (W - LEFT, 80)], fill=tpl["line"], width=2)

    # 顶部标签
    label = "👤 人物"
    draw.text((LEFT, 100), label, fill=tpl["accent"], font=fl)

    # 分割人物名和台词（支持中文冒号）
    for sep in ["：", ":", "—", "–"]:
        if sep in character_text:
            parts = character_text.split(sep, 1)
            char_name = parts[0].strip()
            quote = parts[1].strip()
            break
    else:
        char_name = character_text
        quote = ""

    # 人物名 居中偏上
    name_y = 200
    if char_name:
        name_lines = wrap_text(draw, char_name, fn, W - LEFT * 2)
        draw_centered_lines(draw, name_lines, fn, name_y, tpl["text"], line_spacing=16)

    # 台词 左对齐，超宽换行，在人物名下方
    quote_y = name_y + len(name_lines) * 90 if char_name else 200
    if quote:
        wrapped = wrap_text(draw, f'"{quote}"', fq, W - LEFT * 2)
        draw_left_lines(draw, wrapped, fq, LEFT, quote_y, tpl["text"], line_spacing=12)

    # 底部装饰线
    draw.line([(LEFT, H - 200), (W - LEFT, H - 200)], fill=tpl["line"], width=2)

    # 底部居中：书名+作者
    book_line = f"《{book_name}》· {author}"
    draw.text((center_x(draw, book_line, ft), H - 170), book_line, fill=tpl["text"], font=ft)

    # 底部水印
    wm = "萤火金句"
    draw.text((center_x(draw, wm, fw), H - 70), wm, fill=tpl["text"], font=fw)

    if template == "dark":
        img = add_dark_effect(img)
    elif template == "white":
        img = add_white_effect(img)
    else:
        img = add_light_effect(img)
    img.save(out_path, "PNG")
    print(out_path)


# ── 感悟卡：顶部标签 + 主感悟语（居中）+ 金句点缀 ──
def make_reflection_card(out_path, reflection, template="warm"):
    tpl = get_template(template)
    img = Image.new("RGB", (W, H), tpl["bg"])
    draw = ImageDraw.Draw(img)
    try:
        ft = ImageFont.truetype(FONT_PATH, 64)
        fw = ImageFont.truetype(FONT_PATH, 24)
        fl = ImageFont.truetype(FONT_PATH, 28)
    except Exception:
        ft = fw = fl = ImageFont.load_default()

    # 顶部装饰线
    draw.line([(LEFT, 80), (W - LEFT, 80)], fill=tpl["line"], width=2)

    # 顶部标签
    label = "💭 感悟"
    draw.text((center_x(draw, label, fl), 100), label, fill=tpl["accent"], font=fl)

    # 主感悟语 居中，超宽自动换行
    max_w = W - LEFT * 2
    wrapped = wrap_text(draw, reflection, ft, max_w)
    total_h = len(wrapped) * 74 - 14
    start_y = (H - total_h) // 2 - 10
    draw_centered_lines(draw, wrapped, ft, start_y, tpl["text"], line_spacing=14)

    # 底部装饰线
    draw.line([(LEFT, H - 200), (W - LEFT, H - 200)], fill=tpl["line"], width=2)

    # 底部水印
    wm = "萤火金句"
    draw.text((center_x(draw, wm, fw), H - 70), wm, fill=tpl["text"], font=fw)

    if template == "dark":
        img = add_dark_effect(img)
    elif template == "white":
        img = add_white_effect(img)
    else:
        img = add_light_effect(img)
    img.save(out_path, "PNG")
    print(out_path)


# ── 对比卡：上下两条对比内容，左对齐，中间分隔符 ──
# 格式："标签A：内容A||标签B：内容B"
# 排版与金句卡一致：内容左对齐 + 底部居右书名作者 + 底部居中水印
def make_contrast_card(out_path, contrast_text, book_name, author, template="warm"):
    tpl = get_template(template)
    img = Image.new("RGB", (W, H), tpl["bg"])
    draw = ImageDraw.Draw(img)
    try:
        ft = ImageFont.truetype(FONT_PATH, 70)
        fb = ImageFont.truetype(FONT_PATH, 34)
        fw = ImageFont.truetype(FONT_PATH, 24)
    except Exception:
        ft = fb = fw = ImageFont.load_default()

    # 解析对比内容，格式："标签A：内容A||标签B：内容B"
    parts = contrast_text.split("||")
    if len(parts) >= 2:
        part_a = parts[0].strip()
        part_b = parts[1].strip()
    else:
        part_a = contrast_text
        part_b = ""

    label_a, content_a = "", ""
    label_b, content_b = "", ""

    for sep in ["：", ":", "—", "–"]:
        if sep in part_a:
            label_a, content_a = part_a.split(sep, 1)
            label_a = label_a.strip()
            content_a = content_a.strip()
            break
        else:
            content_a = part_a

    for sep in ["：", ":", "—", "–"]:
        if sep in part_b:
            label_b, content_b = part_b.split(sep, 1)
            label_b = label_b.strip()
            content_b = content_b.strip()
            break
        else:
            content_b = part_b

    max_w = W - LEFT * 2
    y = 360

    # 上半部分：标签 + 内容
    if label_a:
        draw.text((LEFT, y), label_a + "：", fill=tpl["accent"], font=ft)
        y += 80
    wrapped_a = wrap_text(draw, content_a, ft, max_w)
    y = draw_left_lines(draw, wrapped_a, ft, LEFT, y, tpl["text"], line_spacing=12)

    y += 30  # 空行分隔

    # 下半部分：标签 + 内容
    if label_b:
        draw.text((LEFT, y), label_b + "：", fill=tpl["accent"], font=ft)
        y += 80
    wrapped_b = wrap_text(draw, content_b, ft, max_w)
    y = draw_left_lines(draw, wrapped_b, ft, LEFT, y, tpl["text"], line_spacing=12)

    # 底部居右：书名+作者
    book_line = f"《{book_name}》· {author}"
    bbox = draw.textbbox((0, 0), book_line, font=fb)
    bw = bbox[2] - bbox[0]
    draw.text((W - bw - 60, H - 170), book_line, fill=tpl["text"], font=fb)

    # 底部居中水印
    wm = "萤火金句"
    draw.text((center_x(draw, wm, fw), H - 70), wm, fill=tpl["text"], font=fw)

    if template == "dark":
        img = add_dark_effect(img)
    elif template == "white":
        img = add_white_effect(img)
    else:
        img = add_light_effect(img)
    img.save(out_path, "PNG")
    print(out_path)


# ── 主题系列主图：大标题(同深度解读字号+装饰线) → 副标题 → 萤火金句 ──
def make_theme_main_card(out_path, theme, subtitle, template="warm"):
    tpl = get_template(template)
    img = Image.new("RGB", (W, H), tpl["bg"])
    draw = ImageDraw.Draw(img)
    try:
        ft = ImageFont.truetype(FONT_PATH, 100)
        fs = ImageFont.truetype(FONT_PATH, 48)
        fw = ImageFont.truetype(FONT_PATH, 26)
    except Exception:
        ft = fs = fw = ImageFont.load_default()

    # 顶部装饰线（与深度解读主图一致）
    line_y = 120
    draw.line([(LEFT, line_y), (W - LEFT, line_y)], fill=tpl["line"], width=3)

    # 大标题 左对齐，超宽自动换行，字号与深度解读主图一致
    max_w = W - LEFT * 2
    title_lines = wrap_text(draw, theme, ft, max_w)
    end_y = draw_left_lines(draw, title_lines, ft, LEFT, 260, tpl["text"], line_spacing=16)

    # 标题下装饰线（与深度解读主图一致）
    line_y2 = end_y + 50
    draw.line([(LEFT, line_y2), (W - LEFT, line_y2)], fill=tpl["line"], width=2)

    # 副标题 左对齐，与标题同色，放在装饰线下方
    sub_lines = wrap_text(draw, subtitle, fs, max_w)
    draw_left_lines(draw, sub_lines, fs, LEFT, line_y2 + 25, tpl["text"], line_spacing=10)

    # 萤火金句 居中底部
    wm = "萤火金句"
    draw.text((center_x(draw, wm, fw), H - 80), wm, fill=tpl["text"], font=fw)

    if template == "dark":
        img = add_dark_effect(img)
    elif template == "white":
        img = add_white_effect(img)
    else:
        img = add_light_effect(img)
    img.save(out_path, "PNG")
    print(out_path)


def generate_template_samples(out_dir=None):
    """生成3种模板的示例图片"""
    if out_dir is None:
        out_dir = os.path.join(OUTPUT_DIR, "template_samples")
    os.makedirs(out_dir, exist_ok=True)

    book = "小王子"
    author = "圣埃克苏佩里"
    title = "如果你下午四点钟来，从三点钟开始我就感到幸福"

    templates = ["warm", "dark", "white"]
    for tpl in templates:
        # 主图
        make_main_card(f"{out_dir}/{tpl}_main.png", title, book, author, template=tpl)
        # 摘录卡
        quote = ["如果你下午四点钟来", "从三点钟开始", "我就感到幸福"]
        make_quote_card(f"{out_dir}/{tpl}_quote.png", title, book, author, quote, template=tpl)
        # 提问卡
        make_question_card(
            f"{out_dir}/{tpl}_question.png", "你心里是否也住着一个等待的小王子？", template=tpl
        )

    print(f"\n模板示例已生成到: {out_dir}")
    print("包含3种模板 × 3种卡片 = 9张图片")


if __name__ == "__main__":
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    generate_template_samples()
