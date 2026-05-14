from PIL import Image, ImageDraw, ImageFont
import os


def generate_single_book_card():
    W, H = 800, 1066
    bg = (246, 230, 191)
    img = Image.new("RGB", (W, H), bg)
    draw = ImageDraw.Draw(img)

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

    title = "书单精选：关于房思琪的夜晚"
    red = (120, 0, 0)
    w, h = title_font.getsize(title)
    draw.text(((W - w) // 2, 110), title, fill=red, font=title_font)

    book_line = "《房思琪的初恋乐园》 林奕含"
    w, h = sub_font.getsize(book_line)
    draw.text(((W - w) // 2, 170), book_line, fill=(0, 0, 0), font=sub_font)

    lines = [
        "夜色里，每一本书都是回声",
        "字里行间藏着我想要的答案",
        "读完后你会记得一个温柔的勇气",
        "文字的力量，照亮迷途",
    ]
    y = 210
    for line in lines:
        wline, _ = body_font.getsize(line)
        draw.text(((W - wline) // 2, y), line, fill=red, font=body_font)
        y += 34

    draw.text((W - 120, H - 32), "萤火金句", fill=(245, 140, 18), font=watermark_font)

    out = "/tmp/xhs_publish/card_book_single2.png"
    img.save(out, format="PNG")
    print(out)


if __name__ == "__main__":
    generate_single_book_card()
