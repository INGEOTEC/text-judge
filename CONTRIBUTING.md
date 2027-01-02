# Contributing to text-judge

Bug reports, ideas and pull requests are all welcome. A few things that will
make yours easy to merge.

## Ground rules

- **Standard library only.** text-judge needs `python3` and the command-line
  tool of the host that labels (`claude`, `copilot`, `opencode` or `codex`), and nothing
  to install: even Excel files are read with the standard library. The renderer
  (`scripts/opencode_commands.py`) and the installer
  (`scripts/install_opencode.py`) use the standard library only, and
  `opencode/index.js` is plain JavaScript with no dependency, no TypeScript, no
  build step and nothing published to npm. The only dependency of the tests is
  `pytest`. A pull request that adds a dependency needs a very good reason.
- **The commands are thin prompts; every decision lives in the tested CLI.** The
  files in `commands/` run `python3 -m text_judge ...` and say what to do with its
  output. Whatever decides something (how a verdict is read, what counts as
  agreement, when a run stops) belongs in `text_judge/`, with a test, not in a
  prompt.
- **The tests never call a real host CLI, and need no network.** They use the
  `fake_cli` fixture of `tests/conftest.py`, which puts fake `claude`, `copilot`
  `opencode` and `codex` executables first on `PATH`, and the download of the Delitos
  corpus is replaced in the tests that touch it. `conftest.py` also points the
  cache, configuration and state directories at a temporary directory, so no test
  reads or writes the user's own files.
