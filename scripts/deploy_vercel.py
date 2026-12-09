"""Deploy the static project site (scripts/build_site.py) to Vercel (DECISIONS.md ADR-027).

Usage:
  python scripts/build_site.py
  VERCEL_TOKEN=... python scripts/deploy_vercel.py [--site public] [--project siliconai] [--preview]

Not needed when Vercel deploys from GitHub: the repository's vercel.json serves public/ as is.

- Uploads only the built site: HTML, CSS, images and vercel.json, never the repository.
  Any other file type in --site is refused.
- The token is read from VERCEL_TOKEN (never from the command line, so it stays out of shell
  history) and is sent only to api.vercel.com. ``VERCEL_TEAM_ID`` selects a team, if needed.
- Errors print Vercel's message and HTTP status, never the request headers.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlencode

API = "https://api.vercel.com"
ALLOWED_SUFFIXES = {".html", ".css", ".png", ".jpg", ".jpeg", ".gif", ".webp"}
ALLOWED_NAMES = {"vercel.json"}
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_TOTAL_BYTES = 50 * 1024 * 1024
TIMEOUT_S = 60
POLL_S, POLL_LIMIT_S = 3, 300


class DeployError(RuntimeError):
    pass


def collect(site: Path) -> list[tuple[str, Path, str, int]]:
    """(published path, file, sha1, size) of every file to upload; refuses anything unexpected."""
    files, total = [], 0
    for path in sorted(p for p in site.rglob("*") if p.is_file()):
        rel = path.relative_to(site).as_posix()
        if path.is_symlink() or (path.suffix.lower() not in ALLOWED_SUFFIXES
                                 and path.name not in ALLOWED_NAMES):  # fmt: skip
            raise DeployError(f"refusing to upload {rel}: not a site file")
        data = path.read_bytes()
        if len(data) > MAX_FILE_BYTES:
            raise DeployError(f"refusing to upload {rel}: {len(data)} bytes")
        total += len(data)
        files.append((rel, path, hashlib.sha1(data).hexdigest(), len(data)))  # noqa: S324
    if not any(rel == "index.html" for rel, *_ in files):
        raise DeployError(f"{site} has no index.html: build the site first")
    if total > MAX_TOTAL_BYTES:
        raise DeployError(f"site is {total} bytes, over {MAX_TOTAL_BYTES}")
    return files


class Client:
    def __init__(self, token: str, team: str | None = None) -> None:
        self.token, self.team = token, team

    def call(self, method: str, path: str, body: bytes | dict | None = None,
             headers: dict | None = None) -> dict:  # fmt: skip
        query = f"?{urlencode({'teamId': self.team})}" if self.team else ""
        data = json.dumps(body).encode() if isinstance(body, dict) else body
        hdrs = {"Authorization": f"Bearer {self.token}", **(headers or {})}
        if isinstance(body, dict):
            hdrs["Content-Type"] = "application/json"
        url = API + path + query  # always https://api.vercel.com: path is built here, not input
        req = urllib.request.Request(url, data=data, method=method, headers=hdrs)  # noqa: S310
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:  # noqa: S310
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            try:
                msg = json.loads(exc.read()).get("error", {}).get("message", "")
            except (ValueError, AttributeError):
                msg = ""
            raise DeployError(f"{method} {path}: HTTP {exc.code} {msg}".strip()) from None
        return json.loads(raw) if raw else {}


def deploy(client: Client, site: Path, project: str, *, production: bool = True) -> dict:
    files = collect(site)
    for rel, path, sha, size in files:
        client.call("POST", "/v2/files", path.read_bytes(), {
            "Content-Type": "application/octet-stream", "x-vercel-digest": sha,
            "Content-Length": str(size)})  # fmt: skip
        print(f"uploaded {rel} ({size} bytes)", file=sys.stderr)
    body = {
        "name": project,
        "files": [{"file": rel, "sha": sha, "size": size} for rel, _, sha, size in files],
        "projectSettings": dict.fromkeys(
            ("framework", "buildCommand", "installCommand", "outputDirectory")
        ),
    }
    if production:
        body["target"] = "production"
    dep = client.call("POST", "/v13/deployments?skipAutoDetectionConfirmation=1", body)
    waited = 0
    while dep.get("readyState") not in ("READY", "ERROR", "CANCELED") and waited < POLL_LIMIT_S:
        time.sleep(POLL_S)
        waited += POLL_S
        dep = client.call("GET", f"/v13/deployments/{dep['id']}")
    if dep.get("readyState") != "READY":
        raise DeployError(f"deployment {dep.get('id')} ended as {dep.get('readyState')}")
    return {"id": dep["id"], "url": f"https://{dep['url']}", "aliases": dep.get("alias", []),
            "files": len(files)}  # fmt: skip


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", type=Path, default=Path("public"))
    ap.add_argument("--project", default="siliconai")
    ap.add_argument("--preview", action="store_true", help="a preview, not production")
    args = ap.parse_args()
    token = os.environ.get("VERCEL_TOKEN")
    if not token:
        raise SystemExit("set VERCEL_TOKEN (a Vercel access token)")
    try:
        result = deploy(Client(token, os.environ.get("VERCEL_TEAM_ID")), args.site,
                        args.project, production=not args.preview)  # fmt: skip
    except DeployError as exc:
        raise SystemExit(f"deploy failed: {exc}") from None
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
