#!/usr/bin/env python3
"""Reject unsafe source markup and unexpected network loads in a built site."""

from __future__ import annotations

import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse


REPO_ROOT = Path(__file__).resolve().parents[1]
SITE_HOST = "docs.salvium.network"
ACTIVE_SOURCE = re.compile(
    r"<(?:script|iframe|object|embed)\b|\bon[a-z]+\s*=|javascript\s*:|data\s*:\s*text/html",
    re.IGNORECASE,
)
SENSITIVE_NAMES = re.compile(
    r"(^|/)(?:\.env(?:\..*)?|\.git(?:/|$)|.*\.(?:pem|key|p12|pfx))$",
    re.IGNORECASE,
)
RETIRED_SETTINGS = re.compile(
    r"x\.com/salvium_io|(?:[a-z0-9-]+\.)?salvium\.io|salvium\.github\.io|"
    r"discord\.gg/(?:salvium|gvbyNQQ86p)",
    re.IGNORECASE,
)


class SiteParser(HTMLParser):
    def __init__(self, page_url: str, page: Path) -> None:
        super().__init__(convert_charrefs=True)
        self.page_url = page_url
        self.page = page
        self.errors: list[str] = []
        self.inline_script = False
        self.script_text: list[str] = []

    def _external(self, value: str) -> bool:
        parsed = urlparse(urljoin(self.page_url, value))
        return parsed.scheme in {"http", "https"} and parsed.netloc != SITE_HOST

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {key.lower(): value or "" for key, value in attrs}
        tag = tag.lower()

        if tag in {"iframe", "object", "embed"}:
            self.errors.append(f"disallowed <{tag}> element")

        if tag == "script":
            source = values.get("src")
            if source and self._external(source):
                self.errors.append(f"external script source: {source}")
            self.inline_script = not bool(source)
            self.script_text = []

        if tag == "img":
            source = values.get("src", "")
            if source and not source.startswith("data:") and self._external(source):
                self.errors.append(f"external image source: {source}")

        if tag == "link":
            relations = set(values.get("rel", "").lower().split())
            if relations & {"stylesheet", "preload", "modulepreload", "icon", "manifest"}:
                href = values.get("href", "")
                if href and self._external(href):
                    self.errors.append(f"external linked resource: {href}")

        if tag == "form":
            action = values.get("action", "")
            if action and self._external(action):
                self.errors.append(f"external form action: {action}")

        if values.get("target", "").lower() == "_blank":
            relations = set(values.get("rel", "").lower().split())
            if not {"noopener", "noreferrer"}.issubset(relations):
                self.errors.append("target=_blank link lacks rel=noopener noreferrer")

        for name in values:
            if name.startswith("on"):
                self.errors.append(f"inline event handler: {name}")

    def handle_data(self, data: str) -> None:
        if self.inline_script:
            self.script_text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "script" and self.inline_script:
            script = "".join(self.script_text).lower()
            if "googletagmanager" in script or "google-analytics" in script:
                self.errors.append("analytics loader present")
            self.inline_script = False
            self.script_text = []


def fail(errors: list[str]) -> None:
    for error in errors:
        print(f"ERROR: {error}", file=sys.stderr)
    raise SystemExit(1)


def main() -> None:
    site = Path(sys.argv[1] if len(sys.argv) > 1 else "site").resolve()
    errors: list[str] = []

    for source_root in (REPO_ROOT / "docs", REPO_ROOT / "overrides"):
        for source in source_root.rglob("*"):
            if source.is_symlink():
                errors.append(f"source symlink: {source.relative_to(REPO_ROOT)}")
            if source.is_file() and source.suffix.lower() in {".md", ".html", ".htm"}:
                text = source.read_text(encoding="utf-8", errors="replace")
                if ACTIVE_SOURCE.search(text):
                    errors.append(f"active markup in source: {source.relative_to(REPO_ROOT)}")

    if not site.is_dir():
        errors.append(f"site directory does not exist: {site}")
        fail(errors)

    files = [path for path in site.rglob("*") if path.is_file()]
    if len(files) > 10_000:
        errors.append(f"unexpected generated file count: {len(files)}")
    if sum(path.stat().st_size for path in files) > 250_000_000:
        errors.append("generated site exceeds 250 MB")

    cname = site / "CNAME"
    if not cname.is_file() or cname.read_text(encoding="utf-8").strip() != SITE_HOST:
        errors.append("CNAME is missing or incorrect")
    if not (site / "index.html").is_file() or not (site / "sitemap.xml").is_file():
        errors.append("required site entry points are missing")

    for path in site.rglob("*"):
        relative = path.relative_to(site).as_posix()
        if path.is_symlink():
            errors.append(f"generated symlink: {relative}")
        if SENSITIVE_NAMES.search(relative):
            errors.append(f"sensitive generated filename: {relative}")

    for page in site.rglob("*.html"):
        relative = page.relative_to(site).as_posix()
        page_url = urljoin(f"https://{SITE_HOST}/", relative)
        parser = SiteParser(page_url, page)
        text = page.read_text(encoding="utf-8", errors="replace")
        parser.feed(text)
        for message in parser.errors:
            errors.append(f"{relative}: {message}")
        if RETIRED_SETTINGS.search(text):
            errors.append(f"{relative}: retired domain or community link")

    if errors:
        fail(errors)
    print(f"Verified {len(files)} generated files under {site}")


if __name__ == "__main__":
    main()
