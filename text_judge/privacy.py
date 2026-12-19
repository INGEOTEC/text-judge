"""The privacy statement with the real paths of this computer.

Nothing here creates a directory, calls a model or touches the network: the
paths are computed with the same rules as ``usage.state_dir()``,
``data.cache_dir()`` and ``config.global_path()``, which create their
directory, so the rules are repeated (tests keep the two in step).
"""
from __future__ import annotations

import os
from pathlib import Path

from . import config

DOC = Path(__file__).resolve().parents[1] / "docs" / "privacy.md"

# What the user asks for and where the user says: these files hold texts.
FILES_WITH_TEXTS = (
    "export: the CSV (a copy of your table plus the tj_ columns)",
    "review: the CSV of the texts where the formulations disagree",
    "sample: the CSV of the validation sample",
    "pilot: the pilot CSV, and the table the pilot prints (texts shortened to 200 characters)",
)


def state_path() -> Path:
    env = os.environ.get("TEXT_JUDGE_STATE_DIR")
    if env:
        return Path(env)
    xdg = os.environ.get("XDG_STATE_HOME")
    return (Path(xdg) if xdg else Path.home() / ".local" / "state") / "text-judge"


def cache_path() -> Path:
    env = os.environ.get("TEXT_JUDGE_CACHE")
    return Path(env) if env else Path.home() / ".cache" / "text-judge"


def facts(cfg=None) -> dict:
    """The facts of the statement as a dict (the paths are not created)."""
    cfg = cfg or config.load()
    try:
        model = config.resolve_run(cfg).model
    except config.ConfigError:
        model = None
    project = config.find_project_path()
    return {
        "engine": cfg.values["engine"],
        "model": model,
        "texts_sent_to": f"the model provider behind {cfg.values['engine']}",
        "results_file": "ids, labels, engine, model, rubric name and time; "
                        "explanations with --explain; never texts or full replies",
        "ledger": str(state_path() / "usage.jsonl"),
        "state_dir": str(state_path()),
        "jobs": str(state_path() / "jobs"),
        "cache": str(cache_path()),
        "global_config": str(config.global_path()),
        "project_config": str(project if project else Path.cwd() / config.PROJECT_FILE),
        "project_config_exists": project is not None,
        "files_with_texts": list(FILES_WITH_TEXTS),
        "statement": str(DOC),
    }


def summary(cfg=None) -> str:
    f = facts(cfg)
    lines = [
        f"engine: {f['engine']}" + (f" (model {f['model']})" if f["model"] else
                                    " (no model configured yet)"),
        f"the texts are sent to {f['texts_sent_to']}, under your account there",
        f"results file (--out): {f['results_file']}",
        f"usage ledger: {f['ledger']} (per call: time, engine, model, tokens, cost; "
        "no text, no prompt, no error message)",
        f"background jobs: {f['jobs']} (arguments with file paths, state and a "
        "progress log; no texts)",
        f"cache: {f['cache']} (only the public Delitos corpus, when used)",
        f"configuration: {f['global_config']} and "
        f"{f['project_config']}" + ("" if f["project_config_exists"]
                                    else " (not present)"),
        "files that contain your texts (written where you say):",
        *[f"  {item}" for item in f["files_with_texts"]],
        "text-judge does not anonymise: remove names and identifiers first.",
        f"full statement: docs/privacy.md in the text-judge plugin directory "
        f"({f['statement']})",
    ]
    return "\n".join(lines)
