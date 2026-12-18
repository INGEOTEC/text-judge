import pytest

from text_judge import cli
from text_judge.data import DataError


def test_fetch_delitos_ok(monkeypatch, capsys):
    monkeypatch.setattr(cli.data, "fetch_delitos", lambda: "/cache/delitos.zip")
    monkeypatch.setattr(cli.data, "read_delitos_test", lambda path: [{}] * 360)
    assert cli.main(["fetch-delitos"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out == ["/cache/delitos.zip", "360 test texts"]


def test_fetch_delitos_error(monkeypatch, capsys):
    def fail():
        raise DataError("could not download x")

    monkeypatch.setattr(cli.data, "fetch_delitos", fail)
    assert cli.main(["fetch-delitos"]) == 2
    captured = capsys.readouterr()
    assert captured.err.startswith("error: ")
    assert "could not download x" in captured.err
    assert captured.out == ""


def test_no_subcommand_exits_non_zero(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main([])
    assert exc.value.code != 0
    assert "usage" in capsys.readouterr().err.lower()
