#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Draws assets/cover.png and raspberry/ui/mark.svg. Everything is made from circles and ellipses here;
the fonts are DejaVu Sans (free licence). Run: python3 tools/make_cover.py"""
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"

ROWS = [3, 4, 5, 4, 5, 4, 3, 2, 1]          # drupelets per row, top to bottom: a berry, wider in the middle


def berry_points(r: float, cx: float, cy: float):
    pts = []
    dy = r * 1.62
    top = cy - dy * (len(ROWS) - 1) / 2
    for i, n in enumerate(ROWS):
        y = top + i * dy
        for k in range(n):
            x = cx + (k - (n - 1) / 2) * r * 1.98
            pts.append((x, y, i, k, n))
    return pts


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def draw_berry(img: Image.Image, cx: float, cy: float, r: float):
    d = ImageDraw.Draw(img, "RGBA")
    light, dark = (255, 96, 140), (150, 14, 72)
    pts = berry_points(r, cx, cy)
    top = min(p[1] for p in pts)
    bot = max(p[1] for p in pts)
    for x, y, i, k, n in pts:
        t = ((y - top) / (bot - top)) * 0.65 + (x - (cx - 4 * r)) / (8 * r) * 0.35
        col = lerp(light, dark, max(0, min(1, t)))
        d.ellipse([x - r, y - r, x + r, y + r], fill=col + (255,), outline=(90, 6, 44, 255), width=max(1, int(r * 0.07)))
        d.ellipse([x - r * 0.55, y - r * 0.75, x + r * 0.05, y - r * 0.2], fill=(255, 235, 240, 150))
        d.ellipse([x - r * 0.12, y + r * 0.35, x + r * 0.45, y + r * 0.62], fill=(60, 0, 30, 70))
    # leaves and stem on top
    stem_x, stem_y = cx, top - r * 0.9
    leaf = (74, 190, 110, 255)
    leaf_dark = (40, 130, 70, 255)
    for ang, length in ((-62, 2.6), (-118, 2.6), (-90, 2.0), (-38, 2.0), (-142, 2.0)):
        a = math.radians(ang)
        ex, ey = stem_x + math.cos(a) * r * length, stem_y + math.sin(a) * r * length * 0.62
        mx, my = (stem_x + ex) / 2, (stem_y + ey) / 2
        pw = r * 0.55
        nx, ny = -math.sin(a), math.cos(a)
        poly = [(stem_x, stem_y), (mx + nx * pw, my + ny * pw * 0.6), (ex, ey), (mx - nx * pw, my - ny * pw * 0.6)]
        d.polygon(poly, fill=leaf, outline=leaf_dark)
    d.line([(stem_x, stem_y + r * 0.2), (stem_x + r * 0.2, stem_y - r * 1.5)], fill=(60, 150, 80, 255), width=max(2, int(r * 0.28)))


def make_cover(path: Path):
    W, H, S = 1600, 800, 2
    img = Image.new("RGB", (W * S, H * S))
    px = img.load()
    top, bot = (28, 16, 36), (12, 8, 18)
    d = ImageDraw.Draw(img)
    for y in range(H * S):
        d.line([(0, y), (W * S, y)], fill=lerp(top, bot, y / (H * S)))
    glow = Image.new("RGB", img.size, (0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse([40 * S, 60 * S, 760 * S, 780 * S], fill=(120, 20, 70))
    glow = glow.filter(ImageFilter.GaussianBlur(120 * S))
    img = Image.blend(img, Image.composite(glow, img, glow.convert("L")), 0.0)
    img = Image.eval(img, lambda v: v)  # keep as is
    base = img.convert("RGBA")
    glow_rgba = glow.convert("RGBA")
    base = Image.blend(base, glow_rgba, 0.55)
    img = base.convert("RGB")   # RGB image + RGBA draw mode: translucent fills blend instead of overwriting
    draw_berry(img, 420 * S, 440 * S, 44 * S)
    d = ImageDraw.Draw(img, "RGBA")

    def text(xy, s, size, fill, bold=True):
        f = ImageFont.truetype(FONT_BOLD if bold else FONT, size * S)
        d.text((xy[0] * S, xy[1] * S), s, font=f, fill=fill)

    text((800, 190), "raspberry", 132, (246, 238, 250, 255))
    text((800, 322), "native", 132, (255, 92, 142, 255))
    text((806, 496), "Recompile Switch games. Don't emulate them.", 29, (205, 190, 216, 255), bold=False)
    x = 806
    for label, fill in (("Switch 1", (90, 167, 255)), ("Switch 2 · experimental", (179, 136, 255)), ("PS4 package", (95, 191, 110))):
        f = ImageFont.truetype(FONT_BOLD, 24 * S)
        w = d.textlength(label, font=f) / S
        d.rounded_rectangle([x * S, 566 * S, (x + w + 36) * S, 614 * S], radius=24 * S, outline=fill + (255,), width=2 * S, fill=fill + (38,))
        d.text(((x + 18) * S, 573 * S), label, font=f, fill=fill + (255,))
        x += w + 36 + 16
    text((806, 700), "a recompiler · GPL-3.0", 22, (140, 124, 154, 255), bold=False)
    img = img.convert("RGB").resize((W, H), Image.LANCZOS)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, optimize=True)


def make_mark(path: Path):
    r, cx, cy = 10.0, 60.0, 78.0
    out = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 150">',
           '<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#ff608c"/><stop offset="1" stop-color="#960e48"/></linearGradient></defs>']
    for x, y, *_ in berry_points(r, cx, cy):
        out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" fill="url(#g)" stroke="#5a062c" stroke-width="0.7"/>')
        out.append(f'<circle cx="{x - r * 0.28:.1f}" cy="{y - r * 0.45:.1f}" r="{r * 0.28:.1f}" fill="#ffebf0" fill-opacity="0.55"/>')
    top = min(p[1] for p in berry_points(r, cx, cy)) - r * 0.9
    for ang, ln in ((-62, 2.6), (-118, 2.6), (-90, 2.0)):
        import math as m
        a = m.radians(ang)
        ex, ey = cx + m.cos(a) * r * ln, top + m.sin(a) * r * ln * 0.62
        out.append(f'<path d="M{cx:.1f} {top:.1f} Q{(cx + ex) / 2 - m.sin(a) * 6:.1f} {(top + ey) / 2 + m.cos(a) * 4:.1f} {ex:.1f} {ey:.1f} Q{(cx + ex) / 2 + m.sin(a) * 6:.1f} {(top + ey) / 2 - m.cos(a) * 4:.1f} {cx:.1f} {top:.1f}Z" fill="#4abe6e" stroke="#288246" stroke-width="0.7"/>')
    out.append("</svg>")
    path.write_text("\n".join(out), encoding="utf-8")


def make_icon(path: Path):
    """The package icon used when a game has none of its own: 512x512, the berry on the cover's dark background."""
    S = 512
    img = Image.new("RGB", (S, S), (22, 14, 30))
    d = ImageDraw.Draw(img)
    for i in range(S):                                   # a soft vertical gradient
        d.line([(0, i), (S, i)], fill=lerp((34, 20, 44), (14, 9, 20), i / S))
    draw_berry(img, S / 2, S * 0.56, 21.0)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, optimize=True)


if __name__ == "__main__":
    make_cover(ROOT / "assets" / "cover.png")
    make_mark(ROOT / "raspberry" / "ui" / "mark.svg")
    make_icon(ROOT / "ps4" / "icon0-default.png")
    print("wrote assets/cover.png, raspberry/ui/mark.svg and ps4/icon0-default.png")
