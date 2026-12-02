"""Иконка программы (packaging/icon.ico): зелёная плитка с белой открытой книгой,
как логотип в меню. Нужен Pillow: pip install pillow (только для сборки)."""
from pathlib import Path

from PIL import Image, ImageDraw

ACCENT = (46, 106, 79, 255)     # --accent из style.css
WHITE = (255, 255, 255, 255)
OUT = Path(__file__).with_name("icon.ico")


def draw(size: int) -> Image.Image:
    s = 4 * size                                 # рисуем крупно и уменьшаем — сглаживание
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, s - 1, s - 1], radius=int(s * 0.22), fill=ACCENT)
    w = max(2, int(s * 0.065))
    cx, top, bottom = s / 2, s * 0.27, s * 0.74
    left, right = s * 0.2, s * 0.8
    # две страницы открытой книги
    d.line([(cx, top + s * 0.05), (cx, bottom)], fill=WHITE, width=w)
    d.line([(left, top), (cx - s * 0.04, top + s * 0.05), (cx, top + s * 0.09)], fill=WHITE, width=w, joint="curve")
    d.line([(right, top), (cx + s * 0.04, top + s * 0.05), (cx, top + s * 0.09)], fill=WHITE, width=w, joint="curve")
    d.line([(left, top), (left, bottom - s * 0.05)], fill=WHITE, width=w)
    d.line([(right, top), (right, bottom - s * 0.05)], fill=WHITE, width=w)
    d.line([(left, bottom - s * 0.05), (cx, bottom)], fill=WHITE, width=w)
    d.line([(right, bottom - s * 0.05), (cx, bottom)], fill=WHITE, width=w)
    return img.resize((size, size), Image.LANCZOS)


if __name__ == "__main__":
    sizes = [16, 24, 32, 48, 64, 128, 256]
    big = draw(256)
    big.save(OUT, sizes=[(n, n) for n in sizes])
    big.save(OUT.with_suffix(".png"))
    print(OUT)
