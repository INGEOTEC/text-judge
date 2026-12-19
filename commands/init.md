---
description: Choose which host and model text-judge uses to label (pause and call limits with --advanced)
argument-hint: "[--project] [--advanced]"
---

Set up text-judge: which engine and model label the texts. The pause between calls and the call limits keep their defaults (2 s, no limits) unless `$ARGUMENTS` contains `--advanced`. Do not classify anything and do not call a model.

Every command below runs from the user's current directory (do not `cd`), so that the project file `.text-judge.json` is found. `CLI` stands for `PYTHONPATH="${CLAUDE_PLUGIN_ROOT}" python3 -m text_judge`. If `${CLAUDE_PLUGIN_ROOT}` is not expanded (Copilot CLI does not expand it in commands), use the plugin directory instead: the one that contains `text_judge/__main__.py`, for example under `~/.copilot/installed-plugins/`. Never edit the JSON files directly: write only through `CLI config set`.

1. Run `CLI config show --json` and `CLI config engines --json`. Note the current engine, models, pause and limits, and which engines have `installed: true`.

2. Round 1. Make one `AskUserQuestion` call (`ask_user` in Copilot CLI, `question` in opencode) with these questions:
   - **Where to save**: "Global (all projects)" (recommended) or "This project (`.text-judge.json`)". If `$ARGUMENTS` contains `--project`, skip this question and save in the project.
   - **Which engine labels**: only the engines with `installed: true`. Put the configured engine first and mark it as current.

3. Run `CLI config models <engine> --json` for the engine chosen.

4. Round 2. Make one `AskUserQuestion` call with one question:
   - **Model**: first the model configured for that engine (mark it as current), then the engine's `default_model` (recommended), then up to two more ids from the list. "Other" accepts any id typed.

   Only if `$ARGUMENTS` contains `--advanced`, make a third `AskUserQuestion` call with these questions:
   - **Pause between calls**: the current value, then 2 s (recommended), then 5 s.
   - **Call limits** for that engine: "No limits" (recommended when none is set), "100 per 5 h / 400 per day", "50 per 5 h / 200 per day". "Other" accepts `N/M`.

   Without `--advanced`, do not ask about the pause or the limits and do not write them: the defaults and any values already set stay as they are.

5. Save each answer with `CLI config set [--project] <key> <value>`, adding `--project` when saving in the project:
   - `engine <engine>`
   - `models.<engine> <model id>`
   - only with `--advanced`: `pause <seconds>`
   - only with `--advanced`: `limits.<engine>.calls_per_5h <n or null>` and `limits.<engine>.calls_per_day <n or null>`

   If a command fails, show its `error:` line and ask again for that answer only.

6. Run `CLI config show` and show the result. Say in one line: `Advanced settings (pause between calls, call limits): /text-judge:init --advanced`. If call limits are set, say that they are counted against text-judge's own calls only, and that `usage` reports them.
