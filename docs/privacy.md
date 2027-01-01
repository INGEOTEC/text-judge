# Privacy: where your texts go and what is stored

This document is for researchers who must explain to an ethics committee what
happens to their data. `python3 -m text_judge privacy` (or `CLI privacy` in a
plugin command) prints a short version of it with the real paths of your
computer. Everything below is what the code of text-judge shows. Where
something depends on the host CLI (Claude Code, Copilot CLI, opencode, Codex CLI), this
document says so instead of guessing.

## In one paragraph

text-judge sends each text, one text per call, to the small model of the coding
agent you already use (`claude`, `copilot`, `opencode` or `codex`), through that agent's
own command line and under your own account. It sends nothing anywhere else.
Its own files hold labels, ids, counts, timings and token figures, never your
texts and never the model's full replies (unless you ask for them with
`--keep-responses`). The files it writes at your request (`export`, `review`,
`sample`, `pilot`) do contain your texts and must be treated like the original
data. text-judge does **not** anonymise anything: anonymise first.

## Where the texts go

Every call sends one text and one formulation of the rubric. Calls run one after
another, never in parallel. In every engine the host CLI runs in an empty
temporary directory (deleted after the call). Claude, Copilot and opencode
receive prompts as command arguments. Codex receives UTF-8 on standard input.
It uses the CLI's existing authentication. Model suggestions come from
`codex app-server` without submitting any texts. Ephemeral mode prevents
saved session files but cannot guarantee deletion of CLI logs or provider data.
text-judge discards Codex diagnostics and keeps only generic failure messages.

| Engine | What runs | Where the text is sent | text-judge controls | The host controls |
|---|---|---|---|---|
| `codex` | `codex exec --json --ephemeral --sandbox read-only --web-search disabled … -` | The model provider behind Codex CLI under your account | Fresh turn, shell and apps disabled, no memory reads, subagents or user config | CLI logging and provider retention policies |
| `claude` | `claude -p <prompt> --output-format json --tools "" --no-session-persistence --strict-mcp-config --setting-sources "" --system-prompt ""` (`text_judge/engines/claude.py`) | The model provider behind Claude Code (Anthropic), under your account and its terms | The flags above: no tools, no MCP servers, no settings files, no saved session (`--no-session-persistence`), an empty system prompt | Anything Claude Code itself logs or retains, and the provider's retention policy |
| `copilot` | `copilot -p <prompt> --output-format json --no-custom-instructions --disable-builtin-mcps --no-ask-user --available-tools "" --usage-output-file <temporary file>` (`text_judge/engines/copilot.py`) | The model provider behind GitHub Copilot, under your account and its terms | No tools, no custom instructions, no built-in MCP servers, no questions to the user. It also reads your Copilot balance with `gh api /copilot_internal/user` before and after a run; no text is sent in that request | Anything Copilot CLI itself logs or retains, and the provider's retention policy |
| `opencode` | `opencode run --standalone --format json --agent judge --model <model> <prompt>`, with a `judge` agent that has every tool disabled and every permission denied (`text_judge/engines/opencode.py`) | The model provider you chose in opencode, under your account and its terms | `--standalone` (a private server), the deny-all `judge` agent, the empty directory | Anything opencode itself logs or retains, and the provider's retention policy |

text-judge does not know what each host keeps in its own logs or transcripts.
The documentation of the host and of the provider is the reference for that.
Whatever text reaches a provider is governed by the provider's terms, not by
text-judge.

## What text-judge stores on this computer

