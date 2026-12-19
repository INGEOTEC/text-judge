# Changelog

All notable changes to text-judge are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project
follows [semantic versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- **A logo** (issue #24): the symbol, three short lines and a check mark (three
  formulations, one verdict), and the full logo in light, dark and one-colour
  versions, in `quarto/logo/`, with the same palette as issue-pilot and
  bib-curator. The README opens with it.
- **A website** at https://ingeotec.github.io/text-judge/ (issue #25), built
  with Quarto from `quarto/`: install, how it works, labelling your own data, the
  engines, configuration and limits, the command line, the privacy statement and
  the Delitos replication. `.github/workflows/website.yml` builds it on pull
  requests and deploys it to GitHub Pages from `main`. The README has an
  `## Install` section and a link to the site.
- **`CONTRIBUTING.md`, this changelog, a CI workflow and a release workflow**
  (issue #26). CI runs the test suite on two Python versions and checks that the
  manifests and the changelog agree on the version. After a merge to `main`, the
  release workflow tags every version that has no tag and publishes its GitHub
  release with its section of this file as the notes.

- **An opencode plugin** (`opencode/index.js`, with `package.json`): install it
  with `opencode plugin add git+https://github.com/INGEOTEC/text-judge`, in any
  terminal and without a clone. It registers the same commands as the other
  hosts, from `commands/*.md`, as `/text-judge/<name>`. The plain-files route,
  `python3 scripts/install_opencode.py`, stays, and both go through the same
  rendering (`scripts/opencode_commands.py`); the plugin registers nothing while
  the plain files are installed. The README and the website document both.

### Fixed

- `text_judge.__version__` said 0.0.1 while the plugin was at 0.1.0. `plugin.json`,
  `package.json` and `__init__.py` now all carry 0.1.0, and CI checks that they
  agree.

## [0.1.0] - 2026-12-19

### Added

- **Stage 1: `predict`, a rubric judged in three formulations** (issues #1 to
  #7). A rubric is a prompt in three formulations that ask the same thing in a
  different order. `predict` labels every text with every formulation, one text
  and one formulation per call, sequentially, and reads the verdict from a fixed
  output line (what cannot be read is `unk`, counted and never dropped). The
  label is the majority vote, and the consistency, the share of texts whose
  labels agree, is the measure of reliability. `report` prints label proportions,
  the `unk` rate, consistency with a confidence interval and, with gold labels,
  macro-recall and macro-F1. It is resumable, pauses between calls, backs off
  when the host refuses and has exit codes for the resumable stops.
- **Configuration and limits** (issues #4 and #5): `config show/set/unset/engines/models`,
  a global and a project file, `/text-judge:init` to choose the engine and the
  model, a user-wide usage ledger that holds counts and never a text, call limits
  and the `usage` command.
- **The Claude Code engine** (issue #3), with the judge running without project
  instructions, tools, hooks or MCP servers.
- **The Delitos replication with Claude haiku** (issue #8): `fetch-delitos`,
  `report --reference-delitos` with the published Qwen3.5 reference, and a
  document with the numbers of a complete 1,080-call run
  (`docs/replication/delitos-claude-haiku.md`).
- **The GitHub Copilot CLI engine** (issue #9), with the account cost of a run
  saved next to the results and read with `copilot-cost`.
- **The opencode engine** (issue #10), which runs a deny-all `judge` agent, and
  `scripts/install_opencode.py`, which renders the plugin's commands for opencode
  as `/text-judge/<name>`.
- **Stage 2: label your own data** (issues #13 to #20). `columns` describes a
  CSV, TSV or Excel file without showing its contents, `export` writes your table
  plus the `tj_` columns, `define` turns a codebook into a rubric, `predict
  --explain` and `pilot` label about 25 texts with the reason for every label,
  `estimate` gives the calls, time, tokens and cost of the full run, `start`,
  `status` and `stop` run `predict` in the background and resume it after rate
  and call limits, `review` writes the queue of the texts where the formulations
  disagree, most split first, and `sample` and `agreement` draw a blind
  validation sample and compute Cohen's kappa and Krippendorff's alpha with
  bootstrap intervals.
- **A privacy statement** (issue #21): `docs/privacy.md`, with where the texts go
  and what is stored where and a paragraph for an ethics committee, the `privacy`
  command, which prints it with the real paths of the computer, and a notice on
  the first run of a results file.
- **`/text-judge:label`** (issue #22), the guided command for the whole of Stage 2,
  from the columns to the validation, next to `/text-judge:classify`,
  `/text-judge:define`, `/text-judge:pilot` and `/text-judge:status`.
