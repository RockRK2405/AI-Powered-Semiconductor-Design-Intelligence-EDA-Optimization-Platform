"""Phase 10: the API end to end (upload RTL → predictions with intervals → report → history),
and its security behaviour. Uses a temporary database, never the development one."""

import shutil
from pathlib import Path

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from siliconai.app.api import create_app  # noqa: E402
from siliconai.app.service import AppConfig, Models, Service, render_report_html  # noqa: E402
from siliconai.rtl_intelligence.inputs import Limits  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "tests/data/rtl"
try:
    import pyslang  # noqa: F401

    HAVE_PYSLANG = True
except ImportError:
    HAVE_PYSLANG = False
needs_tools = pytest.mark.skipif(
    not (HAVE_PYSLANG and shutil.which("yosys") and shutil.which("verilator")),
    reason="needs pyslang, yosys and verilator",
)


@pytest.fixture(scope="module")
def models():
    return Models(ROOT)


@pytest.fixture
def client(tmp_path, models):
    limits = Limits(8, 64 * 1024, 128 * 1024)
    svc = Service(AppConfig(tmp_path / "app.sqlite", limits, ("testserver",)), models)
    with TestClient(create_app(svc), raise_server_exceptions=False) as c:
        yield c


def _upload(client, name, data, platform="nangate45", top=None):
    form = {"platform": platform} | ({"top": top} if top else {})
    return client.post("/analyses", files=[("files", (name, data, "text/plain"))], data=form)


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


@needs_tools
def test_upload_rtl_gives_predictions_with_intervals_a_report_and_history(client):
    r = _upload(client, "alu_case.sv", (RTL / "alu_case.sv").read_bytes(), top="alu_case")
    assert r.status_code == 200, r.text
    rep = r.json()
    assert rep["status"] == "ok" and rep["lint"]["verdict"] == "pass" and rep["top"] == "alu_case"
    recs = {x["topic"]: x for x in rep["recommendations"]}
    assert set(recs) == {"memory_request", "time_limit", "area_estimate"}
    for topic in ("memory_request", "time_limit"):
        lo, hi = recs[topic]["interval"]
        assert recs[topic]["status"] == "RECOMMENDED" and 0 < lo <= hi == recs[topic]["value"]
        assert any(e["ref"] == "E9" for e in recs[topic]["evidence"])
    assert recs["area_estimate"]["value"] > 0
    assert rep["features"]["g_cells"] > 0 and "digest" in rep
    # history and both report formats
    listed = client.get("/analyses").json()
    assert [a["id"] for a in listed] == [rep["id"]]
    assert client.get(f"/analyses/{rep['id']}").json() == rep
    html = client.get(f"/analyses/{rep['id']}/report")
    assert html.status_code == 200 and "alu_case" in html.text and "RECOMMENDED" in html.text
    assert "default-src 'none'" in html.headers["content-security-policy"]


@needs_tools
def test_lint_failure_is_reported_without_predictions(client):
    rep = _upload(client, "lint_syntax.v", (RTL / "lint_syntax.v").read_bytes()).json()
    assert rep["status"] == "rejected" and rep["recommendations"] == []
    assert rep["lint"]["errors"] >= 1


@needs_tools
@pytest.mark.parametrize(
    ("platform", "why"),
    [("tsmc3", "no training runs"), ("sky130hd", "outside the sky130hd training range")],
)
def test_outside_the_training_support_everything_abstains(client, platform, why):
    # counter.sv has 28 generic cells; sky130hd's training designs start at 181 (x2 margin)
    rep = _upload(client, "counter.sv", (RTL / "counter.sv").read_bytes(), platform=platform)
    rep = rep.json()
    assert rep["status"] == "ok"
    recs = {x["topic"]: x for x in rep["recommendations"]}
    assert set(recs) == {"memory_request", "time_limit", "area_estimate"}
    assert {x["status"] for x in recs.values()} == {"ABSTAIN"}
    assert all(why in x["text"] for x in recs.values())
    assert recs["area_estimate"]["value"] is None  # no safe fallback for area
    assert recs["memory_request"]["value"] > 0  # the training maximum
    datasets = {e["ref"] for x in recs.values() for e in x["evidence"] if e["kind"] == "dataset"}
    assert len(datasets) == 1 and next(iter(datasets)).count("D1 v2") == 1  # one plain label


