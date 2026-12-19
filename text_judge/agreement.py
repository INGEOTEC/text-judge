"""Agreement between the model's labels and human coders.

Social scientists ask how well an automatic coder agrees with human coders, so
this module has Cohen's kappa and Krippendorff's alpha (nominal) with
bootstrap confidence intervals, the stratified validation sample that people
label by hand, the exclusion of the pilot texts (a coder who read them is not
blind) and the mapping of human codes onto the rubric's labels.
Every statistic takes plain lists so it is easy to test.
"""
from __future__ import annotations

import random
from collections import Counter
from pathlib import Path

from text_judge import report, runner
from text_judge.data import DataError

MIN_VALID_DRAWS = 100
MAX_LISTED_UNKNOWN = 20


# --- statistics ----------------------------------------------------------------

def raw_agreement(a: list, b: list) -> float | None:
    """The share of positions where ``a`` and ``b`` hold the same value."""
    if not a:
        return None
    return sum(1 for x, y in zip(a, b) if x == y) / len(a)


def cohen_kappa(a: list, b: list) -> float | None:
    """Cohen's kappa; ``None`` for empty input or when chance agreement is 1."""
    if not a:
        return None
    n = len(a)
    po = raw_agreement(a, b)
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[c] / n * cb[c] / n for c in set(ca) | set(cb))
    if pe == 1:
        return None
    return (po - pe) / (1 - pe)


def krippendorff_alpha(units: list[list]) -> float | None:
    """Krippendorff's alpha for nominal data.

    Each unit holds the values the coders gave to one text (missing values are
    absent). Units with fewer than two values are skipped. ``None`` when there
    is nothing to compare or all the values are equal.
    """
    o: dict = {}
    for unit in units:
        m = len(unit)
        if m < 2:
            continue
        for i, vi in enumerate(unit):
            for j, vj in enumerate(unit):
                if i != j:
                    row = o.setdefault(vi, {})
                    row[vj] = row.get(vj, 0.0) + 1 / (m - 1)
    n = sum(sum(row.values()) for row in o.values())
    if n < 2:
        return None
    n_c = {c: sum(row.values()) for c, row in o.items()}
    d_o = sum(v for c, row in o.items() for k, v in row.items() if c != k) / n
    d_e = sum(n_c[c] * n_c.get(k, 0.0) for c in o for k in n_c if c != k) / (n * (n - 1))
    if d_e == 0:
        return None
    return 1 - d_o / d_e


def bootstrap(stat, n_units: int, B: int = 1000, seed: int = 0) -> tuple[float, float] | None:
    """Percentile 95 % interval of ``stat(indices)`` over resampled units.

    ``stat`` receives a list of ``n_units`` indices drawn with replacement and may
    return ``None``; those draws are skipped. ``None`` when fewer than 100 draws
    are valid.
    """
    rng = random.Random(seed)
    values = []
    for _ in range(B):
        value = stat([rng.randrange(n_units) for _ in range(n_units)])
        if value is not None:
            values.append(value)
    if len(values) < MIN_VALID_DRAWS:
        return None
    values.sort()
    return values[int(0.025 * len(values))], values[int(0.975 * len(values)) - 1]


# --- the validation sample -------------------------------------------------------

