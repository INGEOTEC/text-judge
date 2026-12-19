"""Command line interface: ``python3 -m text_judge <command>``.

To add a subcommand, write an ``_add_<name>(subparsers)`` function that sets
``func`` with ``set_defaults`` and call it from ``build_parser``.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import codebook, config, data, estimate, export, pilot, report, runner, table, usage
from .codebook import CodebookError
from .config import ConfigError
from .data import DataError
from .engines import ENGINES, EngineError, get_engine
from .rubric import RubricError, load_rubric, rubric_digest

# Errors that main() turns into "error: <message>" and exit code 2.
# Later issues add their own error classes here.
_USER_ERRORS: tuple[type[Exception], ...] = (
    DataError, ConfigError, RubricError, EngineError, CodebookError)


def _fetch_delitos(args) -> int:
    path = data.fetch_delitos()
    texts = data.read_delitos_test(path)
    print(path)
    print(f"{len(texts)} test texts")
    return 0


def _add_fetch_delitos(subparsers) -> None:
    p = subparsers.add_parser(
        "fetch-delitos",
        help="download the Delitos test set into the user cache",
        description="Download the public Delitos corpus (once) into the cache "
                    "directory and check that its test set has 360 texts.",
    )
    p.set_defaults(func=_fetch_delitos)


def _target_file(args) -> Path:
    """The file ``config set/unset`` writes: global, or the project file."""
    if args.project:
        return config.find_project_path() or Path.cwd() / config.PROJECT_FILE
    return config.global_path()


def _config_show(args, cfg) -> int:
    if args.json:
        print(json.dumps({
            "values": cfg.values,
            "sources": cfg.sources,
            "global_file": str(cfg.global_file),
            "project_file": str(cfg.project_file) if cfg.project_file else None,
        }, indent=2, ensure_ascii=False))
        return 0
    for key, value in sorted(config.leaves(cfg.values)):
        print(f"{key} = {json.dumps(value, ensure_ascii=False)}   ({cfg.sources[key]})")
    return 0


def _config_path(args, cfg) -> int:
    print(f"global: {cfg.global_file}")
    print(f"project: {cfg.project_file or '(none)'}")
    return 0


def _config_set(args, cfg) -> int:
    path = _target_file(args)
    value = config.parse_value(args.value)
    config.set_value(path, args.key, value)
    print(f"set {args.key} = {json.dumps(value, ensure_ascii=False)} in {path}")
    return 0


def _config_unset(args, cfg) -> int:
    path = _target_file(args)
    config.unset_value(path, args.key)
    print(f"unset {args.key} in {path}")
    return 0


def _config_engines(args, cfg) -> int:
    rows = [{"name": name, "installed": cls.installed(), "default_model": cls.default_model}
            for name, cls in ENGINES.items()]
    if args.json:
        print(json.dumps(rows, indent=2))
        return 0
    for row in rows:
        print(f"{row['name']}  installed={'yes' if row['installed'] else 'no'}  "
              f"default_model={row['default_model'] or '-'}")
    return 0


def _config_models(args, cfg) -> int:
    if args.engine not in ENGINES:
        raise ConfigError(f"unknown engine {args.engine!r}; known engines: "
                          f"{', '.join(sorted(ENGINES))}")
    models = ENGINES[args.engine].models()
    if args.json:
        print(json.dumps(models))
    else:
        for model in models:
            print(model)
    return 0


def _config(args) -> int:
    # Loading first makes every `config` subcommand fail, naming the file,
    # when a configuration file is broken.
    cfg = config.load()
    return args.config_func(args, cfg)


def _add_config(subparsers) -> None:
    p = subparsers.add_parser(
        "config", help="show and change the configuration",
        description="Settings resolve as: defaults < global file < project "
                    "file (.text-judge.json) < command-line flags.")
    p.set_defaults(func=_config)
    sub = p.add_subparsers(dest="config_command", required=True)

    s = sub.add_parser("show", help="print every setting and where it comes from")
    s.add_argument("--json", action="store_true")
    s.set_defaults(config_func=_config_show)

    s = sub.add_parser("path", help="print the configuration file paths")
    s.set_defaults(config_func=_config_path)

    s = sub.add_parser("set", help="set a dotted key, e.g. models.claude sonnet")
    s.add_argument("--project", action="store_true",
                   help="write the project file instead of the global one")
    s.add_argument("key")
    s.add_argument("value", help="JSON (3, null, true) or a plain string")
    s.set_defaults(config_func=_config_set)

    s = sub.add_parser("unset", help="remove a dotted key")
    s.add_argument("--project", action="store_true",
                   help="write the project file instead of the global one")
    s.add_argument("key")
    s.set_defaults(config_func=_config_unset)

    s = sub.add_parser("engines", help="list the engines and whether they are installed")
    s.add_argument("--json", action="store_true")
    s.set_defaults(config_func=_config_engines)

    s = sub.add_parser("models", help="list the model ids of an engine")
    s.add_argument("engine")
    s.add_argument("--json", action="store_true")
    s.set_defaults(config_func=_config_models)


def _limit_status(entries, now, only_engine) -> dict:
    """``{engine: {limit name: {"limit", "used", "left"}}}`` for configured limits."""
    status = {}
    for engine, limits in config.load().values["limits"].items():
        if only_engine is not None and engine != only_engine:
            continue
        item = {}
        for name in config.LIMIT_KEYS:
            limit = limits.get(name)
            if limit is None:
                continue
            if name == "calls_per_5h":
                used = usage.count_calls(entries, engine, now - usage.WINDOW_5H)
            else:
                used = usage.count_today(entries, engine, now)
            item[name] = {"limit": limit, "used": used, "left": max(limit - used, 0)}
        if item:
            status[engine] = item
    return status


def _fmt(value) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:.4f}".rstrip("0").rstrip(".") if value else "0"
    return str(value)


def _usage_table(rows) -> list[str]:
    head = ["engine", "model", "calls", "ok", "failed", "in tokens", "out tokens",
            "cost USD", "credits"]
    body = [[_fmt(r["engine"]), _fmt(r["model"]), _fmt(r["calls"]), _fmt(r["ok"]),
             _fmt(r["failed"]), _fmt(r["input_tokens"]), _fmt(r["output_tokens"]),
             _fmt(r["cost_usd"]), _fmt(r["credits"])] for r in rows]
    widths = [max(len(row[i]) for row in [head] + body) for i in range(len(head))]
    out = []
    for row in [head] + body:
        out.append("  ".join(c.ljust(w) if i < 2 else c.rjust(w)
                             for i, (c, w) in enumerate(zip(row, widths))).rstrip())
    return out


_WINDOW_TITLES = {"5h": "last 5 hours", "today": "today (local day)",
                  "7d": "last 7 days", "all": "all time"}


def _usage(args) -> int:
    entries = usage.read_entries()
    now = usage._now()
    summary = usage.summary(entries, now=now, engine=args.engine)
    limits = _limit_status(entries, now, args.engine)
    path = usage.ledger_path()
    if args.json:
        print(json.dumps({"ledger": str(path), "summary": summary, "limits": limits,
                          "note": usage.NOTE}, indent=2, ensure_ascii=False))
        return 0
    print(f"ledger: {path}")
    if not summary["all"]:
        print("no calls recorded yet")
    else:
        for window in usage.WINDOWS:
            print()
            print(f"{_WINDOW_TITLES[window]}:")
            if summary[window]:
                for line in _usage_table(summary[window]):
                    print("  " + line)
            else:
                print("  no calls")
    if limits:
        print()
        print("limits:")
        for engine, item in sorted(limits.items()):
            parts = [f"{name}: {v['used']} of {v['limit']} used ({v['left']} left)"
                     for name, v in item.items()]
            print(f"  {engine}  " + "   ".join(parts))
    print()
    print(usage.NOTE)
    return 0


def _add_usage(subparsers) -> None:
    p = subparsers.add_parser(
        "usage", help="show what text-judge has spent, and the remaining calls",
        description="Show the calls recorded in the user-wide ledger, per window, "
                    "and how many calls are left under each configured limit. "
                    "The figures count text-judge's own calls only.")
    p.add_argument("--engine", help="show only this engine")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_usage)


def _add_table_args(p) -> None:
    p.add_argument("--text-column", metavar="NAME",
                   help="the column with the texts (CSV/Excel input)")
    p.add_argument("--id-column", metavar="NAME",
                   help="the column with the ids (default: 1-based row numbers)")
    p.add_argument("--gold-column", metavar="NAME",
                   help="the column with the human labels")
    p.add_argument("--sheet", metavar="NAME",
                   help="the sheet of an Excel file (default: the first)")


def _table_options(args) -> bool:
    return bool(args.text_column or args.id_column or args.gold_column or args.sheet)


def _run_settings(args):
    cfg = config.load()
    try:
        return config.resolve_run(cfg, args.engine, args.model, args.pause)
    except ConfigError as exc:
        if (args.engine or cfg.values["engine"]) == "opencode" and "no model" in str(exc):
            raise ConfigError(f"{exc} (list the models you can use with "
                              "`opencode models`)") from None
        raise


def _need_explanation_key(rubric, path) -> None:
    if rubric.explanation_key is None:
        raise RubricError(f"{path} has no explanation_key; add one or run without "
                          "--explain")


def _predict(args) -> int:
    settings = _run_settings(args)
    rubric = load_rubric(args.rubric)
    if args.explain:
        _need_explanation_key(rubric, args.rubric)
    if args.dataset:
        if _table_options(args):
            raise DataError("--text-column/--id-column/--gold-column cannot be "
                            "combined with --dataset")
        records = data.read_delitos_test(data.fetch_delitos())
    else:
        records = table.read_records(args.input, args.text_column, args.id_column,
                                     args.gold_column, args.sheet)
    if args.limit is not None:
        records = records[:args.limit]
    engine = get_engine(settings.engine)(settings.model, timeout=args.timeout or 120)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    if args.keep_responses:
        Path(args.keep_responses).parent.mkdir(parents=True, exist_ok=True)
    return runner.predict(
        records, rubric, engine, args.out, settings=settings,
        max_calls=args.max_calls, max_seconds=args.max_seconds,
        keep_responses=args.keep_responses, explain=args.explain)


def _add_predict(subparsers) -> None:
    p = subparsers.add_parser(
        "predict", help="label texts with the host's small model, one text per call",
        description="Label every text with every formulation of the rubric, one "
                    "text and one formulation per call, sequentially. Re-running "
                    "the same command resumes. Exit codes: 0 complete or budget "
                    "used up, 2 error, 3 rate limited, 4 engine failing, 5 call "
                    "limit reached (3-5 are resumable).")
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--dataset", choices=["delitos"],
                     help="the Delitos test set (downloaded once into the cache)")
    src.add_argument("--input", metavar="FILE",
                     help="a CSV/TSV file, or JSON lines with id and text")
    _add_table_args(p)
    p.add_argument("--rubric", required=True, metavar="FILE")
    p.add_argument("--out", required=True, metavar="FILE", help="results file (JSON lines)")
    p.add_argument("--engine", help="override the configured engine")
    p.add_argument("--model", help="override the configured model")
    p.add_argument("--pause", type=float, help="seconds between calls")
    p.add_argument("--max-calls", type=int, metavar="N",
                   help="stop (exit 0) after N calls in this invocation")
    p.add_argument("--max-seconds", type=float, metavar="S",
                   help="stop (exit 0) after S seconds in this invocation")
    p.add_argument("--limit", type=int, metavar="N", help="use only the first N texts")
    p.add_argument("--keep-responses", metavar="FILE",
                   help="also save the raw replies to this file (for debugging)")
    p.add_argument("--timeout", type=float, metavar="S",
                   help="seconds before one call is abandoned (default 120)")
    p.add_argument("--explain", action="store_true",
                   help="also store the one-sentence explanation of each label "
                        "(the rubric needs an explanation_key)")
    p.set_defaults(func=_predict)


def _pilot(args) -> int:
    settings = _run_settings(args)
    rubric = load_rubric(args.rubric)
    _need_explanation_key(rubric, args.rubric)
    if args.n < 1:
        raise DataError("--n must be at least 1")
    records = table.read_records(args.input, args.text_column, args.id_column,
                                 args.gold_column, args.sheet)
    sample = pilot.pick(records, args.n, args.seed)
    if not sample:
        raise DataError(f"no texts in {args.input}")
    files = pilot.paths(args.out_dir, rubric)
    Path(args.out_dir).mkdir(parents=True, exist_ok=True)
    engine = get_engine(settings.engine)(settings.model, timeout=args.timeout or 120)
    stats: dict = {}
    code = runner.predict(sample, rubric, engine, files["results"], settings=settings,
                          max_seconds=args.max_seconds, explain=True, stats=stats)
    if stats.get("calls", 0) > 0:
        files["summary"].write_text(
            json.dumps(pilot.summary(stats, settings, engine, rubric, len(sample)),
                       indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    done = runner.load_done(files["results"])
    if not all((rec["id"], k) in done for rec in sample for k in range(1, rubric.k + 1)):
        print("pilot incomplete; run the same command again")
        return code
    by_model = report.load_results(files["results"])
    if len(by_model) > 1:
        raise DataError(f"{files['results']} holds results of several models; delete "
                        "it or choose another --out-dir to pilot with one model")
    labels_by_id = export.pick_model(by_model)
    explanations = export.load_explanations(files["results"])
    rows = pilot.pilot_rows(sample, labels_by_id, explanations, rubric)
    export.write_csv(files["table"], pilot.columns(rubric), rows)
    print(pilot.format_pilot(rows, rubric))
    print()
    print(f"table: {files['table']}")
    print(f"summary: {files['summary']}")
    return code


def _add_pilot(subparsers) -> None:
    p = subparsers.add_parser(
        "pilot", help="label a small sample with explanations, to read and adjust",
        description="Label a random sample (default 25 texts) with every formulation "
                    "and the model's one-sentence explanations, then print each text "
                    "with its labels and reasons. Files named after the rubric's "
                    "digest are written to --out-dir: an edited rubric starts a new "
                    "pilot, an unchanged one resumes. The printed texts are the one "
                    "place where texts reach the conversation.")
    p.add_argument("--input", required=True, metavar="FILE",
                   help="a CSV/TSV/Excel file, or JSON lines with id and text")
    _add_table_args(p)
    p.add_argument("--rubric", required=True, metavar="FILE")
    p.add_argument("--n", type=int, default=25, help="texts in the sample (default 25)")
    p.add_argument("--seed", type=int, default=0, help="seed of the sample (default 0)")
    p.add_argument("--out-dir", default="text-judge-pilot", metavar="DIR",
                   help="where the pilot files go (default text-judge-pilot)")
    p.add_argument("--engine", help="override the configured engine")
    p.add_argument("--model", help="override the configured model")
    p.add_argument("--pause", type=float, help="seconds between calls")
    p.add_argument("--timeout", type=float, metavar="S",
                   help="seconds before one call is abandoned (default 120)")
    p.add_argument("--max-seconds", type=float, metavar="S",
                   help="stop (exit 0) after S seconds in this invocation")
    p.set_defaults(func=_pilot)


def _estimate(args) -> int:
    settings = _run_settings(args)
    rubric = load_rubric(args.rubric)
    records = table.read_records(args.input, args.text_column, args.id_column,
                                 args.gold_column, args.sheet)
    ids = {rec["id"] for rec in records}
    done = 0
    if args.out:
        done = sum(1 for ident, _ in runner.load_done(args.out) if ident in ids)
    pilot_summary, notes = None, []
    if args.pilot:
        pilot_summary = estimate.read_pilot(args.pilot)
    elif args.pilot_dir:
        path = Path(args.pilot_dir) / f"pilot-{rubric_digest(rubric)}.json"
        if path.is_file():
            pilot_summary = estimate.read_pilot(path)
        else:
            notes.append(f"no pilot for this rubric in {args.pilot_dir}")
    if pilot_summary and pilot_summary.get("digest") != rubric_digest(rubric):
        notes.append("warning: the pilot used a different version of the rubric")
    result = estimate.estimate(len(records), rubric.k, done, pause=settings.pause,
                               limits=settings.limits, pilot=pilot_summary)
    warnings = notes + estimate.pilot_warnings(pilot_summary, settings.engine,
                                               settings.model)
    if args.json:
        print(json.dumps({**result, "engine": settings.engine, "model": settings.model,
                          "warnings": warnings}, indent=2, ensure_ascii=False))
        return 0
    for note in notes:
        print(note)
    print(estimate.format_estimate(result, engine=settings.engine, model=settings.model,
                                   pilot=pilot_summary))
    return 0


def _add_estimate(subparsers) -> None:
    p = subparsers.add_parser(
        "estimate", help="how long a full run takes and what it spends",
        description="Estimate the time, tokens and cost of labelling a whole file, "
                    "from the summary a pilot measured. It reads local files only: "
                    "no model is called and no balance is read.")
    p.add_argument("--input", required=True, metavar="FILE",
                   help="a CSV/TSV/Excel file, or JSON lines with id and text")
    _add_table_args(p)
    p.add_argument("--rubric", required=True, metavar="FILE")
    pilot_src = p.add_mutually_exclusive_group()
    pilot_src.add_argument("--pilot-dir", metavar="DIR",
                           help="the --out-dir of `pilot`: read the summary of this rubric")
    pilot_src.add_argument("--pilot", metavar="FILE", help="a pilot summary JSON file")
    p.add_argument("--out", metavar="RESULTS",
                   help="the results file of a run in progress: its pairs are not counted")
    p.add_argument("--engine", help="the engine the run will use")
    p.add_argument("--model", help="the model the run will use")
    p.add_argument("--pause", type=float, help="seconds between calls")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_estimate)


def _gold_from_table(args) -> dict:
    tab = table.read_table(args.gold, args.sheet)
    if args.gold_column not in tab.columns:
        raise DataError(f"no column {args.gold_column!r} in {tab.source}; "
                        f"columns: {', '.join(tab.columns)}")
    ids = table.row_ids(tab, args.id_column)
    return {ident: row[args.gold_column].strip() for ident, row in zip(ids, tab.rows)
            if row[args.gold_column].strip()}


def _report(args) -> int:
    rubric = load_rubric(args.rubric)
    if args.reference_delitos and args.dataset != "delitos":
        raise DataError("--reference-delitos compares with the published Delitos "
                        "labels, so it requires --dataset delitos")
    if args.reference_delitos and rubric.k != 3:
        raise DataError("--reference-delitos needs a rubric with 3 formulations "
                        f"(the published reference has 3); {args.rubric} has {rubric.k}")
    gold = None
    if args.dataset == "delitos":
        gold = {r["id"]: r["gold"] for r in data.read_delitos_test(data.fetch_delitos())}
    elif args.gold:
        if table.is_table(args.gold):
            if not args.gold_column:
                raise DataError("--gold-column is required when --gold is a CSV/Excel file")
            gold = _gold_from_table(args)
        else:
            if args.gold_column or args.id_column or args.sheet:
                raise DataError("--gold-column/--id-column/--sheet apply to CSV and "
                                "Excel gold files only")
            gold = {r["id"]: r["gold"] for r in data.read_jsonl_input(args.gold)
                    if "gold" in r}
        if not gold:
            raise DataError(f"no gold labels in {args.gold}")
    try:
        results = report.build(
            args.results, rubric, gold,
            report.load_reference(report.fetch_reference()) if args.reference_delitos else None)
    except FileNotFoundError as exc:
        raise DataError(f"cannot read {args.results}: {exc}") from exc
    if args.json:
        print(json.dumps(results, indent=2, ensure_ascii=False))
    else:
        print(report.format_text(results, rubric))
    return 0


def _add_report(subparsers) -> None:
    p = subparsers.add_parser(
        "report", help="consistency, majority vote and label proportions of a results file",
        description="Summarise a results file written by predict: label proportions "
                    "per formulation, the unk rate, consistency (the share of texts "
                    "whose labels all agree, a measure of reliability without gold "
                    "labels) and, with gold labels, the macro-recall and macro-F1 of "
                    "the majority vote.")
    p.add_argument("results", metavar="RESULTS", help="the results file")
    p.add_argument("--rubric", required=True, metavar="FILE")
    gold = p.add_mutually_exclusive_group()
    gold.add_argument("--dataset", choices=["delitos"],
                      help="take the gold labels from the Delitos test set")
    gold.add_argument("--gold", metavar="FILE",
                      help="a CSV/TSV file (with --gold-column), or JSON lines with "
                           "id and gold")
    p.add_argument("--gold-column", metavar="NAME",
                   help="the column of the --gold table with the human labels")
    p.add_argument("--id-column", metavar="NAME",
                   help="the column of the --gold table with the ids "
                        "(default: 1-based row numbers)")
    p.add_argument("--sheet", metavar="NAME",
                   help="the sheet of the --gold Excel file (default: the first)")
    p.add_argument("--reference-delitos", action="store_true",
                   help="add the published Qwen3.5 reference (needs --dataset delitos)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_report)


def _columns(args) -> int:
    tab = table.read_table(args.file, args.sheet)
    info = table.describe(tab)
    suggested = table.suggest_text_column(tab)
    sheets = chosen = None
    if Path(args.file).suffix.lower() in table.EXCEL_SUFFIXES:
        from . import xlsx
        sheets = xlsx.sheet_names(args.file)
        chosen = args.sheet or sheets[0]
    if args.json:
        result = {"rows": len(tab.rows), "columns": info,
                  "suggested_text_column": suggested}
        if sheets is not None:
            result["sheets"] = sheets
            result["sheet"] = chosen
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    if sheets is not None:
        print(f"sheets: {', '.join(sheets)} (reading {chosen})")
    print(f"rows: {len(tab.rows)}")
    for c in info:
        print(f"{c['name']}  non-empty {c['non_empty']}  mean length "
              f"{_fmt(c['mean_length'])}  max length {c['max_length']}  "
              f"distinct {c['distinct']}")
    print(f"suggested text column: {suggested or 'none'}")
    return 0


def _add_columns(subparsers) -> None:
    p = subparsers.add_parser(
        "columns", help="the columns of a CSV/Excel file and their statistics",
        description="List the columns of a CSV/TSV file with how many cells are "
                    "filled, their mean and maximum length and the number of "
                    "distinct values, and suggest the column with the texts. It "
                    "never prints cell contents.")
    p.add_argument("file", metavar="FILE")
    p.add_argument("--sheet", metavar="NAME",
                   help="the sheet of an Excel file (default: the first)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_columns)


def _export(args) -> int:
    rubric = load_rubric(args.rubric)
    if not table.is_table(args.input):
        raise DataError("export needs the CSV/Excel file the texts came from")
    out = Path(args.out)
    if out.resolve() == Path(args.input).resolve():
        raise DataError("--out is the same file as --input; choose another name")
    if out.exists() and not args.force:
        raise DataError(f"{out} already exists; use --force to overwrite it")
    tab = table.read_table(args.input, args.sheet)
    if args.text_column and args.text_column not in tab.columns:
        raise DataError(f"no column {args.text_column!r} in {tab.source}; "
                        f"columns: {', '.join(tab.columns)}")
    if args.gold_column and args.gold_column not in tab.columns:
        raise DataError(f"no column {args.gold_column!r} in {tab.source}; "
                        f"columns: {', '.join(tab.columns)}")
    ids = table.row_ids(tab, args.id_column)
    try:
        by_model = report.load_results(args.results)
    except OSError as exc:
        raise DataError(f"cannot read {args.results}: {exc}") from exc
    labels_by_id = export.pick_model(by_model, args.model_id)
    explanations = export.load_explanations(args.results, args.model_id)
    columns, rows = export.export_table(tab, ids, labels_by_id, rubric, explanations)
    export.write_csv(out, columns, rows, bom=not args.no_bom)
    labelled = sum(1 for r in rows if r["tj_label"] != "")
    disagree = sum(1 for r in rows if r["tj_agree"] == "0")
    print(f"wrote {len(rows)} rows ({labelled} labelled, {disagree} where the "
          f"formulations disagree) to {out}")
    return 0


def _add_export(subparsers) -> None:
    p = subparsers.add_parser(
        "export", help="the original CSV plus the judge's labels, as CSV",
        description="Write the table the texts came from with the judge's columns "
                    "added: tj_id, tj_label (majority vote), tj_agree, tj_votes and "
                    "tj_label_1..k. The file starts with a UTF-8 BOM (Excel needs "
                    "it for accents) unless --no-bom is given.")
    p.add_argument("results", metavar="RESULTS", help="the results file written by predict")
    p.add_argument("--input", required=True, metavar="FILE",
                   help="the CSV/Excel file the texts came from")
    _add_table_args(p)
    p.add_argument("--rubric", required=True, metavar="FILE")
    p.add_argument("--out", required=True, metavar="FILE", help="the CSV to write")
    p.add_argument("--model-id", metavar="ID",
                   help="which model's labels to export when the results hold several")
    p.add_argument("--no-bom", action="store_true", help="write UTF-8 without a BOM")
    p.add_argument("--force", action="store_true", help="overwrite an existing --out")
    p.set_defaults(func=_export)


def _define(args) -> int:
    spec = codebook.load_spec(args.spec)
    rubric = codebook.build_rubric(spec, args.k)
    out = Path(args.out)
    if out.exists() and not args.force:
        raise CodebookError(f"{out} already exists; use --force to overwrite it")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rubric, indent=2, ensure_ascii=False) + "\n",
                   encoding="utf-8")
    load_rubric(out)
    labels = rubric["labels"]
    print(f"wrote {out}: {len(rubric['formulations'])} formulations; labels "
          f"{', '.join(labels)}; fallback {rubric['negative']}")
    for i, (items, options) in enumerate(codebook.orders(len(labels), args.k), start=1):
        print(f"formulation {i}: criteria order {', '.join(labels[j] for j in items)}; "
              f"options order {', '.join(labels[j] for j in options)}")
    print()
    print("formulation 1:")
    print(rubric["formulations"][0])
    return 0


def _add_define(subparsers) -> None:
    p = subparsers.add_parser(
        "define", help="write a rubric from a codebook spec",
        description="Turn a codebook spec (a JSON file with the task, the "
                    "categories and their definitions) into a rubric whose "
                    "formulations differ only in the order of the criteria and "
                    "of the verdict options. Deterministic; no model is called.")
    p.add_argument("spec", metavar="SPEC", help="the codebook spec JSON file")
    p.add_argument("--out", required=True, metavar="RUBRIC", help="the rubric to write")
    p.add_argument("--k", type=int, default=3,
                   help="number of formulations (default 3)")
    p.add_argument("--force", action="store_true", help="overwrite an existing --out")
    p.set_defaults(func=_define)


def _show_rubric(args) -> int:
    rubric = load_rubric(args.rubric)
    if not 1 <= args.formulation <= rubric.k:
        raise RubricError(f"{args.rubric}: formulation must be in 1..{rubric.k}, "
                          f"got {args.formulation}")
    print(rubric.formulations[args.formulation - 1])
    return 0


def _add_show_rubric(subparsers) -> None:
    p = subparsers.add_parser(
        "show-rubric", help="print one formulation of a rubric",
        description="Print formulation N of a rubric, with {text} left in place.")
    p.add_argument("rubric", metavar="RUBRIC")
    p.add_argument("--formulation", type=int, default=1, metavar="N",
                   help="which formulation, 1-based (default 1)")
    p.set_defaults(func=_show_rubric)


COPILOT_COST_NOTE = ("note: exact only while nothing else uses this Copilot account; the "
                     "balance can update with a delay, so check again a few minutes "
                     "after the run with `copilot-cost` (add --refresh) to see the "
                     "final figure.")


def _copilot_cost(args) -> int:
    path = runner.cost_path(args.results)
    if not path.is_file():
        raise DataError(f"no cost file {path}: it is written by `predict --engine "
                        "copilot` next to the results")
    if args.refresh:
        snap = ENGINES["copilot"].account_snapshot()
        if snap is None:
            raise DataError("could not read the Copilot balance (is `gh` installed "
                            "and logged in?)")
        runner._append(path, {"refresh": snap})
    rows, snapshots, first_start = [], [], None
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if not isinstance(d, dict):
            continue
        if "refresh" in d:
            if isinstance(d["refresh"], dict):
                snapshots.append(d["refresh"])
            continue
        rows.append({k: d.get(k) for k in ("time", "calls", "delta", "credits_reported")})
        if first_start is None and isinstance(d.get("start"), dict):
            first_start = d["start"]
        if isinstance(d.get("end"), dict):
            snapshots.append(d["end"])
    last = snapshots[-1] if snapshots else None
    cost = drop = None
    if first_start is not None and last is not None:
        cost = last["credits_used"] - first_start["credits_used"]
        drop = first_start["remaining"] - last["remaining"]
    result = {
        "cost_file": str(path),
        "invocations": rows,
        "calls": sum(r["calls"] or 0 for r in rows),
        "credits_reported": sum(r["credits_reported"] or 0 for r in rows) or None,
        "measured_cost": cost,
        "remaining_drop": drop,
        "remaining": last["remaining"] if last else None,
        "entitlement": last["entitlement"] if last else None,
        "reset": last["reset"] if last else None,
        "note": COPILOT_COST_NOTE,
    }
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    print(f"cost file: {path}")
    print(f"{'time':<22}{'calls':>6}  {'delta':>8}  {'credits reported':>16}")
    for r in rows:
        print(f"{_fmt(r['time']):<22}{_fmt(r['calls']):>6}  {_fmt(r['delta']):>8}  "
              f"{_fmt(r['credits_reported']):>16}")
    print(f"total calls: {result['calls']}")
    print(f"credits reported by Copilot for those calls: {_fmt(result['credits_reported'])}")
    print("measured cost of the run (credits_used, last end - first start): "
          f"{_fmt(cost)}")
    print(f"balance (quota_remaining) dropped by: {_fmt(drop)}")
    if last:
        print(f"remaining: {_fmt(last['remaining'])} of {_fmt(last['entitlement'])}; "
              f"resets {last['reset']}")
    print(COPILOT_COST_NOTE)
    return 0


def _add_copilot_cost(subparsers) -> None:
    p = subparsers.add_parser(
        "copilot-cost", help="the measured account cost of a Copilot run",
        description="Read the cost file that `predict --engine copilot` writes next "
                    "to the results (RESULTS.cost.jsonl): the Copilot balance before "
                    "and after every invocation.")
    p.add_argument("results", metavar="RESULTS", help="the results file of the run")
    p.add_argument("--refresh", action="store_true",
                   help="read the balance now and use it as the last end")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_copilot_cost)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="text_judge",
        description="Classify text with the small model of your coding agent.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    _add_fetch_delitos(subparsers)
    _add_config(subparsers)
    _add_usage(subparsers)
    _add_predict(subparsers)
    _add_report(subparsers)
    _add_columns(subparsers)
    _add_export(subparsers)
    _add_copilot_cost(subparsers)
    _add_define(subparsers)
    _add_show_rubric(subparsers)
    _add_pilot(subparsers)
    _add_estimate(subparsers)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except _USER_ERRORS as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
