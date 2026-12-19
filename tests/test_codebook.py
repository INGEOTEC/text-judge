import json
from copy import deepcopy
from math import factorial
from pathlib import Path

import pytest

from text_judge.codebook import (CodebookError, build_rubric, formulation, load_spec,
                                 orders, validate_spec)
from text_judge.rubric import load_rubric

DELITOS = Path(__file__).resolve().parent.parent / "examples" / "delitos" / "rubric.json"


def delitos_spec():
    return {
        "name": "delitos",
        "language": "es",
        "task": "determinar si el siguiente mensaje de una red social reporta un delito.",
        "conditions_intro": "Un mensaje reporta un delito cuando cumple las cuatro "
                            "condiciones siguientes:",
        "conditions": [
            "Se puede contestar la pregunta \"¿cuál es el delito?\".",
            "El mensaje describe un hecho.",
            "El objetivo del mensaje es el delito, es decir, no es una opinión ni usa "
            "el delito para comunicar otro evento.",
            "No se trata de un accidente.",
        ],
        "input_name": "Mensaje",
        "categories": [
            {"label": "delito",
             "definition": "El mensaje cumple las cuatro condiciones."},
            {"label": "no_delito",
             "definition": "El mensaje no cumple alguna de las condiciones, es decir:\n"
                           "• no se puede decir cuál es el delito,\n"
                           "• es una opinión y no un hecho,\n"
                           "• usa el delito para comunicar otro evento,\n"
                           "• describe un accidente."},
        ],
        "fallback": "no_delito",
    }


def english_spec():
    return {
        "name": "tone",
        "language": "en",
        "task": "decide the tone of the message.",
        "categories": [
            {"label": "angry", "definition": "The author is angry."},
            {"label": "happy", "definition": "The author is happy."},
            {"label": "sad", "definition": "The author is sad."},
            {"label": "other", "definition": "None of the above."},
        ],
        "fallback": "other",
    }


def test_delitos_formulations_byte_for_byte():
    spec = validate_spec(delitos_spec())
    f1, f2, f3 = json.loads(DELITOS.read_text(encoding="utf-8"))["formulations"]
    assert formulation(spec, (0, 1), (0, 1)) == f1
    assert formulation(spec, (1, 0), (0, 1)) == f2
    assert formulation(spec, (1, 0), (1, 0)) == f3


def test_defaults_are_filled():
    spec = validate_spec(delitos_spec())
    assert spec["verdict_key"] == "Veredicto"
    assert spec["explanation_key"] == "Explicación breve"
    spec = validate_spec(english_spec())
    assert spec["input_name"] == "Text"
    assert spec["verdict_key"] == "Verdict"
    assert spec["explanation_key"] == "Brief explanation"


def test_english_template():
    spec = validate_spec(english_spec())
    text = formulation(spec, (0, 1, 2, 3), (3, 2, 1, 0))
    assert text == (
        "You are an evaluator. Your task is to decide the tone of the message.\n\n"
        "Input\n\nText: {text}\n\n"
        "Criteria\n\n"
        "angry: The author is angry.\n\nhappy: The author is happy.\n\n"
        "sad: The author is sad.\n\nother: None of the above.\n\n"
        "Output format\n\n"
        "Verdict: [other, sad, happy or angry]\n"
        "Brief explanation: [One sentence that explains the decision]")


def test_formulation_rejects_bad_orders():
    spec = validate_spec(english_spec())
    with pytest.raises(CodebookError, match="permutation"):
        formulation(spec, (0, 1), (0, 1, 2, 3))


# --- orders -------------------------------------------------------------------

def test_orders_first_is_identity_and_deterministic():
    a = orders(3, 5)
    assert a[0] == ((0, 1, 2), (0, 1, 2))
    assert a == orders(3, 5)
    assert orders(3, 5, seed=1) != a


def test_orders_are_distinct_permutations():
    pairs = orders(3, 12)
    assert len(set(pairs)) == 12
    for items, options in pairs:
        assert sorted(items) == sorted(options) == [0, 1, 2]


def test_orders_use_the_seeded_generator_in_order():
    import random
    rng = random.Random(0)
    items = tuple(rng.sample(range(3), 3))
    options = tuple(rng.sample(range(3), 3))
    assert orders(3, 2)[1] == (items, options)


def test_orders_maximum():
    assert len(orders(2, 4)) == 4
    assert len(set(orders(2, 4))) == 4
    with pytest.raises(CodebookError, match="between 1 and 4"):
        orders(2, 5)
    with pytest.raises(CodebookError, match=str(factorial(3) ** 2)):
        orders(3, 37)
    with pytest.raises(CodebookError):
        orders(2, 0)


# --- validation: one test per rule ----------------------------------------------

def bad(mutate, match):
    spec = deepcopy(delitos_spec())
    mutate(spec)
    with pytest.raises(CodebookError, match=match):
        validate_spec(spec)


def test_spec_must_be_an_object():
    with pytest.raises(CodebookError, match="JSON object"):
        validate_spec([])


def test_unknown_key():
    bad(lambda s: s.update(colour="red"), "unexpected keys: colour")


