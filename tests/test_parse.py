from pathlib import Path

import pytest

from text_judge.parse import extract_label
from text_judge.rubric import Rubric, load_rubric

DELITOS = load_rubric(Path(__file__).resolve().parent.parent / "examples" / "delitos" / "rubric.json")

TOY = Rubric(
    name="toy",
    labels=("positive", "negative"),
    negative="negative",
    verdict_key="Label",
    formulations=("{text}",),
)


@pytest.mark.parametrize("response, expected", [
    ("Veredicto: delito", "delito"),
    ("**Veredicto:** no_delito", "no_delito"),
    ("Veredicto: [no delito]", "no_delito"),
    ("el veredicto es delito", "delito"),
    ("<think>Veredicto: delito</think>\nVeredicto: no-delito", "no_delito"),
    ("Veredicto: [delito o no_delito]", "unk"),
    ("Veredicto: [no_delito o delito]", "unk"),
    ("Veredicto: delito\nVeredicto: no_delito", "no_delito"),
    ("", "unk"),
    ("VEREDICTO: DELITO\nExplicación breve: robo", "delito"),
    ("Veredicto: no_delito", "no_delito"),
])
def test_delitos_table(response, expected):
    assert extract_label(response, DELITOS) == expected


def test_no_verdict_line():
    assert extract_label("No sé qué responder.", DELITOS) == "unk"


@pytest.mark.parametrize("response, expected", [
    ("Label: negative", "negative"),
    ("Label: positive", "positive"),
    ("Label: [positive or negative]", "unk"),
    ("Label: [negative or positive]", "unk"),
    ("Label: positive\nLabel: negative", "negative"),
    ("", "unk"),
])
def test_other_rubric(response, expected):
    assert extract_label(response, TOY) == expected


def test_think_without_answer_is_unk():
    assert extract_label("<think>Veredicto: delito</think>", DELITOS) == "unk"


THREE = Rubric(
    name="three",
    labels=("alpha", "beta_two", "gamma"),
    negative="gamma",
    verdict_key="Veredicto",
    formulations=("{text}",),
)


@pytest.mark.parametrize("echo", [
    "[alpha, beta_two o gamma]",
    "[alpha, beta_two or gamma]",
    "[alpha, beta_two, or gamma]",
    "[alpha, beta_two y gamma]",
    "[alpha / beta_two / gamma]",
    "[alpha | beta_two | gamma]",
    "[alpha o beta_two]",
    "[gamma, beta two o alpha]",
])
def test_copied_format_line_with_a_list_is_ignored(echo):
    assert extract_label(f"Veredicto: {echo}", THREE) == "unk"


@pytest.mark.parametrize("echo", [
    "[alpha, beta_two o gamma]",
    "[alpha, beta_two or gamma]",
    "[alpha / beta_two / gamma]",
])
def test_real_verdict_after_a_copied_list(echo):
    response = f"Veredicto: {echo}\nVeredicto: beta_two\nExplicación breve: x"
    assert extract_label(response, THREE) == "beta_two"


@pytest.mark.parametrize("response, expected", [
    ("Veredicto: [gamma]", "gamma"),
    ("Veredicto: alpha", "alpha"),
    ("**Veredicto:** beta two", "beta_two"),
])
def test_three_labels_plain_verdicts(response, expected):
    assert extract_label(response, THREE) == expected


# --- extract_explanation ----------------------------------------------------------

from text_judge.parse import extract_explanation  # noqa: E402

EXPL = Rubric(name="e", labels=("a", "b"), negative="b", verdict_key="Verdict",
              formulations=("{text}",), explanation_key="Brief explanation")


@pytest.mark.parametrize("response, expected", [
    ("Verdict: a\nBrief explanation: It is a robbery.", "It is a robbery."),
    ("Verdict: a\n**Brief explanation:** It is a robbery.", "It is a robbery."),
    ("Verdict: a\n**Brief explanation**: It is a robbery.", "It is a robbery."),
    ("Verdict: a\nBRIEF EXPLANATION: [It  is\ta robbery.]", "It is a robbery."),
    ("Verdict: a\n> - Brief explanation: \"Quoted.\"", "Quoted."),
    ("Verdict: a\nBrief explanation:\n\n  It is on the next line.\n", "It is on the next line."),
    ("Verdict: a\nBrief explanation:", None),
    ("<think>Brief explanation: hidden</think>\nVerdict: a\nBrief explanation: shown",
     "shown"),
    ("<think>Brief explanation: hidden</think>\nVerdict: a", None),
    ("Brief explanation: first\nVerdict: a\nBrief explanation: last", "last"),
    ("Verdict: a", None),
    ("", None),
])
def test_extract_explanation(response, expected):
    assert extract_explanation(response, EXPL) == expected


def test_extract_explanation_without_a_key_is_none():
    assert extract_explanation("Brief explanation: x", TOY) is None


def test_extract_explanation_spanish_key():
    assert extract_explanation("Veredicto: delito\nExplicación breve: Es un robo.",
                               DELITOS) == "Es un robo."


def test_extract_explanation_is_truncated():
    out = extract_explanation("Brief explanation: " + "x" * 600, EXPL)
    assert len(out) == 500 and out.endswith("…") and out[:-1] == "x" * 499
    exact = extract_explanation("Brief explanation: " + "y" * 500, EXPL)
    assert exact == "y" * 500
