"""生成参考风格卡片 v6：修正布局细节"""

from PIL import Image, ImageDraw, ImageFont
import os
import random
import textwrap

FONT_PATH = "/Users/rockche/Library/Fonts/汇文明朝体.otf"
OUTPUT_DIR = "/Users/rockche/xiaomi-test/xhs_output"
BG = (210, 201, 187)
RED = (152, 47, 46)
W, H = 1080, 1443
LEFT = 110


def add_light_effect(img):
    W, H = img.size
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    for y in range(H):
        intensity = max(0, int(28 * (1 - y / H) ** 1.5))
        for x in range(W):
            dx = abs(x - W / 2) / (W / 2)
            a = max(0, int(intensity * (1 - dx * 0.3)))
            if a > 0:
                odraw.point((x, y), fill=(255, 250, 240, a))
    base = img.convert("RGBA")
    base = Image.alpha_composite(base, overlay)
    grain = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(grain)
    random.seed(42)
    for _ in range(W * H // 8):
        x, y = random.randint(0, W - 1), random.randint(0, H - 1)
        gdraw.point((x, y), fill=(128 + random.randint(-12, 12),) * 3 + (random.randint(2, 10),))
    base = Image.alpha_composite(base, grain)
    vignette = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    vdraw = ImageDraw.Draw(vignette)
    cx, cy = W / 2, H / 2
    md = (cx**2 + cy**2) ** 0.5
    for y in range(0, H, 3):
        for x in range(0, W, 3):
            d = ((x - cx) ** 2 + (y - cy) ** 2) ** 0.5
            a = max(0, int(18 * (d / md) ** 2))
            if a > 0:
                vdraw.rectangle([x, y, x + 2, y + 2], fill=(30, 20, 10, a))
    base = Image.alpha_composite(base, vignette)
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


# ── 主图：大标题(居中可换行) → 书名+作者(小字居中居左) → 萤火金句居中 ──
def make_main_card(out_path, title, book_name, author):
    img = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(img)
    try:
        ft = ImageFont.truetype(FONT_PATH, 64)
        fb = ImageFont.truetype(FONT_PATH, 30)
        fw = ImageFont.truetype(FONT_PATH, 22)
    except Exception:
        ft = fb = fw = ImageFont.load_default()

    # 大标题 左对齐，超宽自动换行
    max_w = W - LEFT * 2
    title_lines = wrap_text(draw, title, ft, max_w)
    end_y = draw_left_lines(draw, title_lines, ft, LEFT, 310, RED, line_spacing=12)

    # 书名+作者 左对齐，放在图片正中高度
    book_line = f"《{book_name}》 {author}"
    book_bbox = draw.textbbox((0, 0), book_line, font=fb)
    book_h = book_bbox[3] - book_bbox[1]
    center_y = (H - book_h) // 2
    draw.text((LEFT, center_y), book_line, fill=RED, font=fb)

    # 萤火金句 居中底部
    wm = "萤火金句"
    draw.text((center_x(draw, wm, fw), H - 80), wm, fill=RED, font=fw)

    img = add_light_effect(img)
    img.save(out_path, "PNG")
    print(out_path)


# ── 摘录卡：摘录正文(左对齐可换行) → 底部居右书名+作者 → 底部居中萤火金句 ──
def make_quote_card(out_path, title, book_name, author, quote_lines):
    img = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(img)
    try:
        fq = ImageFont.truetype(FONT_PATH, 40)
        fb = ImageFont.truetype(FONT_PATH, 26)
        fw = ImageFont.truetype(FONT_PATH, 22)
    except Exception:
        fq = fb = fw = ImageFont.load_default()

    # 摘录正文 左对齐，超宽自动换行
    max_w = W - LEFT * 2  # 左右边距
    y = 480
    for line in quote_lines:
        wrapped = wrap_text(draw, line, fq, max_w)
        y = draw_left_lines(draw, wrapped, fq, LEFT, y, RED, line_spacing=8)
        y += 20  # 段间距

    # 底部居右：书名+作者（往上移）
    book_line = f"《{book_name}》 {author}"
    bbox = draw.textbbox((0, 0), book_line, font=fb)
    bw = bbox[2] - bbox[0]
    draw.text((W - bw - 60, H - 130), book_line, fill=RED, font=fb)

    # 底部居中：萤火金句
    wm = "萤火金句"
    draw.text((center_x(draw, wm, fw), H - 70), wm, fill=RED, font=fw)

    img = add_light_effect(img)
    img.save(out_path, "PNG")
    print(out_path)


if __name__ == "__main__":
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    book = "百年孤独"
    author = "加西亚·马尔克斯"
    title = "这本书让我在凌晨三点泪流满面"

    make_main_card(f"{OUTPUT_DIR}/test_1.png", title, book, author)

    quotes = [
        ["过去都是假的，回忆是一条没有归途的路，春天总要过去，春天"],
        ["生命中曾经有过的所有灿烂", "原来终究都需要用寂寞来偿还"],
        ["无论走到哪里，都应该记住", "过去都是假的，回忆是一条没有归途的路"],
        ["我们趋行在人生这个亘古的旅途", "在坎坷中奔跑，在挫折里涅槃"],
    ]
    for i, q in enumerate(quotes):
        make_quote_card(f"{OUTPUT_DIR}/test_{i + 2}.png", title, book, author, q)

    print("Done")
