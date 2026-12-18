import io
import json
import urllib.error
import zipfile

import pytest

from text_judge import data
from text_judge.data import (DELITOS_TEST_MEMBER, DataError, cache_dir, download,
                             fetch_delitos, read_delitos_test, read_jsonl_input)


def make_zip(path, rows):
    # zipfile cannot write encrypted archives; reading with a pwd works on
    # unencrypted members, so this exercises the real code.
    lines = "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(DELITOS_TEST_MEMBER, lines)
    return path


ROWS = [
    {"text": "Me robaron el celular", "klass": 1, "annotations": [1, 1, 0], "id": "a"},
    {"text": "Qué bonito día", "klass": 0, "annotations": [0, 0, 0], "id": "b"},
    {"text": "Asaltaron la tienda", "klass": 1, "annotations": [1, 1, 1], "id": "c"},
    {"text": "Odio el tráfico", "klass": 0, "annotations": [0, 0, 1], "id": "d"},
]


def test_cache_dir_env(tmp_path, monkeypatch):
    target = tmp_path / "somewhere" / "cache"
    monkeypatch.setenv("TEXT_JUDGE_CACHE", str(target))
    assert cache_dir() == target
    assert target.is_dir()


def test_cache_dir_default(tmp_path, monkeypatch):
    monkeypatch.delenv("TEXT_JUDGE_CACHE")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    assert cache_dir() == tmp_path / "home" / ".cache" / "text-judge"


def test_read_delitos_test(tmp_path):
    path = make_zip(tmp_path / "d.zip", ROWS)
    before = sorted(p.name for p in tmp_path.iterdir())
    records = read_delitos_test(path, expected=4)
    assert records == [
        {"id": 0, "text": "Me robaron el celular", "gold": "delito"},
        {"id": 1, "text": "Qué bonito día", "gold": "no_delito"},
        {"id": 2, "text": "Asaltaron la tienda", "gold": "delito"},
        {"id": 3, "text": "Odio el tráfico", "gold": "no_delito"},
    ]
    assert sorted(p.name for p in tmp_path.iterdir()) == before  # nothing written


def test_read_delitos_test_wrong_count(tmp_path):
    path = make_zip(tmp_path / "d.zip", ROWS)
    with pytest.raises(DataError):
        read_delitos_test(path, expected=5)


def test_read_delitos_test_bad_zip(tmp_path):
    bad = tmp_path / "bad.zip"
    bad.write_bytes(b"not a zip")
    with pytest.raises(DataError):
        read_delitos_test(bad, expected=4)


def test_download_ok(tmp_path, monkeypatch):
    seen = {}

    def fake_urlopen(url, timeout=None):
        seen["url"], seen["timeout"] = url, timeout
        return io.BytesIO(b"payload")

    monkeypatch.setattr(data.urllib.request, "urlopen", fake_urlopen)
    dest = tmp_path / "out" / "file.bin"
    assert download("http://example.invalid/x", dest, timeout=5) == dest
    assert dest.read_bytes() == b"payload"
    assert seen == {"url": "http://example.invalid/x", "timeout": 5}
    assert [p.name for p in dest.parent.iterdir()] == ["file.bin"]


def test_download_failure_leaves_nothing(tmp_path, monkeypatch):
    def fake_urlopen(url, timeout=None):
        raise urllib.error.URLError("no network")

    monkeypatch.setattr(data.urllib.request, "urlopen", fake_urlopen)
    dest = tmp_path / "dl" / "file.bin"
    with pytest.raises(DataError, match="http://example.invalid/x"):
        download("http://example.invalid/x", dest)
    assert list(dest.parent.iterdir()) == []


def test_download_failure_mid_stream_leaves_nothing(tmp_path, monkeypatch):
    class Broken(io.BytesIO):
        def read(self, n=-1):
            raise OSError("connection reset")

    monkeypatch.setattr(data.urllib.request, "urlopen", lambda url, timeout=None: Broken(b"x"))
    dest = tmp_path / "dl" / "file.bin"
    with pytest.raises(DataError):
        download("http://example.invalid/x", dest)
    assert list(dest.parent.iterdir()) == []


def test_fetch_delitos_uses_cache(monkeypatch):
    cached = cache_dir() / "delitos.zip"
    cached.write_bytes(b"something")

    def boom(*a, **k):
        raise AssertionError("network used")

    monkeypatch.setattr(data.urllib.request, "urlopen", boom)
    assert fetch_delitos() == cached


def test_fetch_delitos_downloads_when_missing(monkeypatch):
    monkeypatch.setattr(data.urllib.request, "urlopen",
                        lambda url, timeout=None: io.BytesIO(b"zipbytes"))
    path = fetch_delitos()
    assert path == cache_dir() / "delitos.zip"
    assert path.read_bytes() == b"zipbytes"


def test_fetch_delitos_failure_leaves_no_zip(monkeypatch):
    def fake_urlopen(url, timeout=None):
        raise urllib.error.URLError("down")

    monkeypatch.setattr(data.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(DataError):
        fetch_delitos()
    assert list(cache_dir().iterdir()) == []


def test_fetch_delitos_empty_file_is_redownloaded(monkeypatch):
    (cache_dir() / "delitos.zip").write_bytes(b"")
    monkeypatch.setattr(data.urllib.request, "urlopen",
                        lambda url, timeout=None: io.BytesIO(b"new"))
    assert fetch_delitos().read_bytes() == b"new"


def write_lines(tmp_path, text):
    p = tmp_path / "in.jsonl"
    p.write_text(text, encoding="utf-8")
    return p


def test_read_jsonl_valid(tmp_path):
    p = write_lines(tmp_path, '{"id": 1, "text": "hola"}\n\n'
                              '{"id": "b", "text": "adiós", "gold": "x"}\n')
    assert read_jsonl_input(p) == [
        {"id": 1, "text": "hola"},
        {"id": "b", "text": "adiós", "gold": "x"},
    ]


@pytest.mark.parametrize("content, lineno", [
    ('{"id": 1, "text": "ok"}\n{"text": "no id"}\n', "line 2"),
    ('{"id": 1, "text": "ok"}\n{"id": 2}\n', "line 2"),
    ('{"id": 1, "text": "ok"}\n{"id": 1, "text": "again"}\n', "line 2"),
    ('{"id": 1, "text": "ok"}\nnot json\n', "line 2"),
    ('{"id": 1, "text": 5}\n', "line 1"),
    ('[1, 2]\n', "line 1"),
])
def test_read_jsonl_errors(tmp_path, content, lineno):
    with pytest.raises(DataError, match=lineno):
        read_jsonl_input(write_lines(tmp_path, content))


def test_read_jsonl_missing_file(tmp_path):
    with pytest.raises(DataError):
        read_jsonl_input(tmp_path / "nope.jsonl")
