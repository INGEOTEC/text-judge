"""Command line interface: ``python3 -m text_judge <command>``.

To add a subcommand, write an ``_add_<name>(subparsers)`` function that sets
``func`` with ``set_defaults`` and call it from ``build_parser``.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import config, data
from .config import ConfigError
from .data import DataError
from .engines import ENGINES

# Errors that main() turns into "error: <message>" and exit code 2.
# Later issues add their own error classes here.
_USER_ERRORS: tuple[type[Exception], ...] = (DataError, ConfigError)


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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="text_judge",
        description="Classify text with the small model of your coding agent.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    _add_fetch_delitos(subparsers)
    _add_config(subparsers)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except _USER_ERRORS as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
