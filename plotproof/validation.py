"""Semantic and final-raster audits for PlotProof's controlled task factory.

Geometry is reconstructed from chart data, not accepted on a renderer's word.
Pixels and glyphs are inspected in the saved PNG. These audits are stronger than
metadata-only consistency, but are explicitly not general-purpose OCR.
"""
from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
import hashlib
import math
from pathlib import Path
import threading

import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageFont

from .core import FAMILIES, OPERATIONS, DIFFICULTIES, independent_solve, solve, task_fingerprint

LIMITATIONS = [
    "Ground truth is synthetic and verified by two separate interpreters; neither interprets arbitrary natural images.",
    "Raster audits verify controlled chart geometry, legend colors, and embedded-font glyphs; they are not general OCR or a human perceptual study.",
    "All exact values are printed. Results measure chart reasoning, label binding, and controlled presentation robustness rather than unlabelled numerical estimation.",
    "Difficulty denotes chart density and series count; it is not an empirically calibrated ability scale.",
]
_font_state = threading.local()


def _font(size: int):
    # Keep this cache independent of the renderer and never share mutable font
    # objects between concurrent validation threads.
    loader = getattr(_font_state, "load", None)
    if loader is None:
        loader = lru_cache(maxsize=32)(ImageFont.load_default)
        _font_state.load = loader
    return loader(size=size)


def _rgb(color):
    return np.asarray(ImageColor.getrgb(color), dtype=np.int16)


def _match(pixels, color, tolerance=3):
    return np.all(np.abs(pixels.astype(np.int16) - _rgb(color)) <= tolerance, axis=-1)


def _intersection(a, b):
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))


