"""Properties and adversarial mutations for chart task validity.

These tests target semantic invariants and saved raster evidence, rather than
only reasserting implementation outputs or accepting renderer metadata.
"""
from copy import deepcopy
import hashlib

import pytest
from PIL import Image, ImageDraw, ImageFont

import plotproof.core as core
from plotproof.core import DIFFICULTIES, FAMILIES, OPERATIONS, generate_group, independent_solve, solve, task_fingerprint
from plotproof.render import render_task
from plotproof.validation import validate_group, validate_task


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("operation", OPERATIONS)
@pytest.mark.parametrize("difficulty", DIFFICULTIES)
def test_seeded_triplet_semantics(family, operation, difficulty):
    tasks = generate_group(7103, family, operation, difficulty)
    assert tasks == generate_group(7103, family, operation, difficulty)
    base, evidence, style = tasks
    assert len({t["id"] for t in tasks}) == 3
    assert base["question"] == evidence["question"] == style["question"]
    assert base["program"] == evidence["program"] == style["program"]
    assert base["chart"] == style["chart"]
    assert base["answer"] == style["answer"] != evidence["answer"]
    changes = [(j, i) for j, row in enumerate(base["chart"]["values"]) for i, v in enumerate(row) if evidence["chart"]["values"][j][i] != v]
    assert len(changes) == 1
    assert base["style"] == evidence["style"] != style["style"]
    for task in tasks:
        assert solve(task["chart"], task["program"]) == independent_solve(task["chart"], task["program"]) == task["answer"]
        assert task["task_sha256"] == task_fingerprint(task)
    different_split = generate_group(7103, family, operation, difficulty, "development")
    assert different_split[0]["group_id"] != base["group_id"]


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("operation", OPERATIONS)
def test_all_families_operations_render_audited_triplets(tmp_path, family, operation):
    tasks = generate_group(23, family, operation)
    for task in tasks:
        before = deepcopy(task)
        path = tmp_path / (task["id"] + ".png")
        manifest = render_task(task, path)
        assert before == task, "Rendering may not mutate a frozen task specification."
        task["validation"] = validate_task(task, path, manifest)
        assert task["validation"]["accepted"], [c for c in task["validation"]["checks"] if not c["passed"]]
    assert validate_group(tasks)["accepted"]


def test_known_contract_answers_and_oracle_independence(monkeypatch):
    chart = {"categories": ["Jan", "Feb", "Mar", "Apr"], "series": ["Atlas", "Beacon", "Cedar"],
             "values": [[24, 43, 31, 60], [60, 20, 70, 40], [18, 25, 33, 41]]}
    examples = [({"op": "lookup", "series": 0, "category": 1}, 43),
                ({"op": "ranking", "series": 0}, "Apr"),
                ({"op": "aggregation", "series": 0}, 158),
                ({"op": "difference", "series": 0, "left": 0, "right": 3}, 36),
                ({"op": "conditional", "series": 0, "filter_series": 1, "threshold": 40, "comparison": "ge"}, "Apr"),
                ({"op": "trend", "series": 0}, "Mar to Apr")]
    for program, expected in examples:
        assert solve(chart, program) == expected
        assert independent_solve(chart, program) == expected
    monkeypatch.setattr(core, "solve", lambda *_: (_ for _ in ()).throw(RuntimeError("Primary disabled")))
    for program, expected in examples:
        assert independent_solve(chart, program) == expected


@pytest.mark.parametrize("interpreter", [solve, independent_solve])
def test_ambiguity_invalid_conditions_and_non_integer_values_reject(interpreter):
    chart = {"categories": ["Jan", "Feb", "Mar"], "series": ["Atlas", "Beacon"], "values": [[40, 40, 20], [30, 50, 60]]}
    with pytest.raises(ValueError):
        interpreter(chart, {"op": "ranking", "series": 0})
    with pytest.raises(ValueError):
        interpreter(chart, {"op": "conditional", "series": 0, "filter_series": 1, "threshold": 60, "comparison": "ge"})
    with pytest.raises(ValueError):
        interpreter(chart, {"op": "trend", "series": 0})
    chart["values"][0][0] = True
    with pytest.raises(ValueError):
        interpreter(chart, {"op": "lookup", "series": 0, "category": 0})


