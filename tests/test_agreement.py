import json
from collections import Counter

import pytest

from text_judge import agreement as ag
from text_judge.data import DataError

A = list("aabb")
B = list("abbb")
UNITS = [list("aa"), list("ab"), list("bb"), list("bb")]


def test_known_values():
    assert ag.raw_agreement(A, B) == 0.75
    assert ag.cohen_kappa(A, B) == pytest.approx(0.5)
    assert ag.krippendorff_alpha(UNITS) == pytest.approx(1 - 0.25 / (30 / 56))
    assert ag.krippendorff_alpha(UNITS) == pytest.approx(0.533333333)


def test_perfect_and_opposite():
    assert ag.cohen_kappa(list("abab"), list("abab")) == 1.0
    assert ag.cohen_kappa(list("abab"), list("baba")) == -1.0
    assert ag.krippendorff_alpha([list("aa"), list("bb")]) == pytest.approx(1.0)


def test_edge_cases():
    assert ag.raw_agreement([], []) is None
    assert ag.cohen_kappa([], []) is None
    assert ag.cohen_kappa(list("aa"), list("aa")) is None          # pe == 1: one category
    assert ag.krippendorff_alpha([]) is None
    assert ag.krippendorff_alpha([list("aa"), list("aa")]) is None  # all values equal
    assert ag.krippendorff_alpha([["a"], ["b"]]) is None           # single-value units
    # a unit with one value is skipped, the rest still count
    assert ag.krippendorff_alpha(UNITS + [["a"]]) == pytest.approx(0.5333333333)


def test_alpha_with_a_missing_value_and_three_coders():
    units = [list("aab"), list("bb"), list("aa"), list("abb")]
    value = ag.krippendorff_alpha(units)
    assert -1 <= value <= 1 and value is not None


def test_bootstrap_is_deterministic_and_propagates_none():
    stat = lambda ix: sum(ix) / len(ix)       # noqa: E731
    first = ag.bootstrap(stat, 50)
    assert first == ag.bootstrap(stat, 50)
    assert first[0] < first[1]
    assert ag.bootstrap(lambda ix: None, 50) is None
    # fewer than 100 valid draws
    calls = {"n": 0}

    def rarely(ix):
        calls["n"] += 1
        return 1.0 if calls["n"] <= 50 else None

    assert ag.bootstrap(rarely, 10) is None


def test_bootstrap_uses_the_report_convention():
    from text_judge import report
    flags = [1, 1, 0, 1, 0, 1, 1, 1, 0, 1]
    ci = ag.bootstrap(lambda ix: sum(flags[i] for i in ix) / len(ix), len(flags))
    assert ci == report.bootstrap_ci(flags)


def test_strata_sizes_proportional_with_a_minimum():
    sizes = ag.strata_sizes({"a": 1000, "b": 50, "c": 5}, 150)
    assert sizes == {"a": 130, "b": 15, "c": 5}
    assert sum(sizes.values()) == 150


def test_strata_sizes_everything_fits():
    assert ag.strata_sizes({"a": 3, "b": 2}, 150) == {"a": 3, "b": 2}


def test_strata_sizes_small_n_lowers_the_minimum():
    # n' // strata = 4 // 2 = 2 each, the rest of 0 is nothing
    assert ag.strata_sizes({"a": 100, "b": 100}, 4) == {"a": 2, "b": 2}
    sizes = ag.strata_sizes({"a": 100, "b": 100, "c": 100}, 7)
    assert sum(sizes.values()) == 7 and min(sizes.values()) >= 2


def test_strata_sizes_a_stratum_smaller_than_the_minimum():
    sizes = ag.strata_sizes({"a": 100, "b": 3}, 50)
    assert sizes["b"] == 3 and sizes["a"] == 47


def test_strata_sizes_empty_stratum_and_ties():
    assert ag.strata_sizes({"a": 0, "b": 20}, 5) == {"a": 0, "b": 5}
    assert ag.strata_sizes({}, 5) == {}
    # equal strata, 3 to share between 2: the earlier one gets the extra
    assert ag.strata_sizes({"a": 50, "b": 50}, 3, minimum=0) == {"a": 2, "b": 1}


