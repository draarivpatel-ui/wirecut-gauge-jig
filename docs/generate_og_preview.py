#!/usr/bin/env python3
"""Generate the WireCut Pro social preview card without a browser."""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT_PATH = ROOT / "docs" / "og-preview.png"
WIDTH = 1200
HEIGHT = 630
SCALE = 2

INK = "#17212b"
MUTED = "#526274"
PAPER = "#edf2f5"
GRID = "#dce5eb"
PANEL = "#ffffff"
LINE = "#c9d4dc"
BLUE = "#2166ac"
BLUE_DARK = "#174a7c"
BLUE_SOFT = "#b9d6ee"
GREEN = "#247a4d"
GREEN_SOFT = "#c7e5d3"
ORANGE = "#e57a24"
ORANGE_DARK = "#8a3e05"
COPPER = "#b65c32"
RED_WIRE = "#d94848"
CREAM = "#f4f0df"
CREAM_EDGE = "#8c846e"
RAIL = "#dfe8ef"
DOVETAIL = "#e6d7bd"
DOVETAIL_EDGE = "#9b6b2e"


def scaled(value):
    return int(round(value * SCALE))


def point(x, y):
    return (scaled(x), scaled(y))


def box(x0, y0, x1, y1):
    return (scaled(x0), scaled(y0), scaled(x1), scaled(y1))


def font_path(bold):
    if bold:
        candidates = [
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
        ]
    else:
        candidates = [
            "/System/Library/Fonts/Supplemental/Arial.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/dejavu/DejaVuSans.ttf",
        ]
    for candidate in candidates:
        if Path(candidate).is_file():
            return candidate
    return None


def load_font(size, bold=True):
    path = font_path(bold)
    if path:
        return ImageFont.truetype(path, scaled(size))
    try:
        return ImageFont.load_default(size=scaled(size))
    except TypeError:
        return ImageFont.load_default()