def _contrast(a, b):
    def lum(color):
        components = _rgb(color) / 255.0
        linear = np.where(components <= 0.04045, components / 12.92, ((components + 0.055) / 1.055) ** 2.4)
        return float(linear @ np.array([0.2126, 0.7152, 0.0722]))
    high, low = sorted((lum(a), lum(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def _expected_question(chart, p):
    # Explicit textual contract verification, separate from the generator's
    # helper, prevents a spec's question changing without its program changing.
    s, c, op = chart["series"][p["series"]], chart["categories"], p["op"]
    questions = {
        "lookup": lambda: f"How many items did {s} process in {c[p['category']]}? Answer with one integer.",
        "ranking": lambda: f"In which month did {s} process the most items? Answer with the month label only.",
        "aggregation": lambda: f"What is the total number of items processed by {s} across all months shown? Answer with one integer.",
        "difference": lambda: f"What is the absolute difference in items processed by {s} between {c[p['left']]} and {c[p['right']]}? Answer with one integer.",
        "conditional": lambda: f"Among months when {chart['series'][p['filter_series']]} processed at least {p['threshold']} items, which month has the most items processed by {s}? Answer with the month label only.",
        "trend": lambda: f"Between which consecutive months did {s} have its largest increase in items processed? Answer in the form 'Jan to Feb', using the actual month labels.",
    }
    return questions[op]()


def validate_task(task: dict, image_path: Path, render_manifest: dict) -> dict:
    checks = []

    def check(name, passed, detail):
        checks.append({"name": name, "passed": bool(passed), "detail": detail})

    try:
        chart, program, family, style = task["chart"], task["program"], task["family"], task["style"]
        categories, names, values = chart["categories"], chart["series"], chart["values"]
        n, m = len(categories), len(names)
        palette_rgb = [ImageColor.getrgb(color) for color in style["palette"]]
        schema_ok = (family in FAMILIES and task["operation"] in OPERATIONS and task["difficulty"] in DIFFICULTIES
                     and program["op"] == task["operation"] and task["variant"] in ("base", "evidence", "style")
                     and task["split"] in ("development", "test") and chart["unit"] == "items"
                     and len(palette_rgb) == m and all(len(color) == 3 for color in palette_rgb) and len(set(palette_rgb)) == m
                     and set(style) <= {"palette", "legend_layout", "background"}
                     and style["legend_layout"] in ("top", "right"))
        check("schema", schema_ok, "Controlled family, operation, variant, matrix, unit, palette, and split contract.")
        primary, verified = solve(chart, program), independent_solve(chart, program)
        check("independent_answer", primary == verified == task["answer"] and type(primary) is type(task["answer"]),
              {"primary": primary, "independent": verified, "recorded": task["answer"]})
        check("question_program", task["question"] == _expected_question(chart, program), "Question precisely expresses the interpreter program.")
        check("answer_type", (task["answer_type"] == "number" if type(primary) is int else task["answer_type"] == "label"), "Declared answer type agrees with the oracle.")
        check("task_spec_hash", task.get("task_sha256") == task_fingerprint(task), "Immutable task specification SHA-256.")
    except Exception as exc:
        check("semantic_validation", False, f"{type(exc).__name__}: {exc}")
        return {"accepted": False, "checks": checks, "limitations": list(LIMITATIONS)}

    image_path = Path(image_path)
    try:
        with Image.open(image_path, formats=["PNG"]) as opened:
            fmt, mode, size = opened.format, opened.mode, opened.size
            image_ok = fmt == "PNG" and mode == "RGB" and size == (1280, 800)
            check("image_format", image_ok, {"format": fmt, "mode": mode, "size": list(size)})
            if not image_ok:
                raise ValueError("Expected a 1280x800 RGB PNG image.")
            pixels = np.array(opened.convert("RGB"))
        digest = hashlib.sha256(image_path.read_bytes()).hexdigest()
        check("image_hash", digest == render_manifest.get("image_sha256") and (not task.get("image_sha256") or digest == task["image_sha256"]), "Saved PNG matches recorded image hashes.")
    except Exception as exc:
        check("image_read", False, f"{type(exc).__name__}: {exc}")
        return {"accepted": False, "checks": checks, "limitations": list(LIMITATIONS)}

    try:
        # Recompute the full transform using only the task's semantic data and
        # documented renderer layout. Manifest geometry does not set the oracle.
        plot = [110, 180, 1170, 650] if style["legend_layout"] == "top" else [110, 170, 1010, 650]
        x0, y0, x1, y1 = plot
        peak = max(sum(values[j][i] for j in range(m)) for i in range(n)) if family == "stacked_bar" else max(v for row in values for v in row)
        ymax = int(math.ceil(peak * 1.18 / 20) * 20)
        slot = (x1 - x0) / n
        centers = [x0 + (i + 0.5) * slot for i in range(n)]
        groupwidth = slot * 0.70
        barwidth = slot * (0.70 / m if family == "grouped_bar" else 0.49)
        ypixel = lambda value: int(round(y1 - value * (y1 - y0) / ymax))
        ticks = [int(ymax * i / 5) for i in range(6)]
        expected_axis = {"y_max": ymax, "y_zero": y1, "y_top": y0, "tick_values": ticks,
                         "tick_pixels": [ypixel(v) for v in ticks], "category_centers": centers}
        check("axis_metadata", render_manifest.get("plot_bbox") == plot and render_manifest.get("axis") == expected_axis
              and render_manifest.get("family") == family and render_manifest.get("background") == style.get("background", "#FFFEFB"),
              {"expected_plot": plot, "expected_y_max": ymax})
        shapes = render_manifest["shapes"]
        regions = render_manifest["text_regions"]
        check("clipping", all(0 <= b[0] < b[2] <= 1280 and 0 <= b[1] < b[3] <= 800 for b in [r["bbox"] for r in regions])
              and all(x0 <= s["bbox"][0] < s["bbox"][2] <= x1 + 1 and y0 <= s["bbox"][1] < s["bbox"][3] <= y1 + 1 for s in shapes), "All text and plot marks remain inside their canvas/plot bounds.")
        collisions = [{"a": a["text"], "b": b["text"], "overlap_pixels": _intersection(a["bbox"], b["bbox"])}
                      for i, a in enumerate(regions) for b in regions[i + 1:] if _intersection(a["bbox"], b["bbox"]) > 0]
        check("text_collisions", not collisions, {"collision_count": len(collisions), "examples": collisions[:5]})
        contrasts = []
        for r in regions:
            surface = style["palette"][r["series_index"]] if family == "stacked_bar" and r["role"] == "value" else style.get("background", "#FFFEFB")
            contrasts.append(_contrast(r["color"], surface))
        check("text_readability", all(r["font_size"] >= 14 for r in regions) and min(contrasts) >= 4.5,
              {"minimum_font_pixels": min(r["font_size"] for r in regions), "minimum_contrast_ratio": round(min(contrasts), 2),
               "method": "Embedded font size, >=4.5:1 contrast, plus glyph/collision audits; no human readability claim."})
        labels = {(r.get("series_index"), r.get("category_index")): r["text"] for r in regions if r["role"] == "value"}
        legend_names = {r["series_index"]: r["text"] for r in regions if r["role"] == "legend"}
        category_names = {r["category_index"]: r["text"] for r in regions if r["role"] == "category"}
        role_counts = {role: sum(r["role"] == role for r in regions) for role in {r["role"] for r in regions}}
        expected_counts = {"title": 1, "subtitle": 1, "legend": m, "tick": 6, "unit": 1,
                           "category": n, "value": n * m, "x_axis": 1, "footer": 1}
        check("label_completeness", labels == {(j, i): str(values[j][i]) for j in range(m) for i in range(n)}
              and legend_names == dict(enumerate(names)) and category_names == dict(enumerate(categories))
              and role_counts == expected_counts, "Every datum, series, reporting period, and scale label appears exactly once.")

        binding_ok = True
        scale_binding_ok = True
        glyph_boxes_ok = True
        measure = ImageDraw.Draw(Image.new("L", (1280, 800)))
        fixed_text = {
            "title": (chart["title"], [64, 36], 28),
            "subtitle": ("Reporting periods shown in chronological order | Exact values labelled", [64, 81], 17),
            "unit": (chart["unit"].capitalize(), [x0, y0 - 31], 17),
            "footer": ("Synthetic warehouse data | Items processed per month | Values are counts", [64, 764], 14),
        }
        observed_ticks = []
        for r in regions:
            predicted_box = list(measure.textbbox(tuple(r["origin"]), r["text"], font=_font(r["font_size"]), anchor="lt"))
            glyph_boxes_ok = glyph_boxes_ok and predicted_box == r["bbox"]
            if r["role"] == "value":
                si, ci = r["series_index"], r["category_index"]
                width = measure.textbbox((0, 0), r["text"], font=_font(17), anchor="lt")[2]
                if family == "grouped_bar":
                    left = centers[ci] - groupwidth / 2 + si * barwidth
                    center = (round(left) + round(left + barwidth * 0.84)) / 2
                    expected_origin = [int(round(center - width / 2)), ypixel(values[si][ci]) - 24]
                elif family == "stacked_bar":
                    bottom_value = sum(values[j][ci] for j in range(si))
                    top_value = bottom_value + values[si][ci]
                    height = measure.textbbox((0, 0), r["text"], font=_font(17), anchor="lt")[3]
                    center = (round(centers[ci] - barwidth / 2) + round(centers[ci] + barwidth / 2)) / 2
                    expected_origin = [int(round(center - width / 2)), int(round((ypixel(top_value) + ypixel(bottom_value) - height) / 2))]
                else:
                    expected_origin = [int(round(centers[ci] - width / 2)), ypixel(values[si][ci]) - 27]
                binding_ok = binding_ok and r["origin"] == expected_origin and r["font_size"] == 17
            elif r["role"] == "category":
                width = measure.textbbox((0, 0), r["text"], font=_font(18), anchor="lt")[2]
                binding_ok = binding_ok and r["origin"] == [int(round(centers[r["category_index"]] - width / 2)), 676]
            elif r["role"] == "legend":
                si = r["series_index"]
                expected_origin = [144 + si * 190, 120] if style["legend_layout"] == "top" else [1093, 210 + si * 57]
                binding_ok = binding_ok and r["origin"] == expected_origin
            elif r["role"] == "tick":
                value = r.get("axis_value")
                observed_ticks.append(value)
                tick_text = str(value)
                width = measure.textbbox((0, 0), tick_text, font=_font(16), anchor="lt")[2]
                scale_binding_ok = scale_binding_ok and value in ticks and r["text"] == tick_text \
                    and r["font_size"] == 16 and r["origin"] == [int(round(x0 - 17 - width)), ypixel(value) - 8]
            elif r["role"] in fixed_text:
                expected_text, expected_origin, expected_size = fixed_text[r["role"]]
                scale_binding_ok = scale_binding_ok and (r["text"], r["origin"], r["font_size"]) == (expected_text, expected_origin, expected_size)
            elif r["role"] == "x_axis":
                width = measure.textbbox((0, 0), "Month", font=_font(18), anchor="lt")[2]
                scale_binding_ok = scale_binding_ok and r["text"] == "Month" and r["font_size"] == 18 \
                    and r["origin"] == [int(round((x0 + x1 - width) / 2)), 718]
            expected_color = "#FFFFFF" if family == "stacked_bar" and r["role"] == "value" else "#20304A"
            scale_binding_ok = scale_binding_ok and r["color"] == expected_color
        check("text_manifest_integrity", glyph_boxes_ok, "Declared boxes equal independently measured embedded-font glyph bounds.")
        check("label_binding", binding_ok, "Numerical labels, month labels, and legend names sit at their independently reconstructed marks/slots.")
        check("scale_label_binding", scale_binding_ok and sorted(observed_ticks) == ticks,
              "Visible ticks, units, axis/title text, and foreground colors agree with the independent scale/layout contract.")

        glyph_results = []
        for r in regions:
            bx0, by0, bx1, by1 = r["bbox"]
            mask = Image.new("L", (bx1 - bx0, by1 - by0), 0)
            ImageDraw.Draw(mask).text((r["origin"][0] - bx0, r["origin"][1] - by0), r["text"],
                                     font=_font(r["font_size"]), fill=255, anchor="lt")
            core = np.array(mask) >= 250
            observed = pixels[by0:by1, bx0:bx1]
            ratio = float(_match(observed, r["color"], tolerance=10)[core].mean()) if core.any() else 0.0
            glyph_results.append({"role": r["role"], "text": r["text"], "core_match": round(ratio, 4)})
        check("raster_labels", all(r["core_match"] >= 0.98 for r in glyph_results),
              {"label_count": len(glyph_results), "minimum_core_match": min(r["core_match"] for r in glyph_results),
               "failed": [r for r in glyph_results if r["core_match"] < 0.98][:5], "method": "Actual saved PNG glyph-core pixel comparison."})

        geometry_results = []
        if family in ("grouped_bar", "stacked_bar"):
            if len(shapes) != n * m:
                raise ValueError("Missing or extra bar marks.")
            lookup = {(s["series_index"], s["category_index"]): s for s in shapes}
            for ci in range(n):
                cumulative = 0
                for si in range(m):
                    value = values[si][ci]
                    if family == "grouped_bar":
                        left = centers[ci] - groupwidth / 2 + si * barwidth
                        right = left + barwidth * 0.84
                        top, bottom = ypixel(value), y1
                    else:
                        left, right = centers[ci] - barwidth / 2, centers[ci] + barwidth / 2
                        top, bottom = ypixel(cumulative + value), ypixel(cumulative)
                        cumulative += value
                    box = [int(round(left)), top, int(round(right)), bottom]
                    recorded = lookup[(si, ci)]
                    color = style["palette"][si]
                    crop = pixels[top:bottom, box[0]:box[2]]
                    fill_ratio = float(_match(crop, color).mean())
                    cx = int(round((box[0] + box[2] - 1) / 2))
                    # Observe full vertical extents rather than merely sampling
                    # expected interiors: expanded and shortened bars both fail.
                    vertical = _match(pixels[y0:y1, max(box[0] + 1, cx - 2):min(box[2] - 1, cx + 3)], color).any(axis=1)
                    found = np.flatnonzero(vertical)
                    extent = [int(found.min() + y0), int(found.max() + y0 + 1)] if found.size else []
                    sample_y = min(bottom - 2, top + 2)
                    cat_left, cat_right = int(x0 + ci * slot), int(x0 + (ci + 1) * slot)
                    horizontal = _match(pixels[sample_y, cat_left:cat_right], color)
                    found_x = np.flatnonzero(horizontal)
                    xextent = [int(found_x.min() + cat_left), int(found_x.max() + cat_left + 1)] if found_x.size else []
                    ok = (recorded["bbox"] == box and recorded["value"] == value and recorded["color"] == color
                          and fill_ratio >= 0.91 and extent == [top, bottom] and xextent == [box[0], box[2]])
                    geometry_results.append({"series": si, "category": ci, "passed": ok, "expected_bbox": box,
                                             "observed_y_extent": extent, "observed_x_extent": xextent,
                                             "fill_ratio": round(fill_ratio, 4)})
        else:
            if len(shapes) != m:
                raise ValueError("Missing or extra line marks.")
            for si in range(m):
                expected = [[int(round(centers[i])), ypixel(values[si][i])] for i in range(n)]
                shape = next(s for s in shapes if s["series_index"] == si)
                color = style["palette"][si]
                points_ok = all(_match(pixels[y - 2:y + 3, x - 2:x + 3], color).mean() >= 0.95 for x, y in expected)
                samples = []
                for start, end in zip(expected, expected[1:]):
                    for fraction in np.linspace(0.08, 0.92, 25):
                        x = int(round(start[0] + fraction * (end[0] - start[0])))
                        y = int(round(start[1] + fraction * (end[1] - start[1])))
                        if any(b[0] - 4 <= x <= b[2] + 4 and b[1] - 4 <= y <= b[3] + 4 for b in (r["bbox"] for r in regions)):
                            continue
                        samples.append(bool(_match(pixels[y - 2:y + 3, x - 2:x + 3], color).any()))
                coverage = sum(samples) / len(samples) if samples else 0.0
                geometry_results.append({"series": si, "passed": shape["points"] == expected and shape["color"] == color and points_ok and coverage >= 0.85,
                                         "point_centers_present": bool(points_ok), "sample_count": len(samples), "line_coverage": round(coverage, 4)})
        check("raster_geometry", all(r["passed"] for r in geometry_results),
              {"mark_count": len(geometry_results), "method": "Expected coordinates reconstructed from values; saved PNG color extents/line samples.",
               "failed": [r for r in geometry_results if not r["passed"]][:5]})
        legends = render_manifest["legend_boxes"]
        legend_ok = len(legends) == m
        for si in range(m):
            record = next(b for b in legends if b["series_index"] == si)
            box = record["bbox"]
            expected_box = [110 + si * 190, 121, 133 + si * 190, 137] if style["legend_layout"] == "top" else [1060, 211 + si * 57, 1083, 227 + si * 57]
            legend_ok = legend_ok and box == expected_box and _match(pixels[box[1]:box[3], box[0]:box[2]], style["palette"][si]).mean() >= 0.99
        check("raster_legend", legend_ok, "Actual series swatch pixels and separately verified legend labels.")
        axes_ok = _match(pixels[y0:y1 + 1, x0:x0 + 2], "#20304A").mean() >= 0.99 and _match(pixels[y1:y1 + 2, x0:x1 + 1], "#20304A").mean() >= 0.99
        check("raster_axes", axes_ok, "Actual zero baseline and vertical scale axis pixels.")
    except Exception as exc:
        check("raster_audit", False, f"{type(exc).__name__}: {exc}")
    return {"accepted": bool(checks) and all(c["passed"] for c in checks), "checks": checks, "limitations": list(LIMITATIONS),
            "audit_version": "semantic-and-pixel-1.2.0"}


def validate_group(tasks: list[dict]) -> dict:
    checks = []

    def check(name, passed, detail):
        checks.append({"name": name, "passed": bool(passed), "detail": detail})

    try:
        check("triplet_structure", len(tasks) == 3 and sorted(t["variant"] for t in tasks) == ["base", "evidence", "style"], "Exactly one base, one evidence intervention, one style intervention.")
        if not checks[-1]["passed"]:
            return {"accepted": False, "checks": checks}
        variants = {t["variant"]: t for t in tasks}
        base, evidence, style = variants["base"], variants["evidence"], variants["style"]
        fields = ("group_id", "seed", "split", "family", "operation", "difficulty", "question", "program", "answer_type")
        check("shared_experiment", all(t[field] == base[field] for t in tasks for field in fields), "Identity, split, question and reasoning program are held constant within a triplet.")
        check("individual_acceptance", all(t.get("validation", {}).get("accepted") is True for t in tasks), "Every member passed semantic and final-image audits.")
        check("group_answers", all(solve(t["chart"], t["program"]) == independent_solve(t["chart"], t["program"]) == t["answer"]
              and type(solve(t["chart"], t["program"])) is type(t["answer"]) for t in tasks),
              "Both interpreters recheck every member's answer; a stored acceptance flag alone is insufficient.")
        changes = []
        for si, row in enumerate(base["chart"]["values"]):
            for ci, before in enumerate(row):
                after = evidence["chart"]["values"][si][ci]
                if before != after:
                    changes.append({"series": si, "category": ci, "before": before, "after": after})
        bchart, echart = deepcopy(base["chart"]), deepcopy(evidence["chart"])
        bchart.pop("values")
        echart.pop("values")
        check("evidence_single_cell", len(changes) == 1 and bchart == echart and changes == evidence["intervention"]["changed_cells"]
              and base["style"] == evidence["style"], {"actual_changed_cells": changes})
        check("evidence_answer_flip", base["answer"] != evidence["answer"] and solve(evidence["chart"], evidence["program"]) == evidence["answer"]
              and independent_solve(evidence["chart"], evidence["program"]) == evidence["answer"], "One visible datum changes the correct answer.")
        presentation_changes = sorted(k for k in set(base["style"]) | set(style["style"]) if base["style"].get(k) != style["style"].get(k))
        def visible_style(t):
            return (tuple(ImageColor.getrgb(color) for color in t["style"]["palette"]),
                    t["style"]["legend_layout"], ImageColor.getrgb(t["style"].get("background", "#FFFEFB")))
        check("style_invariance", base["chart"] == style["chart"] and base["answer"] == style["answer"] and bool(presentation_changes)
              and set(presentation_changes) <= {"palette", "legend_layout", "background"} and visible_style(base) != visible_style(style)
              and presentation_changes == sorted(style["intervention"]["presentation"]) and not style["intervention"]["changed_cells"],
              {"presentation_changes": presentation_changes, "data_changed": base["chart"] != style["chart"]})
        check("base_reference", all(t["intervention"]["base_id"] == base["id"] for t in tasks)
              and not base["intervention"]["changed_cells"] and not base["intervention"]["presentation"], "All interventions name the same untouched base.")
    except Exception as exc:
        check("group_validation", False, f"{type(exc).__name__}: {exc}")
    return {"accepted": bool(checks) and all(c["passed"] for c in checks), "checks": checks}
