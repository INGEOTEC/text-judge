---
name: text-judge-define
description: Turn your codebook (task and categories) into a text-judge rubric
---

Usage: `$text-judge-define [SPEC.json]`

Run from the user's project directory without changing directories.
Before each shell invocation, set SKILL to the safely quoted absolute path of
this SKILL.md and run the following setup in the same shell:

```sh
ROOT=$(python3 -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).resolve().parents[3])' "$SKILL") || exit 1
test -f "$ROOT/text_judge/__main__.py" || exit 1
```

If verification fails, stop and report the installation problem.
ARGS means the arguments after the skill name. Preserve flags and quote each
value separately. Never evaluate user input as shell code. Omit absent optional
arguments. Ask for missing required inputs before running the command.
Group each round of questions in one numbered message and wait for the user's
reply before continuing. Never infer approval from silence or a default.

Help the user turn the codebook they already have in prose into a rubric that text-judge can use. You only write the spec and run `define`. Never label any text and never call a model to do so.

Every command below runs from the user's current directory (do not `cd`). `CLI` stands for `PYTHONPATH="$ROOT" python3 -m text_judge`.

1. If `ARGS` names an existing spec file, skip to step 4 with that spec. Ask only where to save the rubric (default `./rubric.json`) and how many formulations (3 recommended).

2. Send **one** numbered message with these questions:
   - **Language** of the codebook: `es` or `en`.
   - **Where to save**: the spec (default `./codebook.json`) and the rubric (default `./rubric.json`).
   - **Number of formulations**: 3 (recommended), or another number. They differ only in the order of the criteria and of the options.

3. Ask the user to paste the task description and the categories with their definitions, exactly as their codebook words them. Then write the spec JSON, keeping the user's wording **verbatim**. Do not invent conditions or categories. The spec has these keys:
   - `name` (letters, digits, `_`, `-`), `language`, `task` (completes "Tu tarea es …" / "Your task is to …"), `categories` (a list of `{"label", "definition"}`, at least 2) and `fallback`;
   - optional: `conditions_intro` with `conditions` (a numbered list that comes before the criteria; one needs the other), `input_name`, `verdict_key`, `explanation_key`.
   - A label is lower-case ASCII: a letter, then letters, digits or `_` (for example `violencia_fisica`); it cannot be `unk`. No text may contain `{text}`.

   Ask which category to use as the **fallback** when the formulations do not reach a majority. Recommend an "other / none" category if the codebook has one.

4. Run `CLI define SPEC --out RUBRIC --k K` (add `--force` when rewriting an existing rubric) and show its output. If it prints an `error:` line, fix the spec and run it again.

5. Ask the user to approve the rubric or to change something. On a change, edit the spec and go back to step 4. `CLI show-rubric RUBRIC --formulation N` shows any other formulation.

6. Never label any text, and never call a model to do so.