def test_stratified_sample_is_deterministic_and_distinct():
    strata = {"a": list(range(200)), "b": list(range(200, 230)), "c": list(range(230, 235))}
    first = ag.stratified_sample(strata, 60, seed=1)
    assert first == ag.stratified_sample(strata, 60, seed=1)
    assert first != ag.stratified_sample(strata, 60, seed=2)
    assert len(first) == len(set(first)) == 60
    counts = Counter("a" if i < 200 else "b" if i < 230 else "c" for i in first)
    assert counts["c"] == 5 and counts["b"] >= 10


def write_lines(path, ids, formulation=1):
    path.write_text("".join(json.dumps({"id": i, "formulation": formulation, "label": "a"})
                            + "\n" for i in ids), encoding="utf-8")


def test_pilot_ids(tmp_path):
    write_lines(tmp_path / "pilot-aaaa.jsonl", [1, 2])
    write_lines(tmp_path / "pilot-bbbb.jsonl", ["2", "x7"], formulation=2)
    write_lines(tmp_path / "other.jsonl", [99])
    assert ag.pilot_ids(tmp_path) == {"1", "2", "x7"}


def test_pilot_ids_missing_and_empty_directory(tmp_path):
    with pytest.raises(DataError, match="does not exist"):
        ag.pilot_ids(tmp_path / "nope")
    (tmp_path / "empty").mkdir()
    assert ag.pilot_ids(tmp_path / "empty") == set()
    assert ag.pilot_files(tmp_path / "empty") == []


LABELS = ("economia", "salud", "otro")


def test_parse_map():
    assert ag.parse_map(["1=economia", " Dos = salud"], LABELS) == {
        "1": "economia", "dos": "salud"}
    assert ag.parse_map([], LABELS) == {}


@pytest.mark.parametrize("items, match", [
    (["1"], "CODE=label"),
    (["=economia"], "empty code"),
    (["1=nada"], "not a label"),
    (["1=economia", "1=salud"], "twice"),
    (["1=economia", " 1 =salud"], "twice"),
    (["a=b=c"], "'b=c' is not a label"),
])
def test_parse_map_errors(items, match):
    with pytest.raises(DataError, match=match):
        ag.parse_map(items, LABELS)


def test_parse_map_splits_on_the_first_equals():
    # "a=b=c" is the code "a" with the label "b=c", which is not a label
    with pytest.raises(DataError, match="'b=c' is not a label"):
        ag.parse_map(["a=b=c"], LABELS)
    assert ag.parse_map(["a=b=c"], ("b=c", "x")) == {"a": "b=c"}


def test_normalise_human():
    mapping = {"1": "economia"}
    assert ag.normalise_human("  ", LABELS, mapping) is None
    assert ag.normalise_human("", LABELS, mapping) is None
    assert ag.normalise_human(" 1 ", LABELS, mapping) == "economia"
    assert ag.normalise_human("Salud", LABELS, mapping) == "salud"
    assert ag.normalise_human("OTRO", LABELS, {}) == "otro"
    with pytest.raises(ag.UnknownLabel) as exc:
        ag.normalise_human(" 7 ", LABELS, mapping)
    assert exc.value.value == "7"


def test_human_column_collects_unknown():
    values, unknown = ag.human_column(["salud", "", "7", "7", "x"], LABELS, {})
    assert values == ["salud", None, None, None, None]
    assert unknown == Counter({"7": 2, "x": 1})


def test_unknown_message_lists_few_values():
    msg = ag.unknown_message("codigo", Counter({"7": 2, "y" * 40: 1}), LABELS)
    assert "'7' (2)" in msg and "y" * 30 + "…" in msg and "y" * 31 not in msg
    assert "--map 1=economia" in msg and "economia, salud, otro" in msg


def test_unknown_message_hides_many_values():
    many = Counter({f"SECRETO texto {i}": 1 for i in range(21)})
    msg = ag.unknown_message("notas", many, LABELS)
    assert "SECRETO" not in msg
    assert msg == ("column notas has 21 distinct values that are not labels; it looks "
                   "like free text — check --human-column")
    assert "SECRETO" in ag.unknown_message("notas", Counter({"SECRETO": 1}), LABELS)


def test_bands():
    assert [ag.kappa_band(x) for x in (-0.1, 0.1, 0.3, 0.5, 0.7, 0.9)] == [
        "poor", "slight", "fair", "moderate", "substantial", "almost perfect"]
    assert ag.alpha_band(0.9).startswith("reliable")
    assert ag.alpha_band(0.7).startswith("enough only for tentative")
    assert ag.alpha_band(0.5).startswith("not reliable")
