"""Static project site (scripts/build_site.py) and its Vercel deploy (scripts/deploy_vercel.py)."""

from __future__ import annotations

import importlib
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
REPO = "https://github.com/example/siliconai"


def _script(name: str):
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        return importlib.import_module(name)
    finally:
        sys.path.pop(0)


@pytest.fixture
def build_site():
    pytest.importorskip("markdown_it")
    return _script("build_site")


def _toy_repo(root: Path) -> Path:
    (root / "docs/img").mkdir(parents=True)
    (root / "src").mkdir()
    (root / "src/x.py").write_text("x = 1\n")
    (root / "docs/img/a.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (root / "README.md").write_text(
        "# Toy\n\n<script>alert(1)</script>\n\n"
        "[results](docs/results_x.md#part-two) · [code](src/x.py) · [outside](../../etc/passwd) "
        "· [web](https://example.org)\n\n![shot](docs/img/a.png) ![remote](https://example.org/a.png)\n"
    )
    (root / "docs/results_x.md").write_text(
        "# Results X\n\n## Part two\n\n## Part two\n\n[back](../README.md)\n\n"
        "| a | b |\n|---|---|\n| 1 | 2 |\n"
    )
    return root


def test_site_escapes_html_and_rewrites_links(tmp_path, build_site):
    root = _toy_repo(tmp_path / "repo")
    out = tmp_path / "site"
    build_site.Site(root, out, REPO, "abc123").build()
    index = (out / "index.html").read_text()
    assert "<script" not in index and "&lt;script&gt;" in index
    assert 'href="/docs/results_x.html#part-two"' in index
    assert f'href="{REPO}/blob/abc123/src/x.py"' in index
    assert "etc/passwd" not in index and ">outside<" not in index and "outside" in index
    assert 'src="/docs/img/a.png"' in index and (out / "docs/img/a.png").is_file()
    assert "example.org/a.png" not in index  # the CSP allows only this site's images
    page = (out / "docs/results_x.html").read_text()
    assert 'id="part-two"' in page and 'id="part-two-1"' in page  # unique anchors
    assert 'href="/index.html"' in page and "<table>" in page


def test_site_without_repo_url_keeps_repo_links_as_text(tmp_path, build_site):
    root = _toy_repo(tmp_path / "repo")
    build_site.Site(root, tmp_path / "site", None, "abc123").build()
    index = (tmp_path / "site/index.html").read_text()
    assert "src/x.py" not in index and "code" in index and "github.com" not in index


def test_site_build_is_deterministic(tmp_path, build_site):
    root = _toy_repo(tmp_path / "repo")
    a, b = tmp_path / "a", tmp_path / "b"
    build_site.Site(root, a, REPO, "abc123").build()
    build_site.Site(root, b, REPO, "abc123").build()
    files = sorted(p.relative_to(a) for p in a.rglob("*") if p.is_file())
    assert files == sorted(p.relative_to(b) for p in b.rglob("*") if p.is_file())
    assert all((a / f).read_bytes() == (b / f).read_bytes() for f in files)


def test_real_site_is_static_and_self_contained(tmp_path, build_site):
    out = tmp_path / "site"
    written = build_site.Site(ROOT, out, REPO, "0" * 40).build()
    assert "index.html" in written and "docs/results_label_quality.html" in written
    for md in (ROOT / "docs").glob("*.md"):
        assert (out / f"docs/{md.stem}.html").is_file()
    for page in out.rglob("*.html"):
        text = page.read_text()
        assert not re.search(r"<(script|form|iframe|object|embed)\b", text, re.I), page
        assert " style=" not in text  # the CSP forbids inline styles
        for ref in re.findall(r'(?:href|src)="(/[^"#]*)', text):
            assert (out / ref.lstrip("/")).is_file(), f"{page.name}: broken {ref}"
    csp = json.loads((out / "vercel.json").read_text())["headers"][0]["headers"][0]
    assert csp["key"] == "Content-Security-Policy" and "default-src 'none'" in csp["value"]
    assert "unsafe" not in csp["value"] and "script-src" not in csp["value"]