@pytest.mark.parametrize("key", ["name", "language", "task", "categories", "fallback"])
def test_missing_required_key(key):
    bad(lambda s: s.pop(key), f"missing keys: {key}")


@pytest.mark.parametrize("name", ["bad name", "á", "a/b", ""])
def test_bad_name(name):
    bad(lambda s: s.update(name=name), "name")


def test_bad_language():
    bad(lambda s: s.update(language="fr"), "language")


def test_conditions_without_intro():
    bad(lambda s: s.pop("conditions_intro"), "conditions_intro")


def test_intro_without_conditions():
    bad(lambda s: s.pop("conditions"), "only used together")


def test_bad_conditions():
    bad(lambda s: s.update(conditions=[]), "non-empty list")
    bad(lambda s: s.update(conditions=["ok", 3]), "non-empty list")


@pytest.mark.parametrize("label", ["Delito", "1a", "con espacio", "ñu", "", "unk", 3])
def test_bad_label(label):
    bad(lambda s: s["categories"][0].update(label=label), "label|reserved")


def test_unk_is_reserved():
    bad(lambda s: s["categories"][0].update(label="unk"), "reserved")


def test_duplicate_label():
    bad(lambda s: s["categories"][1].update(label="delito"), "duplicate label")


def test_labels_equal_without_underscore():
    bad(lambda s: s["categories"][1].update(label="del_ito"), "same once '_'")


def test_empty_definition():
    bad(lambda s: s["categories"][0].update(definition="  "), "definition")


def test_category_shape():
    bad(lambda s: s["categories"][0].update(extra=1), "exactly the keys")
    bad(lambda s: s.update(categories=s["categories"][:1]), "at least 2")


def test_definition_may_hold_newlines():
    spec = validate_spec(delitos_spec())
    assert "\n" in spec["categories"][1]["definition"]


@pytest.mark.parametrize("where", ["task", "category", "condition", "input_name"])
def test_text_placeholder_is_rejected(where):
    def mutate(s):
        if where == "task":
            s["task"] += " {text}"
        elif where == "category":
            s["categories"][0]["definition"] += " {text}"
        elif where == "condition":
            s["conditions"][0] += " {text}"
        else:
            s["input_name"] = "{text}"
    bad(mutate, r"\{text\}")


def test_fallback_must_be_a_label():
    bad(lambda s: s.update(fallback="otro"), "fallback")


def test_optional_keys_must_be_non_empty_strings():
    bad(lambda s: s.update(verdict_key=""), "verdict_key")
    bad(lambda s: s.update(explanation_key=3), "explanation_key")
    bad(lambda s: s.update(input_name=" "), "input_name")


def test_load_spec(tmp_path):
    path = tmp_path / "spec.json"
    path.write_text(json.dumps(english_spec()), encoding="utf-8")
    assert load_spec(path)["verdict_key"] == "Verdict"
    with pytest.raises(CodebookError, match="nope.json: cannot be read"):
        load_spec(tmp_path / "nope.json")
    path.write_text("{", encoding="utf-8")
    with pytest.raises(CodebookError, match="not valid JSON"):
        load_spec(path)
    path.write_text(json.dumps({"name": "x"}), encoding="utf-8")
    with pytest.raises(CodebookError, match="spec.json: missing keys"):
        load_spec(path)


# --- build_rubric ---------------------------------------------------------------

def test_build_rubric_four_categories(tmp_path):
    spec = validate_spec(english_spec())
    rubric = build_rubric(spec, k=3)
    assert list(rubric) == ["name", "labels", "negative", "verdict_key",
                            "explanation_key", "formulations"]
    assert rubric["labels"] == ["angry", "happy", "sad", "other"]
    assert rubric["negative"] == "other"
    assert rubric["explanation_key"] == "Brief explanation"
    forms = rubric["formulations"]
    assert len(set(forms)) == 3
    assert all(f.count("{text}") == 1 for f in forms)
    assert forms[0] == formulation(spec, (0, 1, 2, 3), (0, 1, 2, 3))
    assert build_rubric(spec, k=3) == rubric
    path = tmp_path / "r.json"
    path.write_text(json.dumps(rubric), encoding="utf-8")
    loaded = load_rubric(path)
    assert loaded.labels == ("angry", "happy", "sad", "other")
    assert loaded.explanation_key == "Brief explanation"


def test_formulations_differ_only_in_order():
    spec = validate_spec(english_spec())
    forms = build_rubric(spec, k=4)["formulations"]
    reference = sorted(forms[0].splitlines())
    # Same lines except the verdict line, whose options are permuted.
    for form in forms[1:]:
        lines = [x for x in form.splitlines() if not x.startswith("Verdict:")]
        base = [x for x in forms[0].splitlines() if not x.startswith("Verdict:")]
        assert sorted(lines) == sorted(base)
    assert reference


def test_build_rubric_k_too_large():
    spec = validate_spec(delitos_spec())
    with pytest.raises(CodebookError, match="between 1 and 4"):
        build_rubric(spec, k=5)
    assert len(build_rubric(spec, k=4)["formulations"]) == 4