@pytest.mark.parametrize("mutation", ["shorter_bar", "taller_bar", "missing_value", "wrong_answer"])
def test_final_raster_and_oracle_mutations_reject_even_with_updated_image_hash(tmp_path, mutation):
    task = generate_group(104, "grouped_bar", "lookup")[0]
    path = tmp_path / "controlled.png"
    manifest = render_task(task, path)
    assert validate_task(task, path, manifest)["accepted"]
    if mutation == "wrong_answer":
        task["answer"] += 1
        task["task_sha256"] = task_fingerprint(task)
        expected_failure = "independent_answer"
    else:
        image = Image.open(path).convert("RGB")
        draw = ImageDraw.Draw(image)
        if mutation == "missing_value":
            box = next(r["bbox"] for r in manifest["text_regions"] if r["role"] == "value")
            draw.rectangle((box[0], box[1], box[2], box[3]), fill=manifest["background"])
            expected_failure = "raster_labels"
        else:
            shape = manifest["bars"][0]
            x0, y0, x1, y1 = shape["bbox"]
            if mutation == "shorter_bar":
                draw.rectangle((x0, y0, x1 - 1, y0 + (y1 - y0) // 3), fill=manifest["background"])
            else:
                draw.rectangle((x0, y0 - 16, x1 - 1, y0 - 1), fill=shape["color"])
            expected_failure = "raster_geometry"
        image.save(path)
        # Remove the easy hash alarm: the semantic/pixel audit must still fail.
        manifest["image_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    record = validate_task(task, path, manifest)
    assert not record["accepted"]
    assert any(c["name"] == expected_failure and not c["passed"] for c in record["checks"]), record


def test_group_rejects_cross_split_leakage_and_two_cell_intervention():
    tasks = generate_group(10, "grouped_bar", "aggregation")
    for task in tasks:
        task["validation"]["accepted"] = True  # Isolate group-level semantic checks.
    assert validate_group(tasks)["accepted"]
    bad = deepcopy(tasks)
    bad[2]["split"] = "development"
    assert not validate_group(bad)["accepted"]
    bad = deepcopy(tasks)
    bad[1]["chart"]["values"][1][0] += 3
    assert not validate_group(bad)["accepted"]
    bad = deepcopy(tasks)
    bad[1]["style"]["legend_layout"] = "right"
    assert not validate_group(bad)["accepted"]


def test_style_semantic_corruption_rejects():
    tasks = generate_group(50, "line", "aggregation")
    for task in tasks:
        task["validation"]["accepted"] = True
    tasks[2]["chart"]["values"][0][0] += 1
    assert not validate_group(tasks)["accepted"]


@pytest.mark.parametrize("mutation", ["missing_legend", "clipped_category", "wrong_tick", "missing_line_point", "duplicate_value"])
def test_required_visual_associations_and_scale_cannot_be_spoofed(tmp_path, mutation):
    task = generate_group(919, "line" if mutation == "missing_line_point" else "grouped_bar", "ranking")[0]
    path = tmp_path / "audited.png"
    manifest = render_task(task, path)
    assert validate_task(task, path, manifest)["accepted"]
    image = Image.open(path).convert("RGB")
    draw = ImageDraw.Draw(image)
    if mutation == "missing_legend":
        swatch = manifest["legend_boxes"][0]["bbox"]
        label = next(r["bbox"] for r in manifest["text_regions"] if r["role"] == "legend")
        for box in (swatch, label):
            draw.rectangle(tuple(box), fill=manifest["background"])
        expected_failure = "raster_legend"
    elif mutation == "clipped_category":
        region = next(r for r in manifest["text_regions"] if r["role"] == "category")
        draw.rectangle(tuple(region["bbox"]), fill=manifest["background"])
        region["origin"][0] = -12
        font = ImageFont.load_default(size=region["font_size"])
        region["bbox"] = list(draw.textbbox(tuple(region["origin"]), region["text"], font=font, anchor="lt"))
        draw.text(tuple(region["origin"]), region["text"], font=font, fill=region["color"], anchor="lt")
        expected_failure = "clipping"
    elif mutation == "wrong_tick":
        region = next(r for r in manifest["text_regions"] if r["role"] == "tick" and r["axis_value"] > 0)
        draw.rectangle(tuple(region["bbox"]), fill=manifest["background"])
        region["text"] = str(region["axis_value"] + 1)
        font = ImageFont.load_default(size=region["font_size"])
        region["bbox"] = list(draw.textbbox(tuple(region["origin"]), region["text"], font=font, anchor="lt"))
        draw.text(tuple(region["origin"]), region["text"], font=font, fill=region["color"], anchor="lt")
        expected_failure = "scale_label_binding"
    elif mutation == "missing_line_point":
        x, y = manifest["shapes"][0]["points"][1]
        draw.rectangle((x - 8, y - 8, x + 8, y + 8), fill=manifest["background"])
        expected_failure = "raster_geometry"
    else:
        manifest["text_regions"].append(deepcopy(next(r for r in manifest["text_regions"] if r["role"] == "value")))
        expected_failure = "label_completeness"
    image.save(path)
    manifest["image_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    result = validate_task(task, path, manifest)
    assert not result["accepted"]
    assert any(c["name"] == expected_failure and not c["passed"] for c in result["checks"]), result
    if mutation == "wrong_tick":
        # A forged manifest and matching replacement glyphs must not disguise
        # a wrong visible scale; the raster glyph audit itself still passes.
        assert next(c for c in result["checks"] if c["name"] == "raster_labels")["passed"]


def test_incorrect_companion_answer_is_rejected():
    tasks = generate_group(91, "stacked_bar", "lookup")
    for task in tasks:
        task["validation"]["accepted"] = True
    tasks[1]["answer"] = tasks[0]["answer"]
    result = validate_group(tasks)
    assert not result["accepted"]
    assert not next(c for c in result["checks"] if c["name"] == "evidence_answer_flip")["passed"]


def test_color_aliases_cannot_make_series_visually_identical(tmp_path):
    task = generate_group(23, "line", "lookup", "easy")[0]
    path = tmp_path / "audited.png"
    manifest = render_task(task, path)
    assert validate_task(task, path, manifest)["accepted"]
    task["style"]["palette"] = ["#3067D8", "#3067d8"]
    task["task_sha256"] = task_fingerprint(task)
    result = validate_task(task, path, manifest)
    assert not next(c for c in result["checks"] if c["name"] == "schema")["passed"]
    with pytest.raises(ValueError, match="distinct color"):
        render_task(task, tmp_path / "ambiguous.png")


@pytest.mark.parametrize("mutation", ["unused_setting", "color_aliases", "wrong_base_answer"])
def test_group_checks_visible_style_change_and_all_answers(mutation):
    tasks = generate_group(23, "line", "lookup", "easy")
    for task in tasks:
        task["validation"]["accepted"] = True  # Isolate the group contract.
    if mutation == "wrong_base_answer":
        tasks[0]["answer"] += 1
        tasks[2]["answer"] = tasks[0]["answer"]
        expected_failure = "group_answers"
    else:
        tasks[2]["style"] = deepcopy(tasks[0]["style"])
        if mutation == "unused_setting":
            tasks[2]["style"]["unused"] = "changed"
            tasks[2]["intervention"]["presentation"] = ["unused"]
        else:
            tasks[2]["style"]["palette"] = [color.lower() for color in tasks[0]["style"]["palette"]]
            tasks[2]["intervention"]["presentation"] = ["palette"]
        expected_failure = "style_invariance"
    result = validate_group(tasks)
    assert not result["accepted"]
    assert not next(c for c in result["checks"] if c["name"] == expected_failure)["passed"]
