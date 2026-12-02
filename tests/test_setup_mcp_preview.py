"""Regression: dry-run must never read or expose credentials."""
import importlib.util
import sys
from pathlib import Path


def test_dry_run_metadata_only(tmp_path, monkeypatch, capsys):
    path = Path(__file__).resolve().parents[1] / "scripts" / "setup_mcp.py"
    spec = importlib.util.spec_from_file_location("setup_mcp_preview", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for name in ("Exa_apikey.txt", "FREDAPIkey.txt"):
        (tmp_path / name).write_text("synthetic-sensitive-marker", encoding="utf-8")
    existing = tmp_path / "existing.json"
    existing.write_text("synthetic-existing-marker", encoding="utf-8")
    def forbidden(*args, **kwargs):
        raise AssertionError("dry-run must not read or build credential config")
    monkeypatch.setattr(module, "extract_key", forbidden)
    monkeypatch.setattr(module, "build_servers", forbidden)
    monkeypatch.setattr(module.json, "load", forbidden)
    monkeypatch.setattr(sys, "argv", [
        "setup_mcp.py", "--dry-run", "--desktop", str(tmp_path), "--out", str(existing)
    ])
    module.main()
    out = capsys.readouterr().out
    assert "metadata-only" in out
    assert "exa" in out
    assert "FRED_API_KEY" in out
    assert "synthetic-sensitive-marker" not in out
    assert "synthetic-existing-marker" not in out
    assert existing.read_text(encoding="utf-8") == "synthetic-existing-marker"
