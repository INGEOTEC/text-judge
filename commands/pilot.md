---
description: Label a small sample with explanations, read it and adjust the codebook before the full run
argument-hint: "--input FILE --rubric FILE [--n 25] [--text-column C]"
---

Run a pilot: label about 25 texts with every formulation, together with the reason the model gave for each label, so the user can read them and adjust the codebook before spending on the full run. You never label texts yourself.

Every command below runs from the user's current directory (do not `cd`). `CLI` stands for `PYTHONPATH="${CLAUDE_PLUGIN_ROOT}" python3 -m text_judge`. If `${CLAUDE_PLUGIN_ROOT}` is not expanded (Copilot CLI does not expand it in commands), use the plugin directory instead: the one that contains `text_judge/__main__.py`, for example under `~/.copilot/installed-plugins/`.

1. Run `CLI pilot $ARGUMENTS --max-seconds 480` in the foreground. The rubric needs an `explanation_key` (`CLI define` always writes one). If it prints an `error:` line, show it and fix the cause with the user (for example, `--text-column` when the file has no `text` column).

2. If the output ends with `pilot incomplete; run the same command again`, run the same command again, and repeat until it no longer says so. Do not stop in the middle: the pilot resumes where it was.

3. Show the user the printed table: one block per text with its final label, the votes, the label and explanation of each formulation, and the totals. The pilot prints the texts (shortened), so this is the one place where texts reach this conversation. Mention the CSV and the summary files it names.

4. Ask whether the labels look right. If not, offer to adjust the codebook with `/text-judge:define` and then run the pilot again. An edited rubric starts a new pilot; an unchanged one resumes.

5. Never label texts yourself and never call a model to do so.
