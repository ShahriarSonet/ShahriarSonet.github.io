"""Draw Exhale's app icon (exhale.ico): a dot-matrix "E" with a red dot on black.
Needs Pillow:  py -m pip install pillow"""

import os
import sys

from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dotmatrix import _GLYPHS  # noqa: E402


def draw(size=256):
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, size - 1, size - 1), radius=int(size * 0.22), fill=(0, 0, 0, 255))
    glyph = _GLYPHS["E"]
    pitch = size * 0.105
    dot = pitch * 0.78
    w, h = 5 * pitch - (pitch - dot), 7 * pitch - (pitch - dot)
    x0, y0 = (size - w) / 2 - size * 0.04, (size - h) / 2
    for r, row in enumerate(glyph):
        for c, cell in enumerate(row):
            x, y = x0 + c * pitch, y0 + r * pitch
            color = (255, 255, 255, 255) if cell == "#" else (38, 38, 38, 255)
            d.ellipse((x, y, x + dot, y + dot), fill=color)
    rx, ry = x0 + 5 * pitch + size * 0.02, y0 + 6 * pitch  # red "full stop" dot
    d.ellipse((rx, ry, rx + dot * 1.1, ry + dot * 1.1), fill=(232, 34, 43, 255))
    return img


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "exhale.ico")
    draw(256).save(out, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    draw(256).save(os.path.splitext(out)[0] + ".png")
    print("wrote", out)