| File | Where (default, and the variable that moves it) | What it contains | Contains your texts? |
|---|---|---|---|
| Results file (`predict --out`) | The path you give | Per pair: id, formulation, label, engine, model, model id, rubric name, time. With `--explain`, the model's one-sentence explanation. | No. Explanations are a model's sentence about a text and may quote it, so read them before sharing. |
| Raw replies (`--keep-responses FILE`) | The path you give; opt-in, meant for debugging; background jobs refuse it | The full reply of every call | Possibly: replies can repeat the text |
| Account cost file (`<out>.cost.jsonl`, `copilot` only) | Next to the results file | Per invocation: time, engine, model, number of calls, credit figures | No |
| Usage ledger | `~/.local/state/text-judge/usage.jsonl`; moved by `TEXT_JUDGE_STATE_DIR` (else `XDG_STATE_HOME`) | Per call: `time`, `engine`, `model`, `model_id`, `ok`, `error` (only the kind: `rate_limited` or `engine_error`), `input_tokens`, `output_tokens`, `cost_usd`, `credits`, `pid` | No text, no prompt, no project path, no error message |
| Background jobs | `~/.local/state/text-judge/jobs/<job id>/`; moved by `TEXT_JUDGE_STATE_DIR` | `job.json` (the `predict` arguments, which hold file **paths** and not contents, plus the working directory and the output path), `state.json`, `log.txt` (progress lines: ids and counts) | No |
| User cache | `~/.cache/text-judge/`; moved by `TEXT_JUDGE_CACHE` | Only the public Delitos corpus and its reference, when you use them | Only the public corpus |
| Global configuration | `~/.config/text-judge/config.json`; moved by `TEXT_JUDGE_CONFIG_DIR` (else `XDG_CONFIG_HOME`) | Engine, models, pause and call limits | No |
| Project configuration | `.text-judge.json` in your project | The same keys | No |
| Pilot files | `pilot-<digest>.jsonl` (results, with explanations) and `pilot-<digest>.json` (timing and token summary) in the pilot's `--out-dir` | Ids, labels, explanations, figures | No (see the note on explanations above) |

## What is never stored by text-judge

- The prompts it sends.
- The full replies of the model, unless you pass `--keep-responses`.
- Error messages of the host CLIs (the ledger keeps only the kind of the error).
- Project paths in the usage ledger.
- Your texts, in any file of its own (results, ledger, jobs, cache, configuration).

## Files that contain your texts

These are written where you say, because you asked for them, and they **do**
contain texts:

- the `export` CSV (a copy of your table plus the `tj_` columns);
- the `review` CSV (the texts where the formulations disagree);
- the `sample` CSV (the validation sample, with a blank column for the human code);
- the `pilot` CSV;
- the `pilot` also prints up to 200 characters of each sampled text in the
  terminal. When it runs inside an agent conversation, those characters reach
  the conversation, and are subject to that host's own retention.

Keep them with the same care, location and retention as the original data, and
delete them when the project allows.

## Before you start: anonymise

text-judge does not anonymise texts, automatically or otherwise. Do it on a copy
before running it. Remove or replace:

- names of people, and of small organisations or places that identify someone;
- e-mail addresses, phone numbers, postal addresses, account and user names;
- identifiers such as national id numbers, passport or health numbers;
- rare details that could identify a person (an unusual job, a date and place
  together, a distinctive story).

Keep a pseudonymous id column (`--id-column`) so results can be joined back to
your original data, and run text-judge on the anonymised copy.

## Deleting everything

text-judge's own files are small, and these are the places to delete (using the
default paths; the variables above move them):

```
rm -r ~/.local/state/text-judge        # ledger and background jobs
rm -r ~/.cache/text-judge              # the public Delitos corpus
rm -r ~/.config/text-judge             # global configuration
rm .text-judge.json                    # project configuration
```

plus the results files, `--keep-responses` files and the `export`, `review`,
`sample` and `pilot` outputs you created, wherever you put them. Text already
sent to a model provider is governed by that provider's retention policy:
deleting local files does not delete it.

## A paragraph for your ethics committee

English:

> The texts were classified with `<model>` (`<n texts>` texts), accessed through
> the `<engine>` command-line agent, which sends each text, one per request, to
> `<provider>` under the researcher's own account and its terms of use. No other
> service receives the texts. The classification tool (text-judge) stores only
> identifiers, labels, counts and timings; it stores neither the texts nor the
> model's replies. The texts were anonymised before they were sent (names,
> contact details and identifiers removed), and the files that contain texts are
> kept on the researcher's institutional storage and deleted at the end of the
> project. Retention of the texts by `<provider>` is governed by its own policy.

Español:

> Los textos se clasificaron con `<model>` (`<n texts>` textos), a través del
> agente de línea de comandos `<engine>`, que envía cada texto, uno por
> solicitud, a `<provider>` con la cuenta personal de la persona investigadora y
> según sus condiciones de uso. Ningún otro servicio recibe los textos. La
> herramienta de clasificación (text-judge) solo guarda identificadores,
> etiquetas, conteos y tiempos; no guarda los textos ni las respuestas del
> modelo. Los textos se anonimizaron antes de enviarse (se eliminaron nombres,
> datos de contacto e identificadores), y los archivos que contienen textos se
> conservan en el almacenamiento institucional de la persona investigadora y se
> eliminan al terminar el proyecto. La conservación de los textos por parte de
> `<provider>` se rige por su propia política.