- **One text per call, sequential, never parallel.** This is a property of the
  method, not something to optimise: putting several texts in one call, or
  running calls in parallel, changes what the model sees. See the website's
  [How it works](https://ingeotec.github.io/text-judge/pages/how-it-works.html).
- **Nothing stores a text unless the user asks for it.** The results file, the
  ledger, the jobs and the cache hold labels, ids, counts and figures. A change
  that writes a text, a prompt or a reply somewhere new must update
  `docs/privacy.md` (and the privacy page of the site) in the same pull request.
- **English everywhere**: code, comments, docstrings, command files, commit
  messages.

Give each engine a level-two Install section and a home table row linking
to it. For Codex CLI, show both skills and Python examples.
Check the rendered Install table of contents as well as the source headings. Exercise discovery and inference
with `fake_codex` and keep process-group tests in disposable sessions.
Check the Delitos shell examples against the CLI parser without downloading
data or calling a model. Keep historical measurements separate from examples.

## Running the tests

```bash
python3 -m pytest -q && claude plugin validate .
```

The suite needs `node` on `PATH` (Node.js 18 or newer; CI runs 22): the tests of
the opencode plugin run `opencode/index.js` under it. Without it those tests
fail by design with a message saying so; they are never skipped.

`claude plugin validate .` needs the Claude Code CLI, so it is part of the local
command and not of CI. CI (`.github/workflows/ci.yml`) has two jobs: `tests`
runs the suite on Python 3.10 and 3.13 with Node.js 22, and `manifests` checks
that the JSON in `.claude-plugin/` and `package.json` parses, that every file in
`commands/` has front matter with a `description:`, that
`.claude-plugin/plugin.json`, `.codex-plugin/plugin.json`, `package.json` and `text_judge/__init__.py` carry
the same version, and that the version has a section in `CHANGELOG.md`.

Edit `commands/*.md` for all hosts. Run `python3 scripts/codex_skills.py`,
commit the generated `codex/skills/text-judge-*/SKILL.md` files with the source,
then run `python3 scripts/codex_skills.py --check`. Keep both plugin manifests
in sync. Follow the local installation in README to try `$text-judge-init`.
The marketplace maintainer lists the repository root from
`https://github.com/INGEOTEC/text-judge.git` separately.

A single file or test, for a debugger:

```bash
python3 -m pytest tests/test_runner.py
python3 -m pytest -k review
```

Add a test for every change. The files in `tests/` are named after what they
cover:

- the method: `test_parse.py` (reading the verdict), `test_rubric.py`,
  `test_codebook.py` (codebook to rubric), `test_runner.py` (one text per call,
  resuming, back-off), `test_report.py`, `test_agreement.py`;
- the host engines: `test_engines_base.py`, `test_claude_engine.py`,
  `test_copilot_engine.py`, `test_copilot_cost.py`, `test_opencode_engine.py`,
  `test_codex_engine.py`;
- your own data: `test_table.py`, `test_xlsx.py`, `test_export.py`,
  `test_pilot.py`, `test_estimate.py`, `test_jobs.py`, `test_data.py`;
- configuration, limits and privacy: `test_config.py`, `test_usage.py`,
  `test_privacy.py`;
- the command line and the plugin files: `test_cli.py`, `test_commands.py`,
  `test_install_opencode.py`, `test_opencode_commands.py` (the rendering for
  opencode) and `test_opencode_plugin.py` (`opencode/index.js`, run under node
  with a fake context);
- the logo, the website and the release tooling: `test_logo.py`,
  `test_website.py`, `test_release.py`.

## Trying a checkout

Load your checkout as the plugin for one session, with nothing installed:

```bash
claude --plugin-dir /path/to/text-judge
copilot --plugin-dir /path/to/text-judge
```

An edit is picked up at the next start, with no reinstall and no version bump. If
text-judge is also installed from the catalog, both copies are loaded: disable
the installed one while you test (`/plugin disable text-judge@ingeotec`, and
`/plugin enable text-judge@ingeotec` afterwards). The opencode plugin is
exercised by the tests, which run `opencode/index.js` under `node` with a fake
context; nothing in the suite starts a real opencode. To try a checkout as plain
files, run `python3 scripts/install_opencode.py` from it, which writes
`~/.config/opencode/commands/text-judge/` (and `--uninstall` removes it before
you install the plugin: the two routes do not go together). The bare CLI runs
from a checkout with `python3 -m text_judge --help`.

## The website

The site at https://ingeotec.github.io/text-judge/ lives in `quarto/` (pages in
`quarto/index.qmd` and `quarto/pages/`, the navbar in `quarto/_quarto.yml`, the
logo in `quarto/logo/`) and is published by `.github/workflows/website.yml`. To
build or preview it locally you need [Quarto](https://quarto.org); nothing else,
no page runs code:

```bash
quarto render quarto     # writes quarto/_site/, which is not tracked
quarto preview quarto
```

The site is the complete documentation: a user must find everything on it and
never be sent to the README. The README keeps the same content, since it is what
GitHub shows, so a change to a command, a subcommand, a setting, an install
line, `docs/privacy.md` or the Delitos replication in `docs/replication/` has to
be made in both places, and the two must say the same (the site may be organised
differently, never say something different). Give a heading an explicit `{#id}`
when other pages link to it.

`tests/test_website.py` checks, without Quarto, that the links between pages and
their anchors resolve, that no page points at the README, that the install lines
are the README's, that every command in `commands/` and every subcommand of the
CLI is on the Command line page, that every exit code is documented, that the
home page and the README name the four plugin hosts with their links,
that all four classification engines are documented and that the
opencode spelling (`/text-judge/<name>`) is on the home page and the Command
line page, that the Privacy page carries every section heading of
`docs/privacy.md` and the full text of two of its sections, that the Delitos page
carries every heading and table row of the replication document, that nothing is
fetched from a third party, and that the workflow builds on pull requests and
deploys only from `main`. It does not check the wording. Name the hosts as the
rest of the documentation does: "Claude Code", "GitHub Copilot CLI" and
lower-case "opencode".

GitHub Pages is enabled once, by a maintainer:

```bash
gh api -X POST repos/INGEOTEC/text-judge/pages -f build_type=workflow
gh repo edit INGEOTEC/text-judge --homepage https://ingeotec.github.io/text-judge/
```

Until then the workflow's `deploy` job fails on `main`; the `build` job still
passes.

## Changing a command file

The files in `commands/` are prompts, and they are the only instructions a
session gets. Two habits pay off there:

- Say *why*, not just what. A rule that exists because something went wrong
  needs its reason next to it, or a later editor will remove it.
- Start the file with front matter that has a `description:`, and run the CLI as
  `PYTHONPATH="${CLAUDE_PLUGIN_ROOT}" python3 -m text_judge <subcommand> ...`.
  `tests/test_commands.py` checks that every `CLI <subcommand>` a command file
  names is a subcommand the CLI registers. Copilot CLI
  does not expand `${CLAUDE_PLUGIN_ROOT}`, so each command carries the sentence
  that tells the agent to use the plugin directory instead (the one that contains
  `text_judge/__main__.py`).

opencode reads no Claude Code plugin either, so its commands are rendered from
`commands/*.md`, by one function, `render()` in `scripts/install_opencode.py`. The
opencode plugin (`opencode/index.js`, through `scripts/opencode_commands.py`) and
the plain files that `python3 scripts/install_opencode.py` writes to
`~/.config/opencode/commands/text-judge/` both go through it, so the two routes
give the same command text and the opencode copies are never forked or edited by
hand. With the plain files, users must run the installer again after updating to
get a changed command. `tests/test_install_opencode.py`,
`tests/test_opencode_commands.py` and `tests/test_opencode_plugin.py` pin what the
rendering produces and what the plugin registers. A new command file also needs
an entry on the site's Command line page (`tests/test_website.py` checks it).

## Releasing

1. In the pull request, add a `## [X.Y.Z] - YYYY-MM-DD` section to
   `CHANGELOG.md` and bump the version in the four places it lives:
   `.claude-plugin/plugin.json`, `.codex-plugin/plugin.json`, `package.json` (the opencode plugin's package)
   **and** `__version__` in `text_judge/__init__.py` (a plain literal). CI checks
   that the four agree and that the version has a changelog section: otherwise
   the `manifests` job fails.
2. Merge. The `Release` workflow (`.github/workflows/release.yml`) tags `vX.Y.Z`
   on the merge commit and publishes the GitHub release, titled
   `text-judge X.Y.Z`, with that changelog section as its notes. Nothing is done
   by hand.
3. If a version ever ends up without a release (the workflow failed, or it
   predates the workflow), go to Actions → Release → Run workflow and tick
   "backfill": every version of `main` that has no tag is tagged on the commit
   where it first appeared, each with its changelog section. (0.0.1, the initial
   skeleton, was never released and is skipped.)

When the plugin's `description` in `.claude-plugin/plugin.json` changes, change
the `description` of the `text-judge` entry in the catalog repository,
[INGEOTEC/plugins](https://github.com/INGEOTEC/plugins), with a pull request
there (nothing here checks that one).

A change that only touches documentation, the website, tests or other files that
are not the plugin does not need a release: leave the version alone and put the
entry under `## [Unreleased]`. Merging it publishes nothing, since the workflow
acts only on a version that has no tag.

The tool behind the workflow is `.github/scripts/release.py`. `notes`,
`manifests`, `versions`, `pending` and `publish --dry-run` only read, and are safe
to run in a checkout; `publish` without `--dry-run` creates tags and releases for
real.

### The first merge

When the pull request that added this file is merged, the Release workflow runs
for the first time. It finds 0.1.0 without a tag and publishes `v0.1.0` on the
merge commit that brought 0.1.0 to `main`, which is `90fc0b5`, with the `[0.1.0]`
section of the changelog as its notes. This is expected: it is the first release
of text-judge, and it is made by the workflow, not by hand.

## Live Codex CLI check (manual, outside CI)

Use synthetic data and a separate allowance for host turns. Check `codex
--version`, `codex exec --help`, `codex plugin marketplace add --help` and
the manifest version. Create a private temporary directory with a fresh
`HOME`, `CODEX_HOME`, XDG config and cache, and a project with spaces in its
path. Keep state under that home across every process. Use existing authorized
authentication without copying secrets (a temporary link to the existing
auth file with the original protected from writes worked here). Check
`codex login status`. Stop on authentication failure or missing target model.

Extract `git archive HEAD` into `catalog/text-judge`. In the temporary
`catalog/.agents/plugins/marketplace.json` use this local entry:

```json
{
  "name": "ingeotec",
  "interface": {"displayName": "INGEOTEC"},
  "plugins": [{
    "name": "text-judge",
    "source": {"source": "local", "path": "./text-judge"},
    "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
    "category": "Developer Tools"
  }]
}
```

Run `codex plugin marketplace add /absolute/path/to/catalog` and
`codex plugin add text-judge@ingeotec` inside that environment. Compare the
reported installation recursively with the archive. Keep the public catalog
untouched. Start a fresh session and use `codex exec resume` for user replies.

Before any inference, put a counting wrapper named `codex` first on PATH
for every text-judge process, including detached jobs. Invoke the host by
absolute path. Pass discovery through. For each classification exec, require
`--model gpt-6-luna`, exclusively lock a shared counter file, reject dispatch
after one hour or 30 attempts, append and flush a reservation before unlocking,
then exec the real binary. Never refund retries, refusals or cancellations.
Record only counts, timings and process IDs. Check outputs and job logs for
synthetic markers, excluding intentional pilot and labelled exports. Stop any
remaining test jobs, verify child exit, unlink authentication and remove the
temporary tree even on failure.

### Observed on 2027-01-01

Codex CLI 0.180.0 installed text-judge 0.1.0 from revision `6ff7a66` with
an identical file tree. Three fresh sessions and nine resumed turns completed
in about eight minutes. Two additional CLI argument errors started no turns.
All six skills were discovered and exercised. Nested macOS Seatbelt denied
shell reads (exit 71). For the workflow turns a disposable local MCP server
exposed just installed skill reads with root verification, synthetic spec
writing and installed Python CLI calls in the project. This verified real
host interactions and engine calls. Direct nested shell execution remained
unavailable. No MCP server is required by the plugin.

- Status preserved the initial Claude setting. Init listed models and saved
  Codex locally. A follow-up turn was needed to persist the model selection.
  Check both settings before leaving init.
- Define produced one formulation for two categories. After approval the
  one-row pilot succeeded. Classify requested missing inputs. Declining left
  the counter and output untouched. Explicit approval produced two correct
  labels. Guided label used a prepared workspace spec, waited for rubric
  approval, ran a two-row pilot and estimated before separate confirmation.
  A fresh session delivered two correct labels and an empty review queue.
- A separate three-row job with a 12-second pause progressed after launcher
  exit. Status showed 1/3 during call two. Stop terminated the active child.
  Restarting with identical arguments preserved the first pair and finished
  with three unique correct pairs. The synthetic marker was absent from
  results, job state, logs and usage.
- The guard counted 11 attempts including one cancellation. Usage recorded
  10 successes, 77,293 input and 237 output tokens, cost unknown. Requested
  model and stored model ID were `gpt-6-luna`. The engine falls back to the
  requested ID when events omit it, so the stored ID alone cannot independently
  confirm provider routing. Test resources were removed.
