<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="quarto/logo/text-judge-logo-negative.svg">
    <img src="quarto/logo/text-judge-logo.svg" alt="text-judge" width="360">
  </picture>
</p>

# text-judge

A plugin for [Claude Code](https://claude.com/product/claude-code),
[GitHub Copilot CLI](https://docs.github.com/en/copilot/concepts/copilot-surfaces/copilot-cli),
[opencode](https://opencode.ai) and Codex CLI that classifies text from a rubric. The Python CLI supports four
classification engines — `claude`, `copilot`, `opencode` and `codex`.
Use [Codex CLI](https://ingeotec.github.io/text-judge/pages/install.html#codex) from a shell with `--engine codex --model ID`. *In development: Stage 1 (below) predicts with
a rubric and no training set; the other modes are planned.*

The classifier is a language model acting as a judge. The classes are described
in a rubric, the rubric is written as a prompt in several formulations, each
text is labelled by a majority vote among them, and the proportion of texts on
which the formulations agree is reported as the measure of reliability.

Website: https://ingeotec.github.io/text-judge/ — the same documentation organised in pages: install, how it works, labelling your own data, the engines, configuration, the command line and privacy.

Three modes are planned:

1. **Without a training set.** The rubric comes from the description of the
   classes.
2. **With a training set.** The prompt is optimised against the training set:
   a capable model reads the errors of the small one and rewrites the rubric.
3. **With StackBoW.** A [StackBoW](https://github.com/INGEOTEC/EvoMSA)
   classifier trained on the training set labels every text first, and the
   language model refines its output.

## Install

### Claude Code

```
/plugin marketplace add INGEOTEC/plugins
/plugin install text-judge@ingeotec
```

### Copilot CLI

```
copilot plugin marketplace add INGEOTEC/plugins
copilot plugin install text-judge@ingeotec
```

Or, from a clone:

```
git clone https://github.com/INGEOTEC/text-judge
copilot --plugin-dir ./text-judge
```

### opencode

```
opencode plugin add git+https://github.com/INGEOTEC/text-judge
```

opencode unpacks the repository and the plugin (`opencode/index.js`, plain
JavaScript with no dependencies) registers the same commands, rendered from
`commands/*.md` and spelled with a `/`: `/text-judge/init`, `/text-judge/label`
and so on. Open a new session after installing. `python3` must be on the `PATH`
of the opencode server. Nothing is published to npm.

As plain files, without the plugin system, from a clone:

```
git clone https://github.com/INGEOTEC/text-judge
cd text-judge
python3 scripts/install_opencode.py
```

This writes the same commands to `~/.config/opencode/commands/text-judge/`;
`python3 scripts/install_opencode.py --uninstall` removes them. Do not combine
the two routes: while that directory exists the plugin registers none of its own,
so uninstall the files first.

### Codex CLI

Codex CLI can host guided skills or label texts through the Python CLI.
On macOS or Linux, this example uses Bash, Node.js with npm,
Git and Python 3. For other installation options see the
[official Codex CLI guide](https://learn.chatgpt.com/docs/codex/cli).

```bash
npm install -g @openai/codex
command -v codex
codex --version
```

If the shell cannot find `codex`, add npm's global binary directory to
`PATH`. Run `codex login` and follow the sign-in prompts, then
[check authentication](https://learn.chatgpt.com/docs/developer-commands?surface=cli)
with `codex login status`.

```bash
git clone https://github.com/INGEOTEC/text-judge
cd text-judge
```

**Local skills.** From the clone, link the six skill directories into
your personal skills directory. Keep the clone in place.

```bash
mkdir -p "$HOME/.agents/skills"
for skill in "$PWD"/codex/skills/text-judge-*; do
  ln -s "$skill" "$HOME/.agents/skills/"
done
```

**Checking the installation.** A temporary local catalog was tested with
Codex CLI 0.180.0 and text-judge 0.1.0. In a fresh session, try
`$text-judge-status` before configuring the project. If the skill is listed
but file reads are denied, check the session's access to the installed
directory. Nested macOS sandboxes can block shell commands even when discovery
works. Run from a terminal with access to the clone and project. After setup,
verify both `engine` and `models.codex` in `.text-judge.json` when using Codex
for classification. Use the same home and state directories for job status
as for launch.

**Marketplace alternative.** Only after the maintainer lists text-judge
in the INGEOTEC Codex marketplace, you can install the plugin instead:

```bash
codex plugin marketplace add INGEOTEC/plugins
codex plugin add text-judge@ingeotec
```

Start a fresh Codex CLI session in your data project. Run
`$text-judge-init --project` to choose the classification engine and model.
Hosting the skills in Codex leaves that choice independent. Use
`$text-judge-label "my data.csv"` for the guided workflow and
`$text-judge-status` to check progress. For individual steps, use
`$text-judge-define`, `$text-judge-pilot` and `$text-judge-classify`.
The guided workflow asks you to approve the rubric and confirm the full run.

**Shell setup.** To select Codex as the classification engine from the clone,
continue with the following checks.

```bash
python3 -m text_judge config engines
python3 -m text_judge config models codex
```

`config engines` checks for the executable only. A successful lookup
does not confirm sign-in. Choose an explicit model ID your account can
use. If discovery fails or the list is empty, enter a known ID manually.

```bash
read -r -p "Codex model ID: " MODEL
python3 -m text_judge config set --project engine codex
python3 -m text_judge config set --project models.codex "$MODEL"
```

Try the [two-text Delitos pilot](https://ingeotec.github.io/text-judge/pages/delitos.html#codex-run).

## Stage 1: predict

Stage 1 carries a judge procedure that ran on a GPU with open-weight models to
the host CLIs. It only predicts: no training set, no fitting.

**What it does.**

- One **rubric** is written as a prompt in **three formulations**
  (`examples/delitos/rubric.json`). They ask exactly the same thing and only
  the **order** changes: formulation 2 reverses the two criteria items, and
  formulation 3 also reverses the two options of the output-format line.
- Each text is judged **once per formulation**. The label is read from a fixed
  output line (`Veredicto: delito` / `Veredicto: no_delito`) by a tolerant
  regular expression. Whatever cannot be read is `unk`; it is counted, never
  dropped.
- A **majority vote** over the three labels gives the prediction (`unk` counts
  as the negative class).
- **Consistency** is the proportion of texts whose three labels agree. It
  measures **stability, not accuracy**: it needs no gold labels, but a judge
  can be consistently wrong.

**Why one text per call.** Changing only the order of the items in a prompt
changes what a model understands. Putting several texts in one call would
change the context of each of them, so every call carries exactly one text and
one formulation, and the calls are sequential, never parallel. The judge sees
nothing but the prompt: with Claude Code, no project `CLAUDE.md`, no tools, no
hooks and no MCP servers.

### Configuration

Choosing which host and model do the labelling is the most important setting.
Run `/text-judge:init` in Claude Code (in opencode, `/text-judge/init`): it asks
for the engine, the model, the pause between calls and the call limits, and
writes them with the CLI. From a shell:

```bash
python3 -m text_judge config show            # every setting and where it comes from
python3 -m text_judge config engines         # engines and whether they are installed
python3 -m text_judge config models claude   # model ids of an engine
python3 -m text_judge config set models.claude sonnet
python3 -m text_judge config set --project pause 5
```

Settings come from the built-in defaults, the **global** file
(`~/.config/text-judge/config.json`), the **project** file (`.text-judge.json`,
found from the current directory upwards) and command-line flags
(`--engine`, `--model`, `--pause`); each one overrides the previous. An
explicit `null` in the project file lifts a global limit.

### Consumption and limits

Every call is recorded in a **user-wide ledger**
(`~/.local/state/text-judge/usage.jsonl`), shared by every project and session
of text-judge on the machine. It holds counts and token/cost figures, never a
text, a prompt or a path.

```bash
python3 -m text_judge usage --engine claude
python3 -m text_judge config set limits.claude.calls_per_5h 100
python3 -m text_judge config set limits.claude.calls_per_day 400
```

When a configured limit is reached, `predict` stops **before** the call that
would exceed it and exits with code 5. **The figures are approximate**: they
count only text-judge's own calls on this machine, while interactive work,
other tools and other machines spend from the same host account and are not
counted, so the real consumption is higher. Limits count calls, not tokens.

### Being gentle with the host

`predict` is slow on purpose: it pauses between calls (2 s by default), backs
off 30/60/120/240 s when the host refuses, and stops instead of waiting for
hours. It is **resumable**: re-run the same command and only the missing pairs
are done. Exit codes:

| code | meaning |
|---|---|
| 0 | complete, or the `--max-calls` / `--max-seconds` budget was used up |
| 2 | error: bad input, configuration, or the engine is not installed |
| 3 | the host kept refusing (rate limit); resumable |
| 4 | too many calls failed in a row; resumable |
| 5 | a configured call limit was reached; resumable |

For long inputs use slices, for example `--max-seconds 480`, and repeat the
same command until it prints `complete:`.

### Privacy

Every text is sent to the model provider behind the engine you chose; `predict`
says so on the first run of a results file. The results file stores **labels
only** (no text, no response). `--keep-responses FILE` is an explicit opt-in
that also saves the raw replies, for debugging. The full statement, with what
is stored where and a paragraph for an ethics committee, is in
[docs/privacy.md](docs/privacy.md); `privacy` prints it with the real paths of
your computer.

### Example: the Delitos test set

The public Delitos corpus (360 Spanish social-media posts, labelled as
reporting a crime or not) is the test bed. The published reference ran the same
three prompts with Qwen3.5 0.8B, 2B and 4B on a GPU.

```bash
python3 -m text_judge fetch-delitos
python3 -m text_judge predict --dataset delitos --rubric examples/delitos/rubric.json \
    --engine claude --model haiku --max-seconds 480 --out runs/delitos-haiku.jsonl
python3 -m text_judge report runs/delitos-haiku.jsonl \
    --rubric examples/delitos/rubric.json --dataset delitos --reference-delitos
```

That is 1,080 calls (360 texts x 3 formulations), roughly two to three and a
half hours with `haiku`; repeat the `predict` command until it prints
`complete: 1080/1080 pairs`. The numbers of such a run are in
[docs/replication/delitos-claude-haiku.md](docs/replication/delitos-claude-haiku.md).

On 360 Delitos texts, `gpt-6-luna` agreed across all three formulations on
340 texts (0.9444 consistency, 95% CI 0.9194–0.9667). The majority vote
scored 0.8814 macro-recall and 0.8472 macro-F1 with no unknown labels.
[Compare the Codex, Haiku and Qwen runs](docs/replication/delitos-codex-luna.md).

To label your own texts, give `predict --input FILE` a CSV, TSV or Excel file
(with `--text-column`; see Stage 2 below) or a JSON-lines file with `id` and
`text` (and `gold`, optionally, for `report --gold FILE`), and your own rubric
file; in Claude Code, `/text-judge:classify` runs `predict` for you, and
`/text-judge:label FILE` guides the whole job (Stage 2 below).

### Copilot CLI

`--engine copilot` labels with [GitHub Copilot CLI](https://docs.github.com/en/copilot/concepts/copilot-surfaces/copilot-cli)
(`copilot -p`). The default model is `claude-haiku-5.5`; `config models copilot`
lists the ids that `copilot help config` accepts, and `config set models.copilot
<id>` or `--model` changes it. `/text-judge:init` can choose Copilot and its
model: in Copilot CLI the question tool is `ask_user`, and because Copilot does
not expand `${CLAUDE_PLUGIN_ROOT}` in commands, the commands fall back to the
plugin directory (the one that contains `text_judge/__main__.py`).

```bash
python3 -m text_judge predict --dataset delitos --rubric examples/delitos/rubric.json \
    --engine copilot --max-seconds 480 --out runs/delitos-copilot.jsonl
```

**What a call costs.** The judge runs in an empty directory, without custom
instructions, built-in MCP servers or tools (`--available-tools ""` leaves no
tool definition in the request; a bare `--available-tools` left 25 tools and
about 15,000 tokens). Copilot reports every call as one premium request, but
this account is billed in **AI credits**: with `claude-haiku-5.5` and no tools a
call spends about 0.04 credits (about 4,400 input tokens), so a full Delitos
run of 1,080 calls is about 42 credits of the monthly allowance.

**Where the cost of a run is saved.** `predict --engine copilot` reads the
account balance (`gh api /copilot_internal/user`, an undocumented endpoint; if it
cannot be read the run goes on) before and after every invocation, whatever its
exit code, and appends a line to `<out>.cost.jsonl`, next to the results. Read it with:

```bash
python3 -m text_judge copilot-cost runs/delitos-copilot.jsonl            # the cost file
python3 -m text_judge copilot-cost runs/delitos-copilot.jsonl --refresh  # read the balance now
```

It prints one row per invocation and the cost of the whole run, the **last
balance minus the first**, so a resumed run adds up, and so does a balance that
updates late: run it again with `--refresh` a few minutes after the run. The
unit is AI credits. `credits_used` is the endpoint's whole-credit figure (it
only moves when a full credit is crossed), so for short runs read the line
`balance (quota_remaining) dropped by`, which has a resolution of 0.1 credits.
The figure is **exact only while nothing else uses this Copilot account**; the
per-call credits in `usage` are Copilot's own estimate.

### Classifying with Codex

Follow the [Codex CLI setup](https://ingeotec.github.io/text-judge/pages/install.html#codex) first.

```bash
read -r -p "Codex model ID: " MODEL
python3 -m text_judge predict --dataset delitos --limit 2 \
    --rubric examples/delitos/rubric.json --engine codex --model "$MODEL" \
    --out runs/delitos-codex-pilot.jsonl
python3 -m text_judge usage --engine codex
```

Each text and formulation goes through stdin to a fresh ephemeral turn.
Reported token counts appear in the ledger. Cost stays unknown and
`limits.codex.calls_per_5h` and `limits.codex.calls_per_day` count only local
text-judge calls. See the [full Delitos procedure](https://ingeotec.github.io/text-judge/pages/delitos.html#codex-run).

### opencode

`--engine opencode` labels with [opencode](https://opencode.ai). It has **no
default model**: which ones exist depends on the providers you have connected.
List them with `opencode models` and choose one with `/text-judge/init`, with
`config set models.opencode <provider/model>`, or per run with `--model`
(`provider/model#variant` is passed to opencode unchanged). The model is checked
against `opencode models` before the first call, so a typo fails once, not
1,080 times.

- A **local Ollama model** (for example `ollama/qwen3:4b-instruct`) is free and
  closest to the original open-weight setting.
- With the `claude-agent` provider the calls spend your Claude plan.

```bash
python3 -m text_judge predict --dataset delitos --rubric examples/delitos/rubric.json \
    --engine opencode --model ollama/qwen3:4b-instruct --timeout 300 \
    --max-seconds 480 --out runs/delitos-opencode.jsonl
```

The judge runs as `opencode run --standalone --agent judge`, with a `judge`
agent that has no tools and denies every permission, passed in
`OPENCODE_CONFIG_CONTENT`. opencode's default agent sends about 4,900 tokens of
its own system prompt and tool definitions, and a custom agent is only seen by a
private server, which is what `--standalone` starts. Every call therefore starts
its own server (about 10 s per call with a local model, and the first one can take
a minute), hence `--timeout 300`. opencode exits 0 on provider
errors, so text-judge reads the events, not the exit code.

To get the commands as `/text-judge/init` and `/text-judge/classify`, install the
opencode plugin with `opencode plugin add git+https://github.com/INGEOTEC/text-judge`,
or, from a clone, render them as plain files into opencode's commands directory
(it writes `~/.config/opencode/commands/text-judge/`); do not use both:

```bash
python3 scripts/install_opencode.py             # install
python3 scripts/install_opencode.py --uninstall # remove
```

### Data

The corpus and the reference labels come from the public release `datos-v1` of
[INGEOTEC/AprendizajeComputacional](https://github.com/INGEOTEC/AprendizajeComputacional).
They are downloaded once into `~/.cache/text-judge` (or `$TEXT_JUDGE_CACHE`),
outside this repository, and are never committed; neither are results files.

## Stage 2: label your own data

Stage 2 takes a researcher's own table (CSV, TSV or Excel) and a codebook in
prose to a labelled table, without chaining commands by hand. In the host
(`/text-judge:label` in Claude Code and Copilot CLI, `/text-judge/label` in
opencode) the whole path is one command.

**A walkthrough.** You have `encuesta.csv`: 5,000 open answers of a survey and
a codebook with four categories.

1. Run `/text-judge:label encuesta.csv`. It looks at the columns (never at the
   contents) and asks which one holds the texts and which one the ids.
2. It turns your codebook into a rubric: you paste the task and the categories
   with your own wording, it writes `codebook.json`, and `define` produces
   three formulations that differ only in the order of the criteria. You
   approve the first one.
3. It runs a **pilot**: 25 texts labelled with the reason for every label. You
   read the table and either continue or adjust the codebook.
4. It **estimates** the calls, time, tokens and cost from the pilot, and asks
   before starting.
5. It starts the full run **in the background**: you can close the
   conversation. `/text-judge:status` shows the progress, and the job waits and
   resumes by itself after rate limits and call limits.
6. Run `/text-judge:label encuesta.csv` again when it has finished: you get
   `encuesta-labelled.csv` (your table plus the `tj_` columns), the review queue
   (the texts where the three versions of the instruction disagreed, most split
   first) and a summary of the labels and the consistency.
7. Optionally, validate: a blind sample for you to code by hand, or the human
   codes you already have in a column, and then Cohen's kappa and
   Krippendorff's alpha with their intervals. The pilot texts are always left
   out, because they helped tune the rubric.

**The subcommands** (`python3 -m text_judge <name> --help`):

| subcommand | what it does |
|---|---|
| `columns FILE` | rows, per-column statistics (no contents), the suggested text column and the sheets |
| `define SPEC --out RUBRIC` | a codebook spec to a rubric with k formulations |
| `show-rubric RUBRIC` | print a formulation of a rubric |
| `pilot --input F --rubric R` | label about 25 texts with explanations and print them |
| `estimate --input F --rubric R --pilot-dir D` | calls, time, tokens and cost of the full run |
| `start` / `status [JOB]` / `stop JOB` | run `predict` in the background, follow it, stop it |
| `export RESULTS --input F --rubric R --out CSV` | your table plus the `tj_` columns |
| `review RESULTS --input F --rubric R --out CSV` | the texts where the formulations disagree, most split first |
| `report RESULTS --rubric R` | label proportions, unk rate and consistency |
| `sample RESULTS ...` | a blind stratified sample to code by hand |
| `agreement RESULTS --rubric R --human F` | kappa and alpha against human codes, with bootstrap intervals |
| `privacy` | where the texts go and what is stored, with the real paths |

**The workspace.** Everything about one dataset goes next to the input file, in
`<input stem>-text-judge/`:

| file | what it is |
|---|---|
| `codebook.json`, `rubric.json` | your codebook and the rubric made from it |
| `pilot/` | the pilot's results, table and summary |
| `results.jsonl` | the labels of the full run (no texts) |
| `<stem>-labelled.csv` | your table with the `tj_` columns |
| `<stem>-review.csv` | the review queue |
| `validation.csv` | the blind sample to code by hand |

The labelled, review, sample and pilot files contain your texts: keep them like
the original data. text-judge does not anonymise. What is sent where and what is
stored is in [docs/privacy.md](docs/privacy.md), including a paragraph for an
ethics committee; `privacy` prints it with your own paths.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for how to run the tests, try a checkout
and make a release, and [CHANGELOG.md](CHANGELOG.md) for the history.

## License

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