def strata_sizes(available: dict[str, int], n: int, minimum: int = 10) -> dict[str, int]:
    """How many texts to draw from each stratum.

    Every non-empty stratum first gets ``min(minimum', available)`` where
    ``minimum' = min(minimum, n' // strata)`` and ``n' = min(n, total)``. The rest
    is shared in proportion to what each stratum has left (largest remainder;
    ties go to the earlier stratum of ``available``).
    """
    total = sum(available.values())
    target = min(n, total)
    live = [s for s, count in available.items() if count > 0]
    sizes = {s: 0 for s in available}
    if not live or target <= 0:
        return sizes
    floor = min(minimum, target // len(live))
    for s in live:
        sizes[s] = min(floor, available[s])
    rest = target - sum(sizes.values())
    left = {s: available[s] - sizes[s] for s in live}
    left_total = sum(left.values())
    if rest > 0 and left_total > 0:
        extra, remainders = {}, {}
        for s in live:
            num = rest * left[s]
            extra[s], remainders[s] = divmod(num, left_total)
        leftover = rest - sum(extra.values())
        order = sorted(live, key=lambda s: (-remainders[s], live.index(s)))
        for s in order[:leftover]:
            extra[s] += 1
        for s in live:
            sizes[s] += extra[s]
    return sizes


def stratified_sample(ids_by_stratum: dict[str, list], n: int, seed: int = 0,
                      minimum: int = 10) -> list:
    """Ids drawn per stratum (seeded), then shuffled together."""
    sizes = strata_sizes({s: len(ids) for s, ids in ids_by_stratum.items()}, n, minimum)
    rng = random.Random(seed)
    chosen: list = []
    for stratum, ids in ids_by_stratum.items():
        chosen.extend(rng.sample(sorted(ids, key=report._sort_key), sizes[stratum]))
    rng.shuffle(chosen)
    return chosen


# --- the pilot ---------------------------------------------------------------------

def pilot_files(pilot_dir) -> list[Path]:
    path = Path(pilot_dir)
    if not path.is_dir():
        raise DataError(f"the pilot directory {pilot_dir} does not exist")
    return sorted(path.glob("pilot-*.jsonl"))


def pilot_ids(pilot_dir) -> set[str]:
    """The ids (as strings) of every ``pilot-*.jsonl`` in the directory.

    Every rubric version counts: a coder who read any of them is not blind.
    """
    ids: set[str] = set()
    for path in pilot_files(pilot_dir):
        ids.update(str(ident) for ident, _ in runner.load_done(path))
    return ids


# --- human labels ------------------------------------------------------------------

class UnknownLabel(Exception):
    """A human value that is neither a mapped code nor a label."""

    def __init__(self, value: str):
        super().__init__(value)
        self.value = value


def parse_map(items: list[str], labels) -> dict[str, str]:
    """``["1=economia", ...]`` to ``{"1": "economia"}`` (keys are case-folded)."""
    mapping: dict[str, str] = {}
    for item in items:
        if "=" not in item:
            raise DataError(f"--map {item!r} must look like CODE=label")
        code, label = item.split("=", 1)
        label = label.strip()
        key = code.strip().casefold()
        if not key:
            raise DataError(f"--map {item!r} has an empty code")
        if label not in labels:
            raise DataError(f"--map {item!r}: {label!r} is not a label; the labels "
                            f"are: {', '.join(labels)}")
        if key in mapping:
            raise DataError(f"--map gives the code {code.strip()!r} twice")
        mapping[key] = label
    return mapping


def normalise_human(value: str, labels, mapping: dict[str, str]) -> str | None:
    """The rubric label for a human cell; ``None`` when empty; ``UnknownLabel`` otherwise."""
    v = value.strip()
    if not v:
        return None
    folded = v.casefold()
    if folded in mapping:
        return mapping[folded]
    for label in labels:
        if folded == label.casefold():
            return label
    raise UnknownLabel(v)


def human_column(cells, labels, mapping) -> tuple[list, Counter]:
    """``(values, unknown)``: a label or ``None`` per cell, and a count of unknown values."""
    values, unknown = [], Counter()
    for cell in cells:
        try:
            values.append(normalise_human(cell, labels, mapping))
        except UnknownLabel as exc:
            values.append(None)
            unknown[exc.value] += 1
    return values, unknown


def unknown_message(column: str, unknown: Counter, labels) -> str:
    """The error for the unknown values of one column (never lists free text)."""
    if len(unknown) > MAX_LISTED_UNKNOWN:
        return (f"column {column} has {len(unknown)} distinct values that are not "
                "labels; it looks like free text — check --human-column")
    listed = ", ".join(
        f"{(v if len(v) <= 30 else v[:30] + '…')!r} ({count})"
        for v, count in unknown.most_common())
    return (f"column {column} has values that are not labels: {listed}. The labels are: "
            f"{', '.join(labels)}; map codes with --map CODE=label, for example "
            f"--map 1={labels[0]}")


# --- reading the numbers --------------------------------------------------------------

def kappa_band(kappa: float) -> str:
    """Landis & Koch's name for a kappa."""
    if kappa < 0:
        return "poor"
    for top, name in ((0.20, "slight"), (0.40, "fair"), (0.60, "moderate"),
                      (0.80, "substantial")):
        if kappa <= top:
            return name
    return "almost perfect"


def alpha_band(alpha: float) -> str:
    """Krippendorff's guide for an alpha."""
    if alpha >= 0.800:
        return "reliable (0.800 or more)"
    if alpha >= 0.667:
        return "enough only for tentative conclusions (0.667 to 0.800)"
    return "not reliable (below 0.667)"
