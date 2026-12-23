# Copyright 2026 Ayesha Yege
#
# Licensed under the PolyForm Noncommercial License 1.0.0. You may use,
# modify and share this file for noncommercial purposes only. Commercial
# use requires a separate written licence from the copyright holder.
#
#     https://polyformproject.org/licenses/noncommercial/1.0.0
#
# The software is provided "as is", without any warranty or condition.
# See LICENSE for the full terms and NOTICE for how to ask for a
# commercial licence.
#
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0

"""Find copies of this project, so the author can check each one against the licence.

Two checks:

    python -m scripts.license_watch github          # public copies on GitHub
    python -m scripts.license_watch site <url>      # is this website running our app or data?

`github` searches public code for text that only this project contains, lists the
forks, and reports every copy that is not in `.github/license-watch-allow.txt`.
It reads a token from GITHUB_TOKEN, which code search requires.

`site` fetches one page and a few fixed paths from the same host, and reports what
matches: our page tags, our beach descriptions, our image files, our API.

Neither check can tell whether a use is commercial. They find copies and print the
signs worth a closer look (a company account, a deployed site, a removed licence).
Deciding is the author's job. Private repositories and sites that have rewritten
the text and images are not visible to either check.

Exit codes: 0 nothing to review, 1 something to review, 2 the check could not run.
"""
from __future__ import annotations

import argparse
import base64
import binascii
import hashlib
import html
import json
import logging
import os
import re
import sys
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote, urlsplit

import httpx

from scripts import _http

logger = logging.getLogger(__name__)

_REPO = Path(__file__).resolve().parent.parent
ALLOW_FILE = _REPO / ".github" / "license-watch-allow.txt"
STATIC_DIR = _REPO / "dashboard" / "static"
API_SOURCE = _REPO / "api" / "main.py"

OWN_REPO = "Ayege/descubreplayas"
GITHUB_API = "https://api.github.com"
LICENSE_NAME = "PolyForm Noncommercial License"

# Text that only this project contains. Each was checked against GitHub code search
# and matched this repository alone. tests/test_license_watch.py checks that every
# one is still in the repository, so a rename cannot silently blind the search.
FINGERPRINTS = (
    "Descubre Playas RD",
    "DescubrePlayasRD/1.0",
    "beach_from_map_click",
    "forecast_zones_and_beaches",
    "BEACH_TEXT_ES",
    "Classic palm-lined white-sand beach on the Coconut Coast",
)

# GitHub allows 10 code searches a minute with a personal token. It refuses the
# Actions token far more often and at no steady rate, so a search that keeps being
# refused is skipped and reported, not fatal: a whole copy of the project contains
# every fingerprint, so one search that runs is enough to find it.
SEARCH_DELAY_S = 10.0
GITHUB_DELAY_S = 0.5
PAGE_SIZE = 100
MAX_FORK_PAGES = 10
HTTP_NOT_FOUND = 404

# Tags docker-entrypoint-dashboard.sh writes into the page every visitor receives.
PAGE_MARKERS = (
    '<meta name="generator" content="Descubre Playas RD">',
    '<meta name="author" content="Ayesha Yege">',
    "Guía de 55 playas de República Dominicana con alertas de sargazo en tiempo real",
    "Descubre Playas RD",
)
API_TITLE = "Sargassum Early Warning API"
STATIC_URL_PREFIX = "/app/static"
STATIC_SAMPLE = 6
SITE_DELAY_S = 0.5
MAX_PAGE_BYTES = 4 * 1024 * 1024
MAX_IMAGE_BYTES = 2 * 1024 * 1024
# Below these a match is more likely chance than a copy.
MIN_SHARED_TEXTS = 3
MIN_SHARED_API_PATHS = 5

EXIT_CLEAN, EXIT_REVIEW, EXIT_ERROR = 0, 1, 2


# --------------------------------------------------------------------------- GitHub


