"""Preflight uses local fixtures and never sends a provider request."""

import json
import sys

import pytest

from tools import check_local


def test_offline_check(tmp_path, monkeypatch):
    from simplecadapi.editor import server

    monkeypatch.setattr(server, "DIST_DIR", tmp_path)
    with pytest.raises(ValueError, match="npm"):
        check_local.assets(tmp_path)
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text(
        '<script src="/assets/main.js"></script><link href="/assets/index.css">'
    )
    (tmp_path / "assets/main.js").write_text("test")
    with pytest.raises(ValueError, match="npm"):
        check_local.assets(tmp_path)
    (tmp_path / "assets/index.css").write_text("test")
    report = check_local.inspect("https://example.com/v1", "fixture")
    assert report["provider_contacted"] is False
    assert report["modeling_skill"]["target"] == "localagent"
    assert "assembly-product-build" in report["modeling_skill"]["workflows"]
    assert report["source"] == "src/simplecadapi/__init__.py"
    assert "example.com" not in json.dumps(report)


@pytest.mark.parametrize("suffix", ["responses", "chat/completions/"])
def test_endpoint_error(suffix, monkeypatch, capsys):
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "doctor",
            "--base",
            "https://example.com/private/" + suffix,
            "--model",
            "test",
        ],
    )
    assert check_local.main() == 1
    error = capsys.readouterr().err
    assert "Remove" in error and "private" not in error


def test_newer_marimo_gives_actionable_warning(monkeypatch):
    version = check_local.importlib.metadata.version
    monkeypatch.setattr(
        check_local.importlib.metadata,
        "version",
        lambda name: "0.26.1" if name == "marimo" else version(name),
    )
    monkeypatch.setattr(check_local, "assets", lambda directory: [])
    report = check_local.inspect()
    assert report["marimo"] == "0.26.1"
    assert "marimo==0.25.2" in report["warnings"][0]
