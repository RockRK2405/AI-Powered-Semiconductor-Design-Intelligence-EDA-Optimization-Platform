"""Build the static project site (overview, results, protocols) from the repository's Markdown.

Usage:
  pip install -e ".[site]"
  python scripts/build_site.py --out site [--repo-url URL] [--ref COMMIT]

The site is read-only by design (DECISIONS.md ADR-027):
- HTML and one stylesheet; no JavaScript, forms or API. The app itself (RTL upload, EDA tools)
  is not deployed: it has no authentication and runs tools on uploads (docs/deploy.md).
- Raw HTML in the Markdown is escaped, not passed through.
- Links to pages in the site become .html links. Links to other repository files go to
  ``--repo-url`` at ``--ref`` (default: the current commit); without ``--repo-url`` they become
  plain text.
- Only image files that a page shows are copied.
- ``vercel.json`` sets a strict Content-Security-Policy and other headers.

The output depends only on the Markdown, the images and ``--ref``, so a rebuild is identical.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import posixpath
import re
import shutil
import subprocess
from pathlib import Path

from markdown_it import MarkdownIt
from markdown_it.token import Token

ROOT = Path(__file__).resolve().parents[1]
TOP_PAGES = {"README.md": "index.html", "ARCHITECTURE.md": "architecture.html",
             "DECISIONS.md": "decisions.html"}  # fmt: skip
RESULTS_ORDER = ("d1_v1", "d1_v2", "d2", "rtl", "ppa", "verification", "timing_risk", "decision",
                 "reproduction", "label_quality")  # fmt: skip
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
NAV = (
    ("Overview", "index.html"),
    ("Protocol", "docs/experiments.html"),
    ("Architecture", "architecture.html"),
    ("Decisions", "decisions.html"),
)
CSP = (
    "default-src 'none'; style-src 'self'; img-src 'self'; base-uri 'none'; "
    "form-action 'none'; frame-ancestors 'none'"
)
VERCEL_CONFIG = {
    "cleanUrls": False,
    "trailingSlash": False,
    "headers": [
        {
            "source": "/(.*)",
            "headers": [
                {"key": "Content-Security-Policy", "value": CSP},
                {"key": "X-Content-Type-Options", "value": "nosniff"},
                {"key": "X-Frame-Options", "value": "DENY"},
                {"key": "Referrer-Policy", "value": "no-referrer"},
                {"key": "Permissions-Policy", "value": "camera=(), microphone=(), geolocation=()"},
            ],
        }
    ],
}
_SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")


def pages(root: Path) -> dict[str, str]:
    """Source Markdown (repo-relative) -> output page (site-relative)."""
    out = {src: dst for src, dst in TOP_PAGES.items() if (root / src).is_file()}
    for md in sorted((root / "docs").glob("*.md")):
        out[f"docs/{md.name}"] = f"docs/{md.stem}.html"
    return out


def slug(text: str, seen: dict[str, int]) -> str:
    """GitHub-style heading anchor, made unique within the page."""
    base = re.sub(r"[^\w\- ]", "", text.strip().lower()).replace(" ", "-")
    n = seen.get(base, 0)
    seen[base] = n + 1
    return base if n == 0 else f"{base}-{n}"


def _order(page: str) -> int:
    """Results pages in project order (phases), then anything new at the end."""
    try:
        return RESULTS_ORDER.index(Path(page).stem.removeprefix("results_"))
    except ValueError:
        return len(RESULTS_ORDER)


def _plain(inline: Token) -> str:
    return "".join(c.content for c in inline.children or [] if c.type in ("text", "code_inline"))


class Site:
    def __init__(self, root: Path, out: Path, repo_url: str | None, ref: str) -> None:
        self.root, self.out, self.ref = root, out, ref
        self.repo_url = repo_url.rstrip("/") if repo_url else None
        self.pages = pages(root)
        self.images: set[str] = set()
        self.md = MarkdownIt("commonmark", {"html": False, "linkify": False}).enable(
            ["table", "strikethrough"]
        )

    def target(self, href: str, source: str, *, image: bool = False) -> str | None:
        """Where a link (or image) in ``source`` should point; None to drop the link."""
        if href.startswith("#") or (not image and _SCHEME.match(href)):
            return href
        if image and _SCHEME.match(href):
            return None  # the CSP allows only this site's images
        path, _, frag = href.partition("#")
        rel = posixpath.normpath(posixpath.join(posixpath.dirname(source), path))
        if rel.startswith("..") or rel.startswith("/"):
            return None
        anchor = f"#{frag}" if frag else ""
        if image:
            if Path(rel).suffix.lower() in IMAGE_SUFFIXES and (self.root / rel).is_file():
                self.images.add(rel)
                return f"/{rel}"
            return None
        if rel in self.pages:
            return f"/{self.pages[rel]}{anchor}"
        if self.repo_url and (self.root / rel).exists():
            kind = "tree" if (self.root / rel).is_dir() else "blob"
            return f"{self.repo_url}/{kind}/{self.ref}/{rel}{anchor}"
        return None

    def render(self, source: str) -> tuple[str, str]:
        """(title, body HTML) of one Markdown file."""
        tokens = self.md.parse((self.root / source).read_text(encoding="utf-8"))
        seen: dict[str, int] = {}
        title = source
        for i, tok in enumerate(tokens):
            if tok.type == "heading_open":
                text = _plain(tokens[i + 1])
                tok.attrSet("id", slug(text, seen))
                if tok.tag == "h1" and title == source:
                    title = text
            if tok.type == "inline" and tok.children:
                tok.children = self._links(tok.children, source)
        return title, self.md.renderer.render(tokens, self.md.options, {})

    def _links(self, children: list[Token], source: str) -> list[Token]:
        kept, dropped = [], 0
        for c in children:
            if c.type == "link_open":
                href = self.target(str(c.attrGet("href") or ""), source)
                if href is None:
                    dropped += 1
                    continue
                c.attrSet("href", href)
                if _SCHEME.match(href):
                    c.attrSet("rel", "noopener noreferrer")
            elif c.type == "link_close" and dropped:
                dropped -= 1  # links do not nest
                continue
            elif c.type == "image":
                src = self.target(str(c.attrGet("src") or ""), source, image=True)
                if src is None:
                    c = Token("text", "", 0, content=c.content)  # noqa: PLW2901
                else:
                    c.attrSet("src", src)
                    c.attrSet("loading", "lazy")
            kept.append(c)
        return kept

    def page(self, dst: str, title: str, body: str) -> str:
        results = sorted(((t, d) for s, d in self.pages.items()
                          if (t := self.titles.get(s)) and "/results_" in d),
                         key=lambda td: (_order(td[1]), td[0]))  # fmt: skip
        other = sorted((t, d) for s, d in self.pages.items() if (t := self.titles.get(s))
                       and d.startswith("docs/") and "/results_" not in d)  # fmt: skip

        def link(label: str, d: str) -> str:
            cur = ' aria-current="page"' if d == dst else ""
            return f'<li><a href="/{d}"{cur}>{html.escape(label)}</a></li>'

        top = "".join(link(lbl, d) for lbl, d in NAV if d in self.pages.values())
        if self.repo_url:
            repo = html.escape(self.repo_url)
            top += f'<li><a href="{repo}" rel="noopener noreferrer">Source</a></li>'
        side = (
            '<p class="side-h">Results</p><ul>' + "".join(link(t, d) for t, d in results) + "</ul>"
            '<p class="side-h">Protocols and guides</p><ul>'
            + "".join(link(t, d) for t, d in other)
            + "</ul>"
        )
        commit = html.escape(self.ref[:12])
        return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)} · SiliconAI</title>
<meta name="description" content="SiliconAI: ML for EDA flow cost, PPA and failure diagnosis, tested under pre-registered protocols on real OpenROAD runs.">
<link rel="stylesheet" href="/style.css">
</head>
<body>
<header class="top"><a class="brand" href="/index.html">SiliconAI</a><nav><ul>{top}</ul></nav></header>
<div class="layout">
<aside class="side">{side}</aside>
<main class="doc">
{body}</main>
</div>
<footer class="foot">A static, read-only snapshot of the repository's documentation at commit <code>{commit}</code>. Every number comes from a committed experiment record. The app itself (RTL upload and EDA tools) runs only locally.</footer>
</body>
</html>
"""  # noqa: E501

    def build(self) -> list[str]:
        if self.out.exists():
            shutil.rmtree(self.out)
        self.out.mkdir(parents=True)
        rendered = {src: self.render(src) for src in self.pages}
        self.titles = {src: title for src, (title, _) in rendered.items()}
        written = []
        for src, (title, body) in rendered.items():
            dst = self.pages[src]
            (self.out / dst).parent.mkdir(parents=True, exist_ok=True)
            (self.out / dst).write_text(self.page(dst, title, body), encoding="utf-8")
            written.append(dst)
        missing = self.page("404.html", "Not found", '<h1>Not found</h1>\n<p><a href="/index.html">'
                            "Back to the overview</a></p>\n")  # fmt: skip
        (self.out / "404.html").write_text(missing, encoding="utf-8")
        for rel in sorted(self.images):
            (self.out / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(self.root / rel, self.out / rel)
        shutil.copyfile(Path(__file__).with_name("site_style.css"), self.out / "style.css")
        (self.out / "vercel.json").write_text(json.dumps(VERCEL_CONFIG, indent=2) + "\n")
        return written + ["404.html", *sorted(self.images), "style.css", "vercel.json"]


def current_commit(root: Path) -> str:
    """HEAD, or the commit Vercel is building (its builds may have no .git directory)."""
    if sha := os.environ.get("VERCEL_GIT_COMMIT_SHA"):
        return sha
    out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True,
                         check=True, timeout=30)  # fmt: skip
    return out.stdout.strip()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=ROOT / "site")
    ap.add_argument("--repo-url", help="links to repository files point here (https://...)")
    ap.add_argument("--ref", help="commit the repository links point to (default: HEAD)")
    args = ap.parse_args()
    if args.repo_url and not args.repo_url.startswith("https://"):
        raise SystemExit("--repo-url must be an https:// URL")
    files = Site(ROOT, args.out, args.repo_url, args.ref or current_commit(ROOT)).build()
    print(f"wrote {len(files)} files to {args.out}")


if __name__ == "__main__":
    main()