@dataclass
class Copy:
    """One public repository that holds some of this project."""

    repo: str
    found_by: list[str] = field(default_factory=list)
    owner_type: str = ""
    homepage: str = ""
    description: str = ""
    licence: str = "unknown"  # kept | changed | missing | unknown

    @property
    def signs(self) -> list[str]:
        """Reasons to look at this copy first. None of them proves commercial use."""
        signs = []
        if self.owner_type == "Organization":
            signs.append("owned by an organisation account")
        if self.homepage:
            signs.append(f"links to a website: {self.homepage}")
        if self.licence == "changed":
            signs.append("the licence file was replaced")
        if self.licence == "missing":
            signs.append("the licence file was removed")
        return signs


def load_allowed(path: Path = ALLOW_FILE) -> set[str]:
    """Repositories the author has already reviewed, one `owner/name` per line."""
    if not path.is_file():
        return set()
    lines = (line.split("#", 1)[0].strip() for line in path.read_text(encoding="utf-8").splitlines())
    return {line.lower() for line in lines if line}


def _not_found(status: int, _body: bytes) -> bool:
    return status == HTTP_NOT_FOUND


def search_code(api: _http.Api, phrase: str) -> set[str]:
    """Repositories whose public code contains the exact phrase."""
    payload = _http.get_json(
        api, f"{GITHUB_API}/search/code", {"q": f'"{phrase}"', "per_page": PAGE_SIZE}, delay=SEARCH_DELAY_S,
    )
    items = payload.get("items")
    if not isinstance(items, list):
        raise _http.FetchError("code search returned no item list")
    return {item["repository"]["full_name"] for item in items}


def list_forks(api: _http.Api) -> set[str]:
    forks: set[str] = set()
    for page in range(1, MAX_FORK_PAGES + 1):
        url = f"{GITHUB_API}/repos/{OWN_REPO}/forks?per_page={PAGE_SIZE}&page={page}"
        body, _ = _http.get_bytes(api, url, GITHUB_DELAY_S, _http.MAX_RESPONSE_BYTES)
        batch = json.loads(body)
        if not isinstance(batch, list):
            raise _http.FetchError("fork list is not a JSON list")
        forks.update(fork["full_name"] for fork in batch)
        if len(batch) < PAGE_SIZE:
            break
    return forks


def _licence_state(api: _http.Api, repo: str) -> str:
    payload = _http.get_json(api, f"{GITHUB_API}/repos/{repo}/license", no_match=_not_found, delay=GITHUB_DELAY_S)
    if not payload:
        return "missing"
    try:
        text = base64.b64decode(payload.get("content", "")).decode("utf-8", "replace")
    except (binascii.Error, ValueError):
        return "unknown"
    return "kept" if LICENSE_NAME in text else "changed"


def describe(api: _http.Api, copy: Copy) -> Copy:
    """Fill in who owns the copy, where it points, and what happened to the licence."""
    info = _http.get_json(api, f"{GITHUB_API}/repos/{copy.repo}", no_match=_not_found, delay=GITHUB_DELAY_S)
    owner = info.get("owner")
    copy.owner_type = owner.get("type", "") if isinstance(owner, dict) else ""
    copy.homepage = (info.get("homepage") or "").strip()
    copy.description = (info.get("description") or "").strip()
    copy.licence = _licence_state(api, copy.repo)
    return copy


def find_copies(
    api: _http.Api, allowed: set[str], fingerprints: Sequence[str] = FINGERPRINTS,
) -> tuple[list[Copy], list[str]]:
    """Every public copy that is neither this repository nor on the allow list,
    and the fingerprints GitHub would not search for.
    """
    found: dict[str, Copy] = {}
    skipped: list[str] = []

    def note(repo: str, reason: str) -> None:
        key = repo.lower()
        if key == OWN_REPO.lower() or key in allowed:
            return
        found.setdefault(key, Copy(repo)).found_by.append(reason)

    for repo in sorted(list_forks(api)):
        note(repo, "fork")
    for phrase in fingerprints:
        try:
            repos = search_code(api, phrase)
        except _http.FetchError as exc:
            logger.warning("github: search for %r skipped (%s)", phrase, exc)
            skipped.append(phrase)
            continue
        for repo in sorted(repos):
            note(repo, f'contains "{phrase}"')
    if fingerprints and len(skipped) == len(fingerprints):
        raise _http.FetchError("GitHub refused every code search")
    return [describe(api, copy) for _, copy in sorted(found.items())], skipped


