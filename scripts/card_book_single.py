from PIL import Image, ImageDraw, ImageFont
import os


def generate_single_book_card():
    W, H = 800, 1066
    bg = (246, 230, 191)
    img = Image.new("RGB", (W, H), bg)
    draw = ImageDraw.Draw(img)

    # Try to load Songti fonts, fallback to default
    try:
        title_font = ImageFont.truetype("/System/Library/Fonts/Songti.ttc", 56)
        sub_font = ImageFont.truetype("/System/Library/Fonts/Songti.ttc", 20)
        body_font = ImageFont.truetype("/System/Library/Fonts/Songti.ttc", 22)
        watermark_font = ImageFont.truetype("/System/Library/Fonts/Songti.ttc", 18)
    except Exception:
        title_font = ImageFont.load_default()
        sub_font = ImageFont.load_default()
        body_font = ImageFont.load_default()
        watermark_font = ImageFont.load_default()

    # Title
    title = "书单精选：被文字击中的夜晚"
    red = (120, 0, 0)
    w, h = draw.textsize(title, font=title_font)
    draw.text(((W - w) // 2, 110), title, fill=red, font=title_font)

    # Books line (single book)
    book_line = "《活着》 余华"
    w, h = draw.textsize(book_line, font=sub_font)
    draw.text(((W - w) // 2, 170), book_line, fill=(0, 0, 0), font=sub_font)

    # Body lines
    lines = [
        "夜色里，每一本书都是回声",
        "字里行间藏着我想要的答案",
        "读完后你会记得一个温柔的勇气",
        "文字的力量，照亮迷途",
    ]
    y = 210
    for line in lines:
        wline, _ = draw.textsize(line, font=body_font)
        draw.text(((W - wline) // 2, y), line, fill=red, font=body_font)
        y += 34

    # Watermark
    draw.text((W - 120, H - 32), "萤火金句", fill=(245, 140, 18), font=watermark_font)

    out = "/tmp/xhs_publish/card_book_single.png"
    img.save(out, format="PNG")
    print(out)


if __name__ == "__main__":
    generate_single_book_card()
