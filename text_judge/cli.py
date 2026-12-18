"""Command line interface: ``python3 -m text_judge <command>``.

To add a subcommand, write an ``_add_<name>(subparsers)`` function that sets
``func`` with ``set_defaults`` and call it from ``build_parser``.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import config, data, report, runner, usage
from .config import ConfigError
from .data import DataError
from .engines import ENGINES, get_engine
from .rubric import RubricError, load_rubric

# Errors that main() turns into "error: <message>" and exit code 2.
# Later issues add their own error classes here.
_USER_ERRORS: tuple[type[Exception], ...] = (DataError, ConfigError, RubricError)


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


def _predict(args) -> int:
    settings = config.resolve_run(config.load(), args.engine, args.model, args.pause)
    rubric = load_rubric(args.rubric)
    if args.dataset:
        records = data.read_delitos_test(data.fetch_delitos())
    else:
        records = data.read_jsonl_input(args.input)
    if args.limit is not None:
        records = records[:args.limit]
    engine = get_engine(settings.engine)(settings.model, timeout=args.timeout or 120)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    if args.keep_responses:
        Path(args.keep_responses).parent.mkdir(parents=True, exist_ok=True)
    return runner.predict(
        records, rubric, engine, args.out, settings=settings,
        max_calls=args.max_calls, max_seconds=args.max_seconds,
        keep_responses=args.keep_responses)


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
                     help="a JSON-lines file with id and text (and optional gold)")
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
    p.set_defaults(func=_predict)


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
        gold = {r["id"]: r["gold"] for r in data.read_jsonl_input(args.gold) if "gold" in r}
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
                      help="a JSON-lines file with id and gold")
    p.add_argument("--reference-delitos", action="store_true",
                   help="add the published Qwen3.5 reference (needs --dataset delitos)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_report)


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
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except _USER_ERRORS as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