def _cell(text: str) -> str:
    """Text from someone else's repository, made safe for one Markdown table cell."""
    return html.escape(text.replace("|", "\\|").replace("\n", " "))[:200]


def _skipped_note(skipped: Sequence[str]) -> str:
    if not skipped:
        return ""
    return (
        f"\nGitHub refused {len(skipped)} of the {len(FINGERPRINTS)} code searches this run "
        f"({', '.join(f'`{phrase}`' for phrase in skipped)}). The others ran, and a whole copy "
        "contains every phrase. Add a `LICENSE_WATCH_TOKEN` secret to stop the refusals.\n"
    )


def github_report(copies: Sequence[Copy], skipped: Sequence[str] = ()) -> str:
    if not copies:
        return "## Licence watch\n\nNo unreviewed public copies on GitHub.\n" + _skipped_note(skipped)
    lines = [
        "## Licence watch",
        "",
        f"{len(copies)} public copies on GitHub have not been reviewed.",
        "",
        "A copy is allowed if its use is noncommercial and it kept the licence and the",
        "`Required Notice` line. This list cannot tell whether a use is commercial: open each",
        "one and decide. Then add it to `.github/license-watch-allow.txt` to stop the alert.",
        "",
        "| Repository | Found by | Licence file | Look closer because |",
        "| --- | --- | --- | --- |",
    ]
    for copy in copies:
        lines.append(
            f"| https://github.com/{_cell(copy.repo)} | {_cell('; '.join(copy.found_by))} "
            f"| {copy.licence} | {_cell('; '.join(copy.signs)) or '—'} |"
        )
    return "\n".join(lines) + "\n" + _skipped_note(skipped)


def run_github(api: _http.Api, allow_file: Path, summary: Path | None, out: Callable[[str], object]) -> int:
    copies, skipped = find_copies(api, load_allowed(allow_file))
    report = github_report(copies, skipped)
    out(report)
    if summary is not None:
        with summary.open("a", encoding="utf-8") as handle:
            handle.write(report)
    return EXIT_REVIEW if copies else EXIT_CLEAN


# --------------------------------------------------------------------------- website


def _our_texts() -> list[str]:
    """The hand-written beach descriptions, in English and Spanish."""
    from dashboard.beaches_data import BEACHES  # noqa: PLC0415 - only the site check needs the dataset
    from dashboard.beaches_i18n import BEACH_TEXT_ES  # noqa: PLC0415

    texts = [beach["description"] for beach in BEACHES]
    texts += [text["description"] for text in BEACH_TEXT_ES.values() if text.get("description")]
    return texts


def _our_api_paths() -> set[str]:
    return set(re.findall(r'@app\.(?:get|post)\(\s*"([^"]+)"', API_SOURCE.read_text(encoding="utf-8")))