@pytest.mark.parametrize(
    ("name", "data", "platform", "code", "detail"),
    [
        ("run.py", b"print('x')", "nangate45", 400, "extension not allowed"),
        ("../evil.v", b"module m; endmodule", "nangate45", 400, "file name not allowed"),
        (
            "m.v",
            b'module m; initial $readmemh("/etc/shadow", x); endmodule',
            "nangate45",
            400,
            "readmem",
        ),
        ("m.v", b"module m; endmodule", "Bad Platform!", 400, "platform"),
        ("m.v", b"x" * (64 * 1024 + 1), "nangate45", 413, "too large"),
    ],
)
def test_bad_uploads_are_refused_with_safe_messages(client, name, data, platform, code, detail):
    r = _upload(client, name, data, platform=platform)
    assert r.status_code == code and detail in r.json()["detail"]
    assert client.get("/analyses").json() == []  # nothing stored


def test_oversized_request_is_refused_before_reading(client):
    r = client.post(
        "/analyses",
        content=b"x",
        headers={
            "content-length": str(10 * 1024 * 1024),
            "content-type": "multipart/form-data; boundary=b",
        },
    )
    assert r.status_code == 413


def test_chunked_upload_without_length_is_refused(client):
    # Starlette would spool a chunked file part to disk in full before any size check
    r = client.post(
        "/analyses",
        content=iter([b"--b\r\n", b"x" * 1024]),
        headers={"content-type": "multipart/form-data; boundary=b"},
    )
    assert r.status_code == 411


def test_cross_site_post_is_refused_but_same_origin_is_not(client):
    evil = {"origin": "http://evil.example"}
    r = client.post(
        "/analyses", files=[("files", ("m.v", b"x"))], data={"platform": "nangate45"}, headers=evil
    )
    assert r.status_code == 403 and client.get("/analyses").json() == []
    same = {"origin": "http://testserver"}
    r = client.post(
        "/analyses", files=[("files", ("m.py", b"x"))], data={"platform": "nangate45"}, headers=same
    )
    assert r.status_code == 400 and "extension not allowed" in r.json()["detail"]


def test_unknown_host_headers_are_refused(client, tmp_path, models):
    # DNS rebinding: a hostile name that resolves to 127.0.0.1
    assert client.get("/health", headers={"host": "rebind.evil.example"}).status_code == 400
    # the default allowlist is local names only
    default = create_app(Service(AppConfig(tmp_path / "d.sqlite"), models))
    with TestClient(default) as c:
        assert c.get("/health").status_code == 400  # Host: testserver
        assert c.get("/health", headers={"host": "127.0.0.1:8000"}).status_code == 200


def test_allowed_hosts_from_env(monkeypatch):
    monkeypatch.setenv("SILICONAI_APP_ALLOWED_HOSTS", "eda.lab.internal, 10.0.0.5")
    assert AppConfig.from_env().allowed_hosts == ("eda.lab.internal", "10.0.0.5")
    monkeypatch.setenv("SILICONAI_APP_ALLOWED_HOSTS", "*")
    with pytest.raises(ValueError, match="not '\\*'"):
        AppConfig.from_env()


def test_busy_server_refuses_instead_of_queueing(client):
    import threading

    client.app.state.service._slots = threading.BoundedSemaphore(1)
    client.app.state.service._slots.acquire()  # another analysis is running
    r = _upload(client, "m.v", b"module m; endmodule")
    assert r.status_code == 503 and r.headers["retry-after"] == "60"
    assert client.get("/analyses").json() == []


def test_unexpected_errors_hide_internals(client, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("secret detail /home/user/private")

    monkeypatch.setattr(client.app.state.service, "analyse", boom)
    r = _upload(client, "m.v", b"module m; endmodule")
    assert r.status_code == 500 and r.json()["detail"] == "internal error"
    assert "secret" not in r.text and len(r.json()["error_id"]) == 12


def test_unknown_or_malformed_ids_are_404(client):
    assert client.get("/analyses/" + "0" * 32).status_code == 404
    assert client.get("/analyses/' OR 1=1 --").status_code == 404
    assert client.get("/analyses/..%2F..%2Fetc/report").status_code == 404


def test_history_survives_its_file_being_deleted(tmp_path):
    from siliconai.app.service import History

    db = tmp_path / "h.sqlite"
    h = History(db)
    db.unlink()
    assert h.list() == [] and h.get("0" * 32) is None


def test_report_html_escapes_every_value():
    rep = {
        "id": "a" * 32,
        "created_at": "now",
        "platform": "<b>p</b>",
        "top": "<script>x</script>",
        "digest": "d",
        "files": ["<img src=x onerror=alert(1)>"],
        "status": "ok",
        "lint": {
            "verdict": "warn",
            "errors": 0,
            "warnings": 1,
            "messages": [
                {"severity": "warning", "code": "W", "file": "f", "line": 1, "message": "<script>"}
            ],
        },
        "features": {"g_cells": 1},
        "recommendations": [],
        "notes": ["<i>n</i>"],
    }
    out = render_report_html(rep)
    assert "<script>" not in out and "<img" not in out and "&lt;script&gt;" in out