def test_deploy_refuses_anything_but_site_files(tmp_path):
    deploy = _script("deploy_vercel")
    site = tmp_path / "site"
    site.mkdir()
    with pytest.raises(deploy.DeployError, match="no index.html"):
        deploy.collect(site)
    (site / "index.html").write_text("<p>hi</p>")
    (site / "vercel.json").write_text("{}")
    assert [f[0] for f in deploy.collect(site)] == ["index.html", "vercel.json"]
    (site / ".env").write_text("SECRET=1")
    with pytest.raises(deploy.DeployError, match=r"refusing to upload \.env"):
        deploy.collect(site)
    (site / ".env").unlink()
    (site / "link.html").symlink_to(tmp_path / "elsewhere.html")
    (tmp_path / "elsewhere.html").write_text("x")
    with pytest.raises(deploy.DeployError, match="link.html"):
        deploy.collect(site)


def test_deploy_uploads_then_creates_and_waits(tmp_path, monkeypatch):
    deploy = _script("deploy_vercel")
    site = tmp_path / "site"
    (site / "docs").mkdir(parents=True)
    (site / "index.html").write_text("<p>hi</p>")
    (site / "docs/a.html").write_text("<p>a</p>")
    calls = []

    class Fake(deploy.Client):
        def call(self, method, path, body=None, headers=None):
            calls.append((method, path, body, headers))
            if path.startswith("/v13/deployments?"):
                return {"id": "dpl_1", "readyState": "BUILDING", "url": "x.vercel.app"}
            if path == "/v13/deployments/dpl_1":
                return {"id": "dpl_1", "readyState": "READY", "url": "x.vercel.app",
                        "alias": ["siliconai.vercel.app"]}  # fmt: skip
            return {}

    monkeypatch.setattr(deploy.time, "sleep", lambda s: None)
    result = deploy.deploy(Fake("t"), site, "siliconai")
    assert result["url"] == "https://x.vercel.app" and result["aliases"] == ["siliconai.vercel.app"]
    uploads = [c for c in calls if c[1] == "/v2/files"]
    assert len(uploads) == 2 and all(len(c[3]["x-vercel-digest"]) == 40 for c in uploads)
    create = next(c for c in calls if c[1].startswith("/v13/deployments?"))
    assert calls.index(create) > calls.index(uploads[-1])  # files first
    body = create[2]
    assert body["target"] == "production" and body["name"] == "siliconai"
    assert {f["file"] for f in body["files"]} == {"index.html", "docs/a.html"}


def test_deploy_reports_vercel_errors_without_headers(monkeypatch):
    deploy = _script("deploy_vercel")
    import io
    import urllib.error

    def refuse(req, timeout):
        raise urllib.error.HTTPError(
            req.full_url, 403, "Forbidden", {},
            io.BytesIO(b'{"error": {"message": "The request is missing an authentication token"}}'),
        )  # fmt: skip

    monkeypatch.setattr(deploy.urllib.request, "urlopen", refuse)
    with pytest.raises(deploy.DeployError) as err:
        deploy.Client("secret-token").call("GET", "/v2/user")
    assert "HTTP 403" in str(err.value) and "secret-token" not in str(err.value)


def test_committed_public_site_is_up_to_date(tmp_path, build_site):
    """public/ is what Vercel serves; rebuild it (python scripts/build_site.py) after doc edits."""
    fresh = tmp_path / "public"
    build_site.Site(ROOT, fresh, build_site.REPO_URL, build_site.REF).build()
    committed = ROOT / "public"
    names = sorted(p.relative_to(fresh).as_posix() for p in fresh.rglob("*") if p.is_file())
    assert names == sorted(
        p.relative_to(committed).as_posix() for p in committed.rglob("*") if p.is_file()
    ), "public/ has stale or missing files: run python scripts/build_site.py"
    stale = [n for n in names if (fresh / n).read_bytes() != (committed / n).read_bytes()]
    assert not stale, f"public/ is out of date ({stale[:3]}): run python scripts/build_site.py"


def test_vercel_serves_only_the_prebuilt_site_with_its_headers(build_site):
    cfg = json.loads((ROOT / "vercel.json").read_text())
    assert cfg["framework"] is None and cfg["outputDirectory"] == "public"
    assert cfg["buildCommand"].startswith("echo ") and cfg["installCommand"].startswith("echo ")
    assert cfg["headers"] == build_site.VERCEL_CONFIG["headers"]
