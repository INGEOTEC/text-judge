"""Command line interface: ``python3 -m text_judge <command>``.

To add a subcommand, write an ``_add_<name>(subparsers)`` function that sets
``func`` with ``set_defaults`` and call it from ``build_parser``.
"""
from __future__ import annotations

import argparse
import sys

from . import data
from .data import DataError

# Errors that main() turns into "error: <message>" and exit code 2.
# Later issues add their own error classes here.
_USER_ERRORS: tuple[type[Exception], ...] = (DataError,)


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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="text_judge",
        description="Classify text with the small model of your coding agent.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    _add_fetch_delitos(subparsers)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except _USER_ERRORS as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
