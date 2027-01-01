"""Configuration: global file < project file < command-line flags.

The files are JSON objects with the nested shape of ``DEFAULTS``. The valid
keys are derived from the engine registry, so a new engine adds its keys with
no change here.
"""
from __future__ import annotations

import copy
import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

from text_judge.engines import ENGINES, get_engine

PROJECT_FILE = ".text-judge.json"
DEFAULTS = {"engine": "claude", "models": {}, "pause": 2.0, "limits": {}}
LIMIT_KEYS = ("calls_per_5h", "calls_per_day")


class ConfigError(ValueError):
    """The configuration is not valid."""


# --- paths -----------------------------------------------------------------

def global_path() -> Path:
    env = os.environ.get("TEXT_JUDGE_CONFIG_DIR")
    if env:
        return Path(env) / "config.json"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "text-judge" / "config.json"


def find_project_path(start: Path | None = None) -> Path | None:
    """The first ``.text-judge.json`` from ``start`` (default cwd) up to the root."""
    here = Path(start) if start is not None else Path.cwd()
    for directory in (here, *here.parents):
        candidate = directory / PROJECT_FILE
        if candidate.is_file():
            return candidate
    return None


# --- schema ----------------------------------------------------------------

def valid_keys() -> list[str]:
    keys = ["engine", "pause"]
    for name in ENGINES:
        keys.append(f"models.{name}")
        keys.extend(f"limits.{name}.{k}" for k in LIMIT_KEYS)
    return keys


def _is_number(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def validate(data: dict, source: str) -> None:
    """Raise ``ConfigError`` naming ``source`` and the offending dotted key."""

    def fail(key: str, msg: str):
        raise ConfigError(f"{source}: {key}: {msg}")

    def unknown(key: str):
        fail(key, f"unknown key (valid keys: {', '.join(valid_keys())})")

    if not isinstance(data, dict):
        raise ConfigError(f"{source}: the top level must be a JSON object")
    for key, value in data.items():
        if key == "engine":
            if value not in ENGINES:
                fail(key, f"unknown engine {value!r}; known engines: "
                          f"{', '.join(sorted(ENGINES))}")
        elif key == "pause":
            if not _is_number(value) or value < 0:
                fail(key, f"must be a number >= 0, got {value!r}")
        elif key == "models":
            if not isinstance(value, dict):
                fail(key, "must be an object")
            for name, model in value.items():
                dotted = f"models.{name}"
                if name not in ENGINES:
                    unknown(dotted)
                if model is not None and not (isinstance(model, str) and model):
                    fail(dotted, f"must be a non-empty string or null, got {model!r}")
        elif key == "limits":
            if not isinstance(value, dict):
                fail(key, "must be an object")
            for name, limits in value.items():
                dotted = f"limits.{name}"
                if name not in ENGINES:
                    unknown(dotted)
                if not isinstance(limits, dict):
                    fail(dotted, "must be an object")
                for lk, lv in limits.items():
                    leaf = f"{dotted}.{lk}"
                    if lk not in LIMIT_KEYS:
                        unknown(leaf)
                    if lv is not None and (isinstance(lv, bool)
                                           or not isinstance(lv, int) or lv <= 0):
                        fail(leaf, f"must be a positive integer or null, got {lv!r}")
        else:
            unknown(key)


# --- loading ---------------------------------------------------------------

@dataclass
class Config:
    values: dict              # merged nested dict
    sources: dict[str, str]   # dotted leaf key -> "default" | file path
    global_file: Path
    project_file: Path | None


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{path}: not valid JSON ({exc})") from exc
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"{path}: cannot be read ({exc})") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: the top level must be a JSON object")
    return data


def _merge(base: dict, layer: dict, source: str, sources: dict, prefix: str = "") -> None:
    """Merge per leaf key; an explicit null overrides an earlier value."""
    for key, value in layer.items():
        dotted = f"{prefix}{key}"
        if isinstance(value, dict):
            node = base.get(key)
            if not isinstance(node, dict):
                node = base[key] = {}
            _merge(node, value, source, sources, dotted + ".")
        else:
            base[key] = value
            sources[dotted] = source


