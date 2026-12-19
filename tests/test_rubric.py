import json
from pathlib import Path

import pytest

from text_judge.rubric import Rubric, RubricError, load_rubric, render

DELITOS = Path(__file__).resolve().parent.parent / "examples" / "delitos" / "rubric.json"


def valid():
    return {
        "name": "toy",
        "labels": ["a", "b"],
        "negative": "b",
        "verdict_key": "Label",
        "formulations": ["x {text} y", "y {text} x"],
    }


def write(tmp_path, data):
    path = tmp_path / "rubric.json"
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return path


def test_load_delitos():
    r = load_rubric(DELITOS)
    assert isinstance(r, Rubric)
    assert r.k == 3
    assert r.name == "delitos"
    assert r.labels == ("delito", "no_delito")
    assert r.negative == "no_delito"
    assert r.verdict_key == "Veredicto"


def test_delitos_formulations_order():
    f1, f2, f3 = load_rubric(DELITOS).formulations
    assert f1.index("delito: El mensaje") < f1.index("no_delito: El mensaje")
    assert "Veredicto: [delito o no_delito]" in f1
    assert f2.index("no_delito: El mensaje") < f2.index("delito: El mensaje cumple")
    assert "Veredicto: [delito o no_delito]" in f2
    assert f3.index("no_delito: El mensaje") < f3.index("delito: El mensaje cumple")
    assert "Veredicto: [no_delito o delito]" in f3
    for f in (f1, f2, f3):
        assert f.count("{text}") == 1


def test_valid_toy(tmp_path):
    assert load_rubric(write(tmp_path, valid())).k == 2


def test_not_json(tmp_path):
    path = write(tmp_path, "{not json")
    with pytest.raises(RubricError, match="rubric.json"):
        load_rubric(path)


@pytest.mark.parametrize("key", ["name", "labels", "negative", "verdict_key", "formulations"])
def test_missing_key(tmp_path, key):
    data = valid()
    del data[key]
    with pytest.raises(RubricError, match=key):
        load_rubric(write(tmp_path, data))


def test_extra_key(tmp_path):
    data = valid()
    data["other"] = 1
    with pytest.raises(RubricError, match="other"):
        load_rubric(write(tmp_path, data))


def test_too_few_labels(tmp_path):
    data = valid()
    data["labels"] = ["b"]
    with pytest.raises(RubricError):
        load_rubric(write(tmp_path, data))


def test_duplicate_labels(tmp_path):
    data = valid()
    data["labels"] = ["a", "a", "b"]
    with pytest.raises(RubricError):
        load_rubric(write(tmp_path, data))


def test_unk_label(tmp_path):
    data = valid()
    data["labels"] = ["a", "unk", "b"]
    with pytest.raises(RubricError):
        load_rubric(write(tmp_path, data))


def test_negative_not_in_labels(tmp_path):
    data = valid()
    data["negative"] = "c"
    with pytest.raises(RubricError):
        load_rubric(write(tmp_path, data))


def test_empty_formulations(tmp_path):
    data = valid()
    data["formulations"] = []
    with pytest.raises(RubricError):
        load_rubric(write(tmp_path, data))


@pytest.mark.parametrize("form", ["no placeholder", "{text} and {text}"])
def test_formulation_placeholder_count(tmp_path, form):
    data = valid()
    data["formulations"] = ["ok {text}", form]
    with pytest.raises(RubricError):
        load_rubric(write(tmp_path, data))


@pytest.mark.parametrize("key", ["name", "verdict_key"])
def test_empty_string_keys(tmp_path, key):
    data = valid()
    data[key] = ""
    with pytest.raises(RubricError):
        load_rubric(write(tmp_path, data))


def test_render_k1_and_k2(tmp_path):
    r = load_rubric(write(tmp_path, valid()))
    assert render(r, 1, "hi") == "x hi y"
    assert render(r, 2, "hi") == "y hi x"


@pytest.mark.parametrize("k", [0, 3, -1])
def test_render_out_of_range(tmp_path, k):
    r = load_rubric(write(tmp_path, valid()))
    with pytest.raises(ValueError):
        render(r, k, "hi")


def test_render_delitos_k_range():
    r = load_rubric(DELITOS)
    with pytest.raises(ValueError):
        render(r, 0, "x")
    with pytest.raises(ValueError):
        render(r, 4, "x")


def test_render_text_with_braces():
    r = load_rubric(DELITOS)
    text = "algo {con} llaves {0} y {text}"
    out = render(r, 1, text)
    assert "Mensaje: " + text + "\n" in out


def test_missing_file_is_rubric_error(tmp_path):
    with pytest.raises(RubricError, match="nope.json"):
        load_rubric(tmp_path / "nope.json")


# --- explanation_key (optional) -------------------------------------------------

def test_explanation_key_is_absent_by_default(tmp_path):
    assert load_rubric(write(tmp_path, valid())).explanation_key is None


def test_explanation_key_is_accepted(tmp_path):
    data = valid()
    data["explanation_key"] = "Explanation"
    assert load_rubric(write(tmp_path, data)).explanation_key == "Explanation"


@pytest.mark.parametrize("value", ["", "  ", 3, None, ["x"]])
def test_explanation_key_must_be_a_non_empty_string(tmp_path, value):
    data = valid()
    data["explanation_key"] = value
    with pytest.raises(RubricError, match="'explanation_key' must be a non-empty string"):
        load_rubric(write(tmp_path, data))


def test_other_unknown_keys_are_still_rejected(tmp_path):
    data = valid()
    data["explanation_key"] = "E"
    data["colour"] = "red"
    with pytest.raises(RubricError, match="unexpected keys: colour"):
        load_rubric(write(tmp_path, data))


# --- rubric_digest ----------------------------------------------------------------

from text_judge.rubric import rubric_digest  # noqa: E402


def test_rubric_digest_is_stable_and_short(tmp_path):
    a = load_rubric(write(tmp_path, valid()))
    b = load_rubric(write(tmp_path, valid()))
    assert rubric_digest(a) == rubric_digest(b)
    assert len(rubric_digest(a)) == 12
    int(rubric_digest(a), 16)


def test_rubric_digest_changes_with_the_content(tmp_path):
    base = rubric_digest(load_rubric(write(tmp_path, valid())))
    for change in ({"formulations": ["x {text} y", "y {text} z"]},
                   {"name": "toy2"}, {"negative": "a"}, {"verdict_key": "Other"},
                   {"explanation_key": "Why"}, {"labels": ["a", "b", "c"]}):
        data = valid()
        data.update(change)
        assert rubric_digest(load_rubric(write(tmp_path, data))) != base, change


def test_delitos_has_the_spanish_explanation_key():
    assert load_rubric(DELITOS).explanation_key == "Explicación breve"