def _static_sample(limit: int = STATIC_SAMPLE) -> list[Path]:
    """A fixed, small sample of the image files the dashboard serves."""
    files = sorted(path for path in STATIC_DIR.rglob("*") if path.is_file() and not path.name.startswith("."))
    return files[:: max(1, len(files) // limit)][:limit] if files else []


def _fetch(api: _http.Api, url: str, max_bytes: int) -> bytes | None:
    """The body, or None when the site does not serve this URL."""
    try:
        return _http.get_bytes(api, url, SITE_DELAY_S, max_bytes)[0]
    except (_http.FetchError, httpx.HTTPError) as exc:
        logger.info("site: %s not available (%s)", url, exc)
        return None


def _page_evidence(page: str, texts: Iterable[str]) -> list[str]:
    evidence = [f"page contains our tag or name: {marker}" for marker in PAGE_MARKERS if marker in page]
    shared = sum(1 for text in texts if text in page)
    if shared >= MIN_SHARED_TEXTS:
        evidence.append(f"page contains {shared} of our beach descriptions word for word")
    return evidence


def _api_evidence(body: bytes) -> list[str]:
    try:
        spec = json.loads(body)
    except ValueError:
        return []
    if not isinstance(spec, dict):
        return []
    evidence = []
    info = spec.get("info")
    if isinstance(info, dict) and info.get("title") == API_TITLE:
        evidence.append(f'API is titled "{API_TITLE}"')
    paths = spec.get("paths")
    shared = _our_api_paths() & set(paths) if isinstance(paths, dict) else set()
    if len(shared) >= MIN_SHARED_API_PATHS:
        evidence.append(f"API has {len(shared)} of our routes")
    return evidence


def check_site(api: _http.Api, url: str) -> list[str]:
    """What on this website matches this project. An empty list means nothing found."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError(f"not a web address: {url}")
    origin = f"{parts.scheme}://{parts.netloc}"

    evidence: list[str] = []
    page = _fetch(api, url, MAX_PAGE_BYTES)
    if page is not None:
        evidence += _page_evidence(html.unescape(page.decode("utf-8", "replace")), _our_texts())

    matched = 0
    for path in _static_sample():
        relative = quote(path.relative_to(STATIC_DIR).as_posix())
        body = _fetch(api, f"{origin}{STATIC_URL_PREFIX}/{relative}", MAX_IMAGE_BYTES)
        if body is not None and hashlib.sha256(body).digest() == hashlib.sha256(path.read_bytes()).digest():
            matched += 1
    if matched:
        evidence.append(f"serves {matched} of our image files, byte for byte, at our paths")

    spec = _fetch(api, f"{origin}/openapi.json", MAX_PAGE_BYTES)
    if spec is not None:
        evidence += _api_evidence(spec)
    return evidence


def run_site(api: _http.Api, url: str, out: Callable[[str], object]) -> int:
    evidence = check_site(api, url)
    if not evidence:
        out(f"Nothing on {url} matches this project.")
        out("A site that rewrote the text and re-encoded the images would not match.")
        return EXIT_CLEAN
    out(f"{url} matches this project in {len(evidence)} ways:")
    for line in evidence:
        out(f"  - {line}")
    out("This shows the site uses the project. Whether the use is commercial is for you to judge.")
    return EXIT_REVIEW


# --------------------------------------------------------------------------- command line


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Find copies of this project to check against the licence.")
    commands = parser.add_subparsers(dest="command", required=True)
    github = commands.add_parser("github", help="list unreviewed public copies on GitHub")
    github.add_argument("--allow", type=Path, default=ALLOW_FILE, help="file of reviewed repositories")
    github.add_argument("--summary", type=Path, default=None, help="also append the report to this file")
    site = commands.add_parser("site", help="check whether a website runs this app or uses its data")
    site.add_argument("url")
    return parser


def main(
    argv: Sequence[str] | None = None,
    transport: httpx.BaseTransport | None = None,
    sleep: Callable[[float], None] | None = None,
    out: Callable[[str], object] = print,
) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    client = _http.make_client(transport)
    api = _http.Api(client, sleep) if sleep else _http.Api(client)
    try:
        with client:
            if args.command == "site":
                # No token here: this client talks to a site we do not trust.
                client.follow_redirects = True
                return run_site(api, args.url, out)
            token = os.environ.get("GITHUB_TOKEN", "").strip()
            if not token:
                out("Set GITHUB_TOKEN: GitHub code search needs a token.")
                return EXIT_ERROR
            client.headers["Authorization"] = f"Bearer {token}"
            client.headers["Accept"] = "application/vnd.github+json"
            summary = args.summary or (Path(os.environ["GITHUB_STEP_SUMMARY"]) if os.environ.get("GITHUB_STEP_SUMMARY") else None)
            return run_github(api, args.allow, summary, out)
    except (_http.FetchError, httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        out(f"The check could not run: {exc}")
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
