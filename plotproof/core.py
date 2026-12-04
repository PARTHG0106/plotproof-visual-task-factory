"""Seeded, independently checkable chart reasoning task specifications.

Generation never uses a language model for ground truth. A group is a controlled
experiment: one base, one changed datum with a changed answer, one restyling.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import random
from typing import Any

GENERATOR_VERSION = "1.0.0"
FAMILIES = ("grouped_bar", "stacked_bar", "line")
OPERATIONS = ("lookup", "ranking", "aggregation", "difference", "conditional", "trend")
DIFFICULTIES = ("easy", "medium", "hard")
PALETTES = (("#3067D8", "#A95918", "#167D69"), ("#8348BD", "#137B9A", "#AB4D40"))


def canonical_hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def task_fingerprint(task: dict) -> str:
    """Hash the immutable specification, separately from post-render evidence."""
    return canonical_hash({k: v for k, v in task.items() if k not in ("validation", "image_sha256", "task_sha256")})


def _checked(chart: dict, program: dict) -> tuple[list[str], list[str], list[list[int]]]:
    categories, series, values = chart["categories"], chart["series"], chart["values"]
    if not (2 <= len(categories) <= 6 and 2 <= len(series) <= 3):
        raise ValueError("Charts require 2–6 categories and 2–3 series.")
    if len(set(categories)) != len(categories) or len(set(series)) != len(series):
        raise ValueError("Category and series labels must be unique.")
    if any(not isinstance(label, str) or not label.strip() for label in categories + series):
        raise ValueError("Labels must be nonempty strings.")
    if len(values) != len(series) or any(len(row) != len(categories) for row in values):
        raise ValueError("Values must form a series-major rectangular matrix.")
    if any(type(v) is not int or not 1 <= v <= 200 for row in values for v in row):
        raise ValueError("This generator uses positive integer values from 1 to 200.")
    if program.get("op") not in OPERATIONS:
        raise ValueError("Unknown reasoning operation.")
    s = program.get("series")
    if type(s) is not int or not 0 <= s < len(series):
        raise ValueError("Invalid selected series.")
    return categories, series, values


def solve(chart: dict, program: dict) -> str | int:
    """Primary interpreter; deliberately independent of rendering."""
    categories, _, values = _checked(chart, program)
    op, row = program["op"], values[program["series"]]
    if op == "lookup":
        i = program["category"]
        if type(i) is not int or not 0 <= i < len(categories):
            raise ValueError("Invalid lookup category.")
        return row[i]
    if op == "aggregation":
        return sum(row)
    if op == "difference":
        left, right = program["left"], program["right"]
        if any(type(i) is not int or not 0 <= i < len(categories) for i in (left, right)) or left == right:
            raise ValueError("Difference requires two distinct categories.")
        return abs(row[left] - row[right])
    if op == "ranking":
        maximum = max(row)
        winners = [i for i, value in enumerate(row) if value == maximum]
        if len(winners) != 1:
            raise ValueError("Ranking has a tied answer.")
        return categories[winners[0]]
    if op == "conditional":
        fs, threshold = program["filter_series"], program["threshold"]
        if type(fs) is not int or not 0 <= fs < len(values) or fs == program["series"]:
            raise ValueError("The condition must refer to a different valid series.")
        if type(threshold) is not int or program.get("comparison") != "ge":
            raise ValueError("Conditional programs require an integer >= threshold.")
        eligible = [i for i, value in enumerate(values[fs]) if value >= threshold]
        if len(eligible) < 2:
            raise ValueError("The condition must leave at least two eligible categories.")
        maximum = max(row[i] for i in eligible)
        winners = [i for i in eligible if row[i] == maximum]
        if len(winners) != 1:
            raise ValueError("Conditional ranking has a tied answer.")
        return categories[winners[0]]
    rises = [row[i + 1] - row[i] for i in range(len(row) - 1)]
    maximum = max(rises)
    if maximum <= 0 or rises.count(maximum) != 1:
        raise ValueError("Trend requires a unique positive largest increase.")
    i = rises.index(maximum)
    return f"{categories[i]} to {categories[i + 1]}"


def independent_solve(chart: dict, program: dict) -> str | int:
    """Separate verifier using labelled records and sorting, not ``solve``.

    The verifier is a second implementation of the task contract, not a model
    vote or a reused primary result. Both implementations can still share a
    specification error, which is why property and mutation tests also exist.
    """
    labels = chart["categories"]
    names = chart["series"]
    matrix = chart["values"]
    if not (2 <= len(labels) <= 6 and 2 <= len(names) <= 3):
        raise ValueError("Invalid independent chart dimensions.")
    if len(set(labels)) != len(labels) or len(set(names)) != len(names):
        raise ValueError("Duplicate labels.")
    if any(not isinstance(x, str) or not x.strip() for x in labels + names):
        raise ValueError("Invalid labels.")
    if len(matrix) != len(names) or any(len(r) != len(labels) for r in matrix):
        raise ValueError("Ragged chart.")
    if any(type(x) is not int or x <= 0 or x > 200 for r in matrix for x in r):
        raise ValueError("Invalid chart values.")
    si = program["series"]
    if type(si) is not int or si < 0 or si >= len(names):
        raise ValueError("Invalid series.")
    records = {label: {name: matrix[j][i] for j, name in enumerate(names)} for i, label in enumerate(labels)}
    selected = names[si]
    op = program["op"]
    if op == "lookup":
        ci = program["category"]
        if type(ci) is not int or ci < 0 or ci >= len(labels):
            raise ValueError("Invalid category.")
        return records[labels[ci]][selected]
    if op == "aggregation":
        total = 0
        for record in records.values():
            total += record[selected]
        return total
    if op == "difference":
        a, b = program["left"], program["right"]
        if type(a) is not int or type(b) is not int or not 0 <= a < len(labels) or not 0 <= b < len(labels) or a == b:
            raise ValueError("Invalid difference operands.")
        high, low = sorted((records[labels[a]][selected], records[labels[b]][selected]), reverse=True)
        return high - low
    if op in ("ranking", "conditional"):
        candidates = list(records.items())
        if op == "conditional":
            fsi = program["filter_series"]
            threshold = program["threshold"]
            if type(fsi) is not int or fsi < 0 or fsi >= len(names) or fsi == si or type(threshold) is not int or program.get("comparison") != "ge":
                raise ValueError("Invalid condition.")
            candidates = [(label, rec) for label, rec in candidates if rec[names[fsi]] >= threshold]
            if len(candidates) < 2:
                raise ValueError("Too few condition matches.")
        ordered = sorted(candidates, key=lambda item: item[1][selected], reverse=True)
        if ordered[0][1][selected] == ordered[1][1][selected]:
            raise ValueError("Independent oracle found a tie.")
        return ordered[0][0]
    if op == "trend":
        changes = []
        previous = labels[0]
        for current in labels[1:]:
            changes.append((records[current][selected] - records[previous][selected], previous, current))
            previous = current
        ordered = sorted(changes, reverse=True)
        if ordered[0][0] <= 0 or (len(ordered) > 1 and ordered[0][0] == ordered[1][0]):
            raise ValueError("Independent oracle found an ambiguous trend.")
        _, a, b = ordered[0]
        return a + " to " + b
    raise ValueError("Unsupported independent operation.")


def _question(chart: dict, program: dict) -> str:
    s = chart["series"][program["series"]]
    labels = chart["categories"]
    op = program["op"]
    if op == "lookup":
        return f"How many items did {s} process in {labels[program['category']]}? Answer with one integer."
    if op == "ranking":
        return f"In which month did {s} process the most items? Answer with the month label only."
    if op == "aggregation":
        return f"What is the total number of items processed by {s} across all months shown? Answer with one integer."
    if op == "difference":
        a, b = labels[program["left"]], labels[program["right"]]
        return f"What is the absolute difference in items processed by {s} between {a} and {b}? Answer with one integer."
    if op == "conditional":
        filter_name = chart["series"][program["filter_series"]]
        return f"Among months when {filter_name} processed at least {program['threshold']} items, which month has the most items processed by {s}? Answer with the month label only."
    return f"Between which consecutive months did {s} have its largest increase in items processed? Answer in the form 'Jan to Feb', using the actual month labels."


def _readable_values(family: str, values: list[list[int]]) -> bool:
    if family == "line":
        # The line value labels use the same horizontal positions. Keep their
        # baselines apart; rendering later checks the actual boxes as well.
        for column in zip(*values):
            ordered = sorted(column)
            if any(b - a < 9 for a, b in zip(ordered, ordered[1:])):
                return False
    return all(18 <= v <= 100 for row in values for v in row)


def generate_group(seed: int, family: str, operation: str, difficulty: str = "medium", split: str = "test") -> list[dict]:
    if type(seed) is not int or seed < 0:
        raise ValueError("Seed must be a nonnegative integer.")
    if family not in FAMILIES or operation not in OPERATIONS or difficulty not in DIFFICULTIES or split not in ("development", "test"):
        raise ValueError("Unsupported family, operation, difficulty, or split.")
    # Include all generation controls; changing coverage order cannot change a
    # task's RNG stream, and development/test seeds have distinct identities.
    rng = random.Random(canonical_hash([GENERATOR_VERSION, seed, family, operation, difficulty, split]))
    n, m = {"easy": (3, 2), "medium": (4, 3), "hard": (5, 3)}[difficulty]
    categories = ["Jan", "Feb", "Mar", "Apr", "May"][:n]
    series = ["Atlas", "Beacon", "Cedar"][:m]
    for _attempt in range(600):
        if family == "line":
            columns = []
            for _ in range(n):
                column = [rng.randint(19, 29), rng.randint(43, 53), rng.randint(67, 77)][:m]
                rng.shuffle(column)
                columns.append(column)
            values = [list(row) for row in zip(*columns)]
        else:
            values = [[rng.randint(20, 78) for _ in range(n)] for _ in range(m)]
        chart = {"categories": categories, "series": series, "values": values, "title": "Monthly warehouse throughput", "unit": "items"}
        program: dict = {"op": operation, "series": rng.randrange(m)}
        if operation == "lookup":
            program["category"] = rng.randrange(n)
        elif operation == "difference":
            program["left"], program["right"] = rng.sample(range(n), 2)
        elif operation == "conditional":
            fs = rng.choice([j for j in range(m) if j != program["series"]])
            ranked = sorted(values[fs])
            # Exclude at least one category and leave at least two eligible.
            threshold = ranked[-2] if n == 3 else ranked[n // 2]
            program.update(filter_series=fs, threshold=threshold, comparison="ge")
            if sum(v >= threshold for v in values[fs]) == n:
                continue  # A condition that excludes nothing adds no reasoning.
        try:
            answer = solve(chart, program)
            if independent_solve(chart, program) != answer:
                raise RuntimeError("Oracle disagreement during generation.")
        except ValueError:
            continue
        candidates = []
        # Only the queried series changes, so changes have an easily stated
        # causal interpretation. No replacement question or altered program.
        si = program["series"]
        for ci in range(n):
            if operation == "lookup" and ci != program["category"]:
                continue
            if operation == "difference" and ci not in (program["left"], program["right"]):
                continue
            if operation == "conditional" and values[program["filter_series"]][ci] < program["threshold"]:
                continue
            for new in range(18, 101):
                if new == values[si][ci] or abs(new - values[si][ci]) < 8:
                    continue
                changed = deepcopy(chart)
                changed["values"][si][ci] = new
                if not _readable_values(family, changed["values"]):
                    continue
                try:
                    changed_answer = solve(changed, program)
                    if changed_answer != answer and independent_solve(changed, program) == changed_answer:
                        candidates.append((ci, new, changed_answer))
                except ValueError:
                    pass
        if not candidates:
            continue
        ci, new, changed_answer = rng.choice(candidates)
        gid = "g-" + canonical_hash([GENERATOR_VERSION, seed, family, operation, difficulty, split])[:20]
        base_id = gid + "-base"
        common = {"group_id": gid, "seed": seed, "split": split, "family": family, "operation": operation, "difficulty": difficulty,
                  "question": _question(chart, program), "answer_type": "number" if type(answer) is int else "label", "program": program}
        tasks = []
        for variant in ("base", "evidence", "style"):
            t = deepcopy(common)
            t.update(id=gid + "-" + variant, variant=variant, chart=deepcopy(chart), answer=answer,
                     style={"palette": list(PALETTES[0][:m]), "legend_layout": "top", "background": "#FFFEFB"},
                     intervention={"base_id": base_id, "changed_cells": [], "presentation": []},
                     validation={"accepted": False, "checks": [], "limitations": ["Not rendered or audited yet."]},
                     image_path="images/" + gid + "-" + variant + ".png", image_sha256="")
            if variant == "evidence":
                t["chart"]["values"][si][ci] = new
                t["answer"] = changed_answer
                t["intervention"]["changed_cells"] = [{"series": si, "category": ci, "before": values[si][ci], "after": new}]
            elif variant == "style":
                t["style"] = {"palette": list(PALETTES[1][:m]), "legend_layout": "right", "background": "#F8FAFD"}
                t["intervention"]["presentation"] = ["palette", "legend_layout", "background"]
            t["task_sha256"] = task_fingerprint(t)
            tasks.append(t)
        return tasks
    raise ValueError(f"No unambiguous, readable {family}/{operation} group after 600 bounded attempts.")
