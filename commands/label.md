---
description: Label your own table of texts (CSV or Excel) with a codebook, step by step, from the pilot to the validation
argument-hint: "<file> [--sheet NAME]"
---

Guide the user through labelling their own file with text-judge: from their codebook to a labelled table. The CLI does every computation and writes every file; you only ask, run and explain. Ask exactly **one** `AskUserQuestion` call per step (`ask_user` in Copilot CLI, `question` in opencode).

Every command below runs from the user's current directory (do not `cd`). `CLI` stands for `PYTHONPATH="${CLAUDE_PLUGIN_ROOT}" python3 -m text_judge`. If `${CLAUDE_PLUGIN_ROOT}` is not expanded (Copilot CLI does not expand it in commands), use the plugin directory instead: the one that contains `text_judge/__main__.py`, for example under `~/.copilot/installed-plugins/`.

`FILE` is the file named in `$ARGUMENTS` (and `S` its `--sheet`, when given). Write the user's words in plain language: the user is a researcher, not a programmer.

0. **Rules for the whole command.**
   - Never label a text yourself, and never call a model to do so: only the CLI labels.
   - Never open or read `FILE` directly. Learn about it only through `CLI columns`, and see texts only in the table that the pilot prints.
   - Run every CLI command from the user's current directory, in the foreground, and wait for it to finish. The only exception is `CLI start`, which returns immediately by itself.

1. **Workspace.** `W` is `<the directory of FILE>/<the stem of FILE>-text-judge/`; create it if it is missing. It holds:
   - `codebook.json` and `rubric.json`;
   - `pilot/`;
   - `results.jsonl`;
   - `<stem>-labelled.csv`;
   - `<stem>-review.csv`;
   - `validation.csv`.

   If `W/results.jsonl` exists, or `CLI status` lists a job whose `out` is `W/results.jsonl`, say what state it is in and jump to step 7 (the job is running or waiting) or to step 8 (it is complete). Taking the table arguments of step 3 from the job's `argv` is fine; if they are not known, ask for them again.

2. **Host.** Run `CLI config show --json`. If the engine has no model, tell the user to run `/text-judge:init` first, and stop.

3. **The data.** Run `CLI columns FILE [--sheet S] --json`. Make one `AskUserQuestion` call with these questions:
   - **The text column**: the `suggested_text_column` first, marked recommended, then the other columns.
   - **The id column**: "no id column: use row numbers" (recommended, unless a column has `distinct` equal to `rows`, in which case recommend that column), then the other columns.

   Remember the answers as the **table arguments** for every later command: `--text-column NAME`, `--id-column NAME` (none when ids are row numbers) and `--sheet S`.

   The first time, say in one line that the texts go to the model provider behind the configured engine, and that `CLI privacy` prints the statement for an ethics committee.

4. **The codebook.** Follow the steps of `/text-judge:define` (`commands/define.md`), with the spec at `W/codebook.json` and the rubric at `W/rubric.json`, until the user approves formulation 1. The command that turns the spec into the rubric is `CLI define W/codebook.json --out W/rubric.json --k K` (add `--force` when rewriting `W/rubric.json`).

5. **Pilot.**
   - Run `CLI pilot --input FILE <table args> --rubric W/rubric.json --out-dir W/pilot --max-seconds 480`. Run the same command again while it prints `pilot incomplete`.
   - Show the table it prints (the one place where texts reach this conversation), then make one `AskUserQuestion` call: "The labels look right, continue" / "Adjust the codebook" (go back to step 4; the pilot then starts afresh by itself) / "Stop here".

6. **Estimate and confirm.**
   - Run `CLI estimate --input FILE <table args> --rubric W/rubric.json --pilot-dir W/pilot --out W/results.jsonl` and show it in plain words.
   - Make one `AskUserQuestion` call: "Start the full run in the background" / "Stop here". Mention `/text-judge:init --advanced` if the user wants to set call limits first.

7. **Run.**
   - Run `CLI start --input FILE <table args> --rubric W/rubric.json --out W/results.jsonl`.
   - Tell the user, in plain words: the job id; that they can close this conversation; that `/text-judge:status` shows the progress; and that running `/text-judge:label FILE` again, once it has finished, delivers the results.
   - When this step is reached on a later invocation with the job running or waiting, run `CLI status <id>`, show it and stop.

8. **Deliver.** When the job is `complete`:
   - Run `CLI export W/results.jsonl --input FILE <table args> --rubric W/rubric.json --out W/<stem>-labelled.csv --force`.
   - Run `CLI review W/results.jsonl --input FILE <table args> --rubric W/rubric.json --out W/<stem>-review.csv --force`.
   - Run `CLI report W/results.jsonl --rubric W/rubric.json`.
   - Summarise in plain words: how many texts got each label; the consistency, as "in N% of the texts the k versions of the instruction agreed"; how many texts are in the review queue and why they are worth reading (the versions disagreed on them); and the paths of both files.
   - If the job `failed` or `died`, show the last log lines from `CLI status <id>` and say that running `CLI start` again with the same arguments resumes where it stopped.

9. **Validation (offer, do not force).** Say that this step is optional: without it the user still has the consistency and the review queue. Make one `AskUserQuestion` call with three options:
   - **"Prepare a blind sample to label by hand"**:
     - Run `CLI sample W/results.jsonl --input FILE <table args> --rubric W/rubric.json --out W/validation.csv --exclude-pilot W/pilot` and explain the blind coding: the file has the texts and an empty `human_label` column, and not the model's labels.
     - When the user comes back with it filled in, run `CLI agreement W/results.jsonl --rubric W/rubric.json --human W/validation.csv --exclude-pilot W/pilot`.
   - **"I already have human codes in a column of my file"**:
     - Ask which column it is. Take the choices from the `columns` output of step 3; never read the file.
     - Ask how its codes map to the rubric's labels.
     - Run `CLI agreement W/results.jsonl --rubric W/rubric.json --human FILE [--sheet S] [--id-column C] --human-column COL --map CODE=label ... --exclude-pilot W/pilot`. Pass the same `--id-column` as in the other commands, or none when the ids are row numbers.
     - If it fails listing unknown values, ask for the missing mappings and run it again.
   - **"Skip validation"**.

   Explain any agreement result with its "In plain words" paragraph. Always pass `--exclude-pilot W/pilot`: the pilot texts helped tune the rubric, so they must not count.