def add_round_shadow(card, xy, radius, offset_y=10, blur=12, alpha=30):
    x0, y0, x1, y1 = xy
    layer = Image.new("RGBA", card.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    draw.rounded_rectangle(
        box(x0, y0 + offset_y, x1, y1 + offset_y),
        radius=scaled(radius),
        fill=(23, 33, 43, alpha),
    )
    layer = layer.filter(ImageFilter.GaussianBlur(scaled(blur)))
    card.alpha_composite(layer)


def quadratic_points(p0, p1, p2, steps=72):
    points = []
    for index in range(steps + 1):
        t = index / steps
        u = 1.0 - t
        x = u * u * p0[0] + 2.0 * u * t * p1[0] + t * t * p2[0]
        y = u * u * p0[1] + 2.0 * u * t * p1[1] + t * t * p2[1]
        points.append((x, y))
    return points


def draw_polyline(draw, points, fill, width):
    draw.line(
        [point(x, y) for x, y in points],
        fill=fill,
        width=scaled(width),
        joint="curve",
    )
    for x, y in (points[0], points[-1]):
        radius = width / 2.0
        draw.ellipse(
            box(x - radius, y - radius, x + radius, y + radius),
            fill=fill,
        )


def draw_breadboard(card, draw):
    add_round_shadow(card, (790, 70, 1134, 206), 16, offset_y=8, blur=10, alpha=24)
    draw.rounded_rectangle(
        box(790, 70, 1134, 206),
        radius=scaled(16),
        fill=CREAM,
        outline=CREAM_EDGE,
        width=scaled(2),
    )
    draw.line(point(806, 124) + point(1118, 124), fill="#ddd6bd", width=scaled(2))
    draw.line(point(806, 156) + point(1118, 156), fill="#ddd6bd", width=scaled(2))

    holes = []
    for row_y in (102, 138, 174):
        for column in range(12):
            x = 824 + column * 24
            holes.append((x, row_y))
            draw.ellipse(box(x - 4.5, row_y - 4.5, x + 4.5, row_y + 4.5), fill="#2e3842")

    start = (848, 138)
    control = (956, 30)
    end = (1064, 138)
    wire = quadratic_points(start, control, end)
    draw_polyline(draw, wire, RED_WIRE, 12)
    draw_polyline(draw, wire[:10], COPPER, 12)
    draw_polyline(draw, wire[-10:], COPPER, 12)


def x_for_mm(mm):
    return 110.0 + (mm / 100.0) * 980.0


def draw_channel(draw, y0, y1, fill, edge, wire_fill=None):
    draw.rounded_rectangle(
        box(110, y0, 1090, y1),
        radius=scaled(8),
        fill=fill,
        outline=edge,
        width=scaled(2),
    )
    inset = 14
    draw.line(
        point(110 + inset, (y0 + y1) / 2.0) + point(1090 - inset, (y0 + y1) / 2.0),
        fill=edge,
        width=scaled(1),
    )
    if wire_fill:
        y = (y0 + y1) / 2.0
        x0 = 142
        x1 = 478
        draw.line(point(x0, y) + point(x1, y), fill=wire_fill, width=scaled(8))
        radius = 4
        draw.ellipse(box(x0 - radius, y - radius, x0 + radius, y + radius), fill=wire_fill)
        draw.ellipse(box(x1 - radius, y - radius, x1 + radius, y + radius), fill=wire_fill)


def draw_rail(card, draw):
    add_round_shadow(card, (64, 296, 1136, 540), 18, offset_y=12, blur=14, alpha=34)
    draw.rounded_rectangle(
        box(64, 296, 1136, 540),
        radius=scaled(18),
        fill=RAIL,
        outline=MUTED,
        width=scaled(3),
    )
    draw.rounded_rectangle(
        box(88, 308, 1112, 342),
        radius=scaled(8),
        fill="#edf3f7",
        outline=LINE,
        width=scaled(1),
    )

    tick_font = load_font(13, bold=False)
    labeled = {10, 20, 40, 60, 100}
    stops = [10, 15, 20, 25, 30, 40, 50, 60, 75, 100]
    for stop in stops:
        x = x_for_mm(stop)
        major = stop in labeled
        y1 = 338 if major else 334
        draw.line(
            point(x, 322) + point(x, y1),
            fill=MUTED,
            width=scaled(2 if major else 1),
        )
        if major:
            draw.text(
                point(x, 307),
                str(stop),
                font=tick_font,
                fill=MUTED,
                anchor="ma",
            )

    draw_channel(draw, 360, 405, BLUE_SOFT, BLUE, RED_WIRE)

    draw.rounded_rectangle(
        box(110, 418, 1090, 445),
        radius=scaled(6),
        fill=DOVETAIL,
        outline=DOVETAIL_EDGE,
        width=scaled(2),
    )
    for x in range(150, 1060, 60):
        draw.line(point(x, 420) + point(x + 24, 443), fill="#d2bd94", width=scaled(1))

    draw_channel(draw, 458, 503, GREEN_SOFT, GREEN, "#7fc89b")

    stop_x = x_for_mm(40)
    draw.rounded_rectangle(
        box(stop_x - 27, 286, stop_x + 27, 550),
        radius=scaled(12),
        fill=ORANGE,
        outline=ORANGE_DARK,
        width=scaled(3),
    )
    draw.rounded_rectangle(
        box(stop_x - 14, 318, stop_x + 14, 514),
        radius=scaled(7),
        fill="#f09a4e",
        outline="#c86112",
        width=scaled(1),
    )
    draw.polygon(
        [point(stop_x, 348), point(stop_x - 9, 364), point(stop_x + 9, 364)],
        fill=PANEL,
        outline=ORANGE_DARK,
    )
    for y in (390, 410, 430, 450, 470):
        draw.line(
            point(stop_x - 8, y) + point(stop_x + 8, y),
            fill="#c86112",
            width=scaled(2),
        )


def build_card():
    card = Image.new("RGBA", (scaled(WIDTH), scaled(HEIGHT)), PAPER)
    draw = ImageDraw.Draw(card)

    for x in range(0, WIDTH + 1, 40):
        draw.line(point(x, 0) + point(x, HEIGHT), fill=GRID, width=scaled(1))
    for y in range(0, HEIGHT + 1, 40):
        draw.line(point(0, y) + point(WIDTH, y), fill=GRID, width=scaled(1))

    title_font = load_font(86, bold=True)
    draw.text(point(64, 58), "WireCut Pro", font=title_font, fill=INK)

    draw_breadboard(card, draw)
    draw_rail(card, draw)

    try:
        resample = Image.Resampling.LANCZOS
    except AttributeError:
        resample = Image.LANCZOS
    card = card.resize((WIDTH, HEIGHT), resample).convert("RGB")
    card.save(OUT_PATH, format="PNG", optimize=True)


def main():
    build_card()
    print("wrote " + str(OUT_PATH))


if __name__ == "__main__":
    main()
