"""Dashboard smoke test with Streamlit's headless AppTest (skips if streamlit is missing)."""

from __future__ import annotations

from pathlib import Path

import pytest

st_testing = pytest.importorskip("streamlit.testing.v1")

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "d1" / "registry"
D2 = ROOT / "data" / "d2" / "d2_v1.manifest.json"


@pytest.mark.skipif(not (DATA / "runs.jsonl").exists(), reason="no committed registry snapshot")
def test_dashboard_renders_from_committed_snapshot(monkeypatch, tmp_path):
    monkeypatch.setenv("SILICONAI_DASHBOARD_DATA", str(DATA))
    monkeypatch.setenv("SILICONAI_APP_DB", str(tmp_path / "app.sqlite"))  # never the dev DB
    app = st_testing.AppTest.from_file(
        str(Path(__file__).resolve().parents[1] / "dashboard" / "app.py"), default_timeout=300
    )
    app.run()
    assert not app.exception, app.exception
    assert app.metric[0].label == "Runs" and int(app.metric[0].value) > 0
    labels = [m.label for m in app.metric]
    assert labels.count("Predicted") == 2  # B1 reference + experimental hybrid
    assert [t.label for t in app.tabs][-2:] == ["Analyse RTL", "History"]
    assert any("No analyses yet" in i.value for i in app.info)  # empty history


@pytest.mark.skipif(not D2.exists(), reason="no frozen D2 corpus")
def test_diagnosis_tab_rules_first_then_unfamiliar(monkeypatch, tmp_path):
    monkeypatch.setenv("SILICONAI_DASHBOARD_DATA", str(DATA))
    monkeypatch.setenv("SILICONAI_APP_DB", str(tmp_path / "app.sqlite"))
    monkeypatch.setenv("SILICONAI_DASHBOARD_D2", str(D2))
    app = st_testing.AppTest.from_file(str(ROOT / "dashboard" / "app.py"), default_timeout=600)
    app.run()
    assert not app.exception, app.exception

    def pick(prefix: str) -> dict:
        box = next(s for s in app.selectbox if s.label == "Run" and "·" in str(s.value))
        box.select(next(o for o in box.options if o.startswith(prefix))).run()
        assert not app.exception, app.exception
        return {m.label: m.value for m in app.metric}

    assert pick("gen_alu · timeout/")["Diagnosis"] == "timeout"  # a rule matched
    assert pick("dynamic_node · syntax_error/")["Diagnosis"] == "unfamiliar"  # SYN frontend
    out = pick("aes · syntax_error/")  # known include artefact: rule says missing_file
    assert out["Diagnosis"] == "missing_file" and app.warning


@pytest.mark.skipif(not (DATA / "runs.jsonl").exists(), reason="no committed registry snapshot")
def test_history_tab_opens_a_stored_report(monkeypatch, tmp_path):
    from siliconai.app.service import NOTES, History

    db = tmp_path / "app.sqlite"
    History(db).add(
        {
            "id": "b" * 32,
            "created_at": "2026-11-29T00:00:00+00:00",
            "platform": "nangate45",
            "top": "m",
            "digest": "d",
            "files": ["m.v"],
            "status": "ok",
            "lint": {"verdict": "pass", "errors": 0, "warnings": 0, "messages": []},
            "features": {"g_cells": 10},
            "recommendations": [],
            "notes": list(NOTES),
        }
    )
    monkeypatch.setenv("SILICONAI_DASHBOARD_DATA", str(DATA))
    monkeypatch.setenv("SILICONAI_APP_DB", str(db))
    app = st_testing.AppTest.from_file(str(ROOT / "dashboard" / "app.py"), default_timeout=300)
    app.run()
    assert not app.exception, app.exception
    assert any("Status: ok" in s.value for s in app.success)
    assert not any("No analyses yet" in i.value for i in app.info)
