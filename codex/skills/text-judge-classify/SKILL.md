---
name: text-judge-classify
description: Label texts with the small model of your coding agent, one text per call, using a rubric
---

Usage: `$text-judge-classify --input FILE --rubric FILE --out FILE [--engine E] [--model M] [--max-seconds S]`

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

Before predict or start, summarize the input, rubric, output and execution
mode. Wait for explicit confirmation of the full run. Stop if declined.
Resume only within the confirmed scope.

Label the texts of a JSON-lines file (`id`, `text`) with a rubric. The CLI does all the work; you only run it and report.

1. Run this in the foreground, without changing directory, and wait for it to finish:

   ```
   PYTHONPATH="$ROOT" python3 -m text_judge predict ARGS
   ```



   It sends one text and one formulation per call, one after another, with a pause between calls, so it is slow on purpose. For long inputs add `--max-seconds 480` and run the same command again until it prints `complete:`. Re-running the same command resumes where it stopped.

2. Exit codes (all of 3, 4 and 5 are resumable: wait, then re-run the same command):
   - `0`: complete, or the `--max-calls` / `--max-seconds` budget was used up (look for `complete:` or `incomplete:`).
   - `2`: an error (bad input, configuration, or the engine is not installed). Show the `error:` line.
   - `3`: the host kept refusing (rate limit); try again later.
   - `4`: too many calls failed in a row; check the host CLI, then re-run.
   - `5`: a configured call limit was reached; see `usage`, or wait for the window to free up.

3. For long inputs (thousands of texts, hours of calls), run it in the background instead: `PYTHONPATH="$ROOT" python3 -m text_judge start <the same predict arguments>` (without `--max-calls`, `--max-seconds` or `--keep-responses`). It returns at once with a job id, keeps going until the results are complete, and waits and resumes by itself after rate limits or call limits. Follow it with `$text-judge-status`. The `--max-seconds` loop above remains the alternative when a background job is not wanted.

4. Never label a text yourself in this conversation, and never read the input texts into it: only the CLI labels them. Report the final lines of its output (progress, `complete:`/`incomplete:`, `this run:`).

5. If the CLI says no model is configured, point the user to `$text-judge-init`.
