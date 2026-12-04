"""Controlled chart rasterizer with inspectable geometry and text manifests.

Pillow's embedded Aileron font makes generated PNGs portable without depending
on a workstation font installation. All exact numerical operands are printed.
"""
from __future__ import annotations

from functools import lru_cache
import hashlib
import math
from pathlib import Path
import threading

from PIL import Image, ImageColor, ImageDraw, ImageFont

WIDTH, HEIGHT = 1280, 800
RENDERER_VERSION = "pillow-controlled-1.0.0"
INK = "#20304A"
GRID = "#DEE5ED"
MIN_FONT_SIZE = 14
_font_state = threading.local()


def _font(size: int):
    # FreeType font objects stay within their owning thread. Bound the cache in
    # case a caller supplies font sizes outside the controlled renderer's set.
    loader = getattr(_font_state, "load", None)
    if loader is None:
        loader = lru_cache(maxsize=32)(ImageFont.load_default)
        _font_state.load = loader
    return loader(size=size)


def render_task(task: dict, output_path: Path) -> dict:
    """Write a PNG, return its manifest, and leave the task dictionary intact."""
    chart, family, style = task["chart"], task["family"], task["style"]
    categories, names, values = chart["categories"], chart["series"], chart["values"]
    n, m = len(categories), len(names)
    if family not in ("grouped_bar", "stacked_bar", "line"):
        raise ValueError("Unsupported chart family.")
    if len(values) != m or any(len(row) != n for row in values):
        raise ValueError("Invalid chart matrix.")
    palette_rgb = [ImageColor.getrgb(color) for color in style["palette"]]
    if len(palette_rgb) != m or any(len(color) != 3 for color in palette_rgb) or len(set(palette_rgb)) != m:
        raise ValueError("Each series requires a distinct color.")
    if style["legend_layout"] not in ("top", "right"):
        raise ValueError("Unsupported legend layout.")
    bg = style.get("background", "#FFFEFB")
    image = Image.new("RGB", (WIDTH, HEIGHT), bg)
    draw = ImageDraw.Draw(image)
    text_regions: list[dict] = []
    shapes: list[dict] = []
    legend_boxes = []

    def text(value, x, y, size=18, role="other", align="left", color=INK, clear=False, **metadata):
        value = str(value)
        font = _font(size)
        initial = draw.textbbox((0, 0), value, font=font, anchor="lt")
        width, height = initial[2] - initial[0], initial[3] - initial[1]
        if align == "center":
            x -= width / 2
        elif align == "right":
            x -= width
        x, y = int(round(x)), int(round(y))
        box = list(draw.textbbox((x, y), value, font=font, anchor="lt"))
        if clear:
            draw.rectangle((box[0] - 3, box[1] - 3, box[2] + 3, box[3] + 3), fill=bg)
        draw.text((x, y), value, font=font, fill=color, anchor="lt")
        text_regions.append({"text": value, "bbox": box, "origin": [x, y], "font_size": size,
                             "font": "Pillow embedded Aileron", "role": role, "color": color, **metadata})

    text(chart["title"], 64, 36, 28, "title")
    text("Reporting periods shown in chronological order | Exact values labelled", 64, 81, 17, "subtitle")
    if style["legend_layout"] == "top":
        plot = [110, 180, 1170, 650]
        for si, name in enumerate(names):
            x, y = 110 + si * 190, 121
            box = [x, y, x + 23, y + 16]
            draw.rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill=style["palette"][si])
            legend_boxes.append({"series_index": si, "bbox": box, "color": style["palette"][si]})
            text(name, x + 34, y - 1, 18, "legend", series_index=si)
    else:
        plot = [110, 170, 1010, 650]
        for si, name in enumerate(names):
            x, y = 1060, 211 + si * 57
            box = [x, y, x + 23, y + 16]
            draw.rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill=style["palette"][si])
            legend_boxes.append({"series_index": si, "bbox": box, "color": style["palette"][si]})
            text(name, x + 33, y - 1, 18, "legend", series_index=si)
    x0, y0, x1, y1 = plot
    peak = max(sum(values[si][ci] for si in range(m)) for ci in range(n)) if family == "stacked_bar" else max(v for row in values for v in row)
    y_max = int(math.ceil(peak * 1.18 / 20) * 20)
    spacing = (x1 - x0) / n
    centers = [x0 + (ci + 0.5) * spacing for ci in range(n)]
    bar_width = spacing * (0.70 / m if family == "grouped_bar" else 0.49)
    group_width = spacing * 0.70

    def py(value):
        return int(round(y1 - value * (y1 - y0) / y_max))

    ticks = [int(y_max * i / 5) for i in range(6)]
    for value in ticks:
        y = py(value)
        draw.line((x0, y, x1, y), fill=GRID, width=1)
        text(value, x0 - 17, y - 8, 16, "tick", align="right", axis_value=value)
    draw.line((x0, y0, x0, y1), fill=INK, width=2)
    draw.line((x0, y1, x1, y1), fill=INK, width=2)
    text(chart["unit"].capitalize(), x0, y0 - 31, 17, "unit")
    for ci, name in enumerate(categories):
        text(name, centers[ci], 676, 18, "category", align="center", category_index=ci)

    if family in ("grouped_bar", "stacked_bar"):
        for ci in range(n):
            cumulative = 0
            for si in range(m):
                value, color = values[si][ci], style["palette"][si]
                if family == "grouped_bar":
                    left = centers[ci] - group_width / 2 + si * bar_width
                    # Leave a clear gap between adjacent series.
                    right = left + bar_width * 0.84
                    top, bottom = py(value), y1
                else:
                    left, right = centers[ci] - bar_width / 2, centers[ci] + bar_width / 2
                    top, bottom = py(cumulative + value), py(cumulative)
                    cumulative += value
                box = [int(round(left)), top, int(round(right)), bottom]
                draw.rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill=color)
                shapes.append({"kind": "rectangle", "series_index": si, "category_index": ci,
                               "value": value, "color": color, "bbox": box})
                if family == "grouped_bar":
                    text(value, (box[0] + box[2]) / 2, top - 24, 17, "value", align="center",
                         series_index=si, category_index=ci)
                else:
                    font_height = draw.textbbox((0, 0), str(value), font=_font(17), anchor="lt")[3]
                    text(value, (box[0] + box[2]) / 2, (top + bottom - font_height) / 2, 17, "value", align="center", color="#FFFFFF",
                         series_index=si, category_index=ci)
    else:
        for si in range(m):
            points = [[int(round(centers[ci])), py(values[si][ci])] for ci in range(n)]
            color = style["palette"][si]
            draw.line([tuple(point) for point in points], fill=color, width=4)
            for x, y in points:
                draw.ellipse((x - 6, y - 6, x + 6, y + 6), fill=color, outline=bg, width=1)
            shapes.append({"kind": "polyline", "series_index": si, "points": points, "color": color, "width": 4,
                           "bbox": [min(p[0] for p in points) - 6, min(p[1] for p in points) - 6,
                                    max(p[0] for p in points) + 7, max(p[1] for p in points) + 7]})
        # All line marks are rendered before labels so labels remain clear.
        for si in range(m):
            for ci in range(n):
                text(values[si][ci], centers[ci], py(values[si][ci]) - 27, 17, "value", align="center", clear=True,
                     series_index=si, category_index=ci)

    text("Month", (x0 + x1) / 2, 718, 18, "x_axis", align="center")
    text("Synthetic warehouse data | Items processed per month | Values are counts", 64, 764, 14, "footer")
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    image.save(output_path, format="PNG", optimize=False)
    manifest = {"version": RENDERER_VERSION, "width": WIDTH, "height": HEIGHT, "family": family,
                "image_sha256": hashlib.sha256(output_path.read_bytes()).hexdigest(), "background": bg,
                "plot_bbox": plot, "axis": {"y_max": y_max, "y_zero": y1, "y_top": y0, "tick_values": ticks,
                                           "tick_pixels": [py(v) for v in ticks], "category_centers": centers},
                "layout": {"legend_layout": style["legend_layout"], "category_spacing": spacing, "group_width": group_width,
                           "bar_width": bar_width}, "shapes": shapes, "marks": shapes,
                "bars": [shape for shape in shapes if shape["kind"] == "rectangle"],
                "text_regions": text_regions, "legend_boxes": legend_boxes,
                "limitations": ["Controlled synthetic renderer; text auditing uses glyph templates, not general OCR.",
                                "All exact values are printed; this suite measures chart reasoning and binding, not pixel-only estimation."]}
    return manifest