def leaves(data: dict, prefix: str = ""):
    """Yield ``(dotted key, value)`` for every non-dict leaf."""
    for key, value in data.items():
        if isinstance(value, dict):
            yield from leaves(value, f"{prefix}{key}.")
        else:
            yield f"{prefix}{key}", value


def load(cwd: Path | None = None) -> Config:
    values = copy.deepcopy(DEFAULTS)
    sources = {key: "default" for key, _ in leaves(values)}
    gfile = global_path()
    pfile = find_project_path(cwd)
    files = [gfile] if pfile is None or pfile == gfile else [gfile, pfile]
    for path in files:
        if path.is_file():
            data = _read_json(path)
            validate(data, str(path))
            _merge(values, data, str(path), sources)
    return Config(values=values, sources=sources, global_file=gfile, project_file=pfile)


# --- writes ----------------------------------------------------------------

def parse_value(raw: str):
    """``json.loads(raw)`` when that works, else the raw string."""
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def _write_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_name = None
    try:
        with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False,
                                         encoding="utf-8") as tmp:
            tmp_name = tmp.name
            json.dump(data, tmp, indent=2, ensure_ascii=False)
            tmp.write("\n")
        os.replace(tmp_name, path)
        tmp_name = None
    finally:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


def set_value(path: Path, key: str, value) -> None:
    """Set a dotted key in the file at ``path``, validating the whole result.

    Every other key is kept as it was; an invalid value leaves the file untouched.
    """
    path = Path(path)
    data = _read_json(path) if path.exists() else {}
    parts = key.split(".")
    node = data
    for i, part in enumerate(parts[:-1]):
        child = node.get(part)
        if child is None:
            child = node[part] = {}
        elif not isinstance(child, dict):
            raise ConfigError(f"{path}: {'.'.join(parts[:i + 1])}: is not an object, "
                              f"cannot set {key}")
        node = child
    node[parts[-1]] = value
    validate(data, str(path))
    _write_atomic(path, data)


def unset_value(path: Path, key: str) -> None:
    """Remove a dotted key, and intermediate dicts left empty; no-op if absent."""
    path = Path(path)
    if not path.exists():
        return
    data = _read_json(path)
    parts = key.split(".")
    chain = [data]
    for part in parts[:-1]:
        child = chain[-1].get(part)
        if not isinstance(child, dict):
            return
        chain.append(child)
    if parts[-1] not in chain[-1]:
        return
    del chain[-1][parts[-1]]
    for i in range(len(parts) - 1, 0, -1):
        if not chain[i]:
            del chain[i - 1][parts[i - 1]]
    validate(data, str(path))
    _write_atomic(path, data)


# --- run settings ----------------------------------------------------------

@dataclass(frozen=True)
class RunSettings:
    engine: str
    model: str
    pause: float
    limits: dict   # {"calls_per_5h": int|None, "calls_per_day": int|None}


def resolve_run(cfg: Config, engine: str | None = None,
                model: str | None = None,
                pause: float | None = None) -> RunSettings:
    """Flags (the arguments) > project > global > engine default."""
    engine = engine or cfg.values["engine"]
    if engine not in ENGINES:
        raise ConfigError(f"unknown engine {engine!r}; known engines: "
                          f"{', '.join(sorted(ENGINES))}")
    model = (model or cfg.values["models"].get(engine)
             or get_engine(engine).default_model)
    if engine == "codex" and not (model and model.strip()):
        raise ConfigError("no model for engine 'codex': pass --model ID or set "
                          "models.codex (see `config models codex` for suggestions)")
    if model is None:
        raise ConfigError(
            f"no model for engine '{engine}': run /text-judge:init or pass --model")
    if pause is None:
        pause = cfg.values["pause"]
    configured = cfg.values["limits"].get(engine, {})
    limits = {k: configured.get(k) for k in LIMIT_KEYS}
    return RunSettings(engine=engine, model=model, pause=float(pause), limits=limits)
