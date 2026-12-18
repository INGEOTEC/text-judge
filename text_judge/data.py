"""Data helpers: the user cache, downloads, the Delitos test set and JSONL input."""
from __future__ import annotations

import json
import os
import tempfile
import urllib.request
import zipfile
from pathlib import Path

DELITOS_ZIP_URL = ("https://github.com/INGEOTEC/AprendizajeComputacional/"
                   "releases/download/datos-v1/delitos.zip")
DELITOS_PASSWORD = b"ingeotec"
DELITOS_TEST_MEMBER = "delitos/delitos_ingeotec_Es_test.json"
DELITOS_TEST_SIZE = 360
DELITOS_LABELS = {1: "delito", 0: "no_delito"}


class DataError(RuntimeError):
    """Data could not be fetched or read."""


def cache_dir() -> Path:
    """``$TEXT_JUDGE_CACHE`` if set, else ``~/.cache/text-judge``; created."""
    env = os.environ.get("TEXT_JUDGE_CACHE")
    path = Path(env) if env else Path.home() / ".cache" / "text-judge"
    path.mkdir(parents=True, exist_ok=True)
    return path


def download(url: str, dest: Path, timeout: float = 60) -> Path:
    """Download ``url`` to ``dest`` atomically; a partial file never sits at ``dest``."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_name = None
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as tmp:
                tmp_name = tmp.name
                while True:
                    chunk = response.read(1 << 16)
                    if not chunk:
                        break
                    tmp.write(chunk)
        os.replace(tmp_name, dest)
        tmp_name = None
    except Exception as exc:  # network, HTTP, disk: all reported the same way
        raise DataError(f"could not download {url}: {exc}") from exc
    finally:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
    return dest


def fetch_delitos(url: str = DELITOS_ZIP_URL) -> Path:
    """Return the cached ``delitos.zip``, downloading it when it is missing."""
    path = cache_dir() / "delitos.zip"
    if path.is_file() and path.stat().st_size > 0:
        return path
    return download(url, path)


def read_delitos_test(path, expected: int = DELITOS_TEST_SIZE) -> list[dict]:
    """Read the Delitos test set in memory; ids are 0-based line positions."""
    try:
        with zipfile.ZipFile(path) as zf:
            raw = zf.read(DELITOS_TEST_MEMBER, pwd=DELITOS_PASSWORD)
    except (OSError, KeyError, RuntimeError, zipfile.BadZipFile) as exc:
        raise DataError(f"could not read {DELITOS_TEST_MEMBER} from {path}: {exc}") from exc

    records = []
    try:
        lines = raw.decode("utf-8").splitlines()
        for line in lines:
            if not line.strip():
                continue
            d = json.loads(line)
            records.append({
                "id": len(records),
                "text": d["text"],
                "gold": DELITOS_LABELS[int(d["klass"])],
            })
    except (UnicodeDecodeError, ValueError, KeyError, TypeError) as exc:
        raise DataError(f"malformed {DELITOS_TEST_MEMBER} in {path}: {exc!r}") from exc
    if len(records) != expected:
        raise DataError(
            f"{DELITOS_TEST_MEMBER} has {len(records)} texts, expected {expected}")
    return records


def read_jsonl_input(path) -> list[dict]:
    """Read a user JSON-lines file with ``id`` and ``text`` (and optional ``gold``)."""
    records, seen = [], set()
    try:
        fh = open(path, encoding="utf-8")
    except OSError as exc:
        raise DataError(f"could not open {path}: {exc}") from exc
    with fh:
        for n, line in enumerate(fh, start=1):
            if not line.strip():
                continue
            where = f"{path}, line {n}"
            try:
                d = json.loads(line)
            except ValueError as exc:
                raise DataError(f"{where}: not valid JSON ({exc})") from exc
            if not isinstance(d, dict):
                raise DataError(f"{where}: expected a JSON object")
            for key in ("id", "text"):
                if key not in d:
                    raise DataError(f"{where}: missing key {key!r}")
            ident, text = d["id"], d["text"]
            if isinstance(ident, bool) or not isinstance(ident, (str, int)):
                raise DataError(f"{where}: 'id' must be a string or an integer")
            if not isinstance(text, str):
                raise DataError(f"{where}: 'text' must be a string")
            if ident in seen:
                raise DataError(f"{where}: repeated id {ident!r}")
            seen.add(ident)
            rec = {"id": ident, "text": text}
            if "gold" in d:
                if not isinstance(d["gold"], str):
                    raise DataError(f"{where}: 'gold' must be a string")
                rec["gold"] = d["gold"]
            records.append(rec)
    return records
