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

"""Offline tests for scripts/license_watch.py: fake GitHub and a fake website.

Every assertion here runs without network access. Run from the repo root:

    python -m tests.test_license_watch
"""
from __future__ import annotations

import base64
import os
import sys
import tempfile
from pathlib import Path
from unittest import mock

import httpx

from dashboard.beaches_data import BEACHES
from scripts import _http
from scripts import license_watch as lw

_REPO = Path(__file__).resolve().parent.parent
_SITE = "https://copy.example"


def _check(condition: bool, message: str) -> None:
    assert condition, message


def _json(payload: object, status: int = 200) -> httpx.Response:
    return httpx.Response(status, json=payload)


def _api(handler) -> _http.Api:
    return _http.Api(_http.make_client(httpx.MockTransport(handler)), sleep=lambda _: None)


class _GitHub:
    """A stand-in GitHub: forks, code search hits, and one record per repository."""

    def __init__(self, forks: list[str], hits: dict[str, list[str]], repos: dict[str, dict]) -> None:
        self.forks, self.hits, self.repos = forks, hits, repos
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == f"/repos/{lw.OWN_REPO}/forks":
            return _json([{"full_name": name} for name in self.forks])
        if path == "/search/code":
            phrase = request.url.params["q"].strip('"')
            return _json({"items": [{"repository": {"full_name": name}} for name in self.hits.get(phrase, [])]})
        name = path.removeprefix("/repos/")
        if name.endswith("/license"):
            text = self.repos.get(name.removesuffix("/license"), {}).get("license_text")
            return _json({"content": base64.b64encode(text.encode()).decode()}) if text is not None else _json({}, 404)
        return _json(self.repos[name]) if name in self.repos else _json({}, 404)


def _github() -> _GitHub:
    return _GitHub(
        forks=["student/descubreplayas", "Reviewed/Fork"],
        hits={
            "Descubre Playas RD": [lw.OWN_REPO, "AcmeTravel/beach-app"],
            "BEACH_TEXT_ES": ["AcmeTravel/beach-app"],
        },
        repos={
            "student/descubreplayas": {
                "owner": {"type": "User"}, "homepage": "", "description": None,
                "license_text": f"# {lw.LICENSE_NAME} 1.0.0",
            },
            "AcmeTravel/beach-app": {
                "owner": {"type": "Organization"}, "homepage": "https://acme.example", "description": "Beach | guide",
                "license_text": "MIT License",
            },
        },
    )


def test_fingerprints_are_still_in_the_repository() -> None:
    files = [path for folder in ("api", "dashboard", "pipeline", "scripts") for path in (_REPO / folder).glob("*.py")]
    source = "\n".join(path.read_text(encoding="utf-8") for path in files if path.name != "license_watch.py")
    for phrase in lw.FINGERPRINTS:
        _check(phrase in source, f"fingerprint no longer in the repository: {phrase}")


def test_page_markers_come_from_the_entrypoint() -> None:
    entrypoint = (_REPO / "docker-entrypoint-dashboard.sh").read_text(encoding="utf-8")
    for marker in lw.PAGE_MARKERS:
        _check(marker in entrypoint, f"the served page no longer carries: {marker}")


def test_allow_list_ignores_comments_and_case() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "allow.txt"
        path.write_text("# header\n\nReviewed/Fork   # fine\n  other/Repo\n", encoding="utf-8")
        _check(lw.load_allowed(path) == {"reviewed/fork", "other/repo"}, "names only, lower case")
        _check(lw.load_allowed(Path(tmp) / "absent.txt") == set(), "a missing file allows nothing")
    _check(lw.load_allowed() == set(), "the shipped allow list starts empty: its examples are comments")


def test_github_check_reports_unreviewed_copies_only() -> None:
    github = _github()
    copies, skipped = lw.find_copies(_api(github), allowed={"reviewed/fork"})
    _check(skipped == [], "every search ran")
    _check([c.repo for c in copies] == ["AcmeTravel/beach-app", "student/descubreplayas"], "own repo and reviewed fork left out")
    company, student = copies
    _check(company.found_by == ['contains "Descubre Playas RD"', 'contains "BEACH_TEXT_ES"'], "every phrase that matched")
    _check(company.licence == "changed" and len(company.signs) == 3, f"company signs: {company.signs}")
    _check(student.found_by == ["fork"] and student.licence == "kept" and student.signs == [], "a plain fork has no signs")
    searched = [r.url.params["q"] for r in github.requests if r.url.path == "/search/code"]
    _check(searched == [f'"{p}"' for p in lw.FINGERPRINTS], "one exact-phrase search per fingerprint")


def test_github_check_handles_missing_licence_and_deleted_repo() -> None:
    github = _GitHub(forks=["gone/repo", "bare/repo"], hits={}, repos={"bare/repo": {"owner": {"type": "User"}}})
    gone, bare = sorted(lw.find_copies(_api(github), allowed=set())[0], key=lambda c: c.repo, reverse=True)
    _check(bare.licence == "missing" and bare.signs == ["the licence file was removed"], "no licence file is a sign")
    _check(gone.repo == "gone/repo" and gone.owner_type == "", "a repository that vanished mid-run does not stop the check")


def test_a_refused_search_is_skipped_and_reported() -> None:
    github = _github()
    refused = lw.FINGERPRINTS[0]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/search/code" and request.url.params["q"] == f'"{refused}"':
            return _json({}, 429)
        return github(request)

    copies, skipped = lw.find_copies(_api(handler), allowed={"reviewed/fork"})
    _check(skipped == [refused], "the refused phrase is named")
    _check([c.repo for c in copies] == ["AcmeTravel/beach-app", "student/descubreplayas"], "the other searches still find the copy")
    report = lw.github_report(copies, skipped)
    _check("refused 1 of the" in report and f"`{refused}`" in report, "the report says what was skipped")
    _check("refused" in lw.github_report([], skipped) and "refused" not in lw.github_report([]), "also when nothing was found")


def test_report_escapes_text_from_other_repositories() -> None:
    copy = lw.Copy("evil/repo", ["fork"], homepage="https://x.example/|<script>", licence="kept")
    report = lw.github_report([copy])
    _check("<script>" not in report and "\\|" in report, "table cell text is escaped")
    _check("No unreviewed" in lw.github_report([]), "an empty report says so")


def test_github_command_exit_codes_and_summary() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        summary, allow = Path(tmp) / "summary.md", Path(tmp) / "allow.txt"
        argv = ["github", "--allow", str(allow), "--summary", str(summary)]
        lines: list[str] = []
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "t0ken"}):
            github = _github()
            code = lw.main(argv, transport=httpx.MockTransport(github), sleep=lambda _: None, out=lines.append)
            _check(code == lw.EXIT_REVIEW and "AcmeTravel/beach-app" in summary.read_text(encoding="utf-8"), "copies: exit 1")
            _check(all(r.headers["Authorization"] == "Bearer t0ken" for r in github.requests), "token sent to GitHub")
            allow.write_text("AcmeTravel/beach-app\nstudent/descubreplayas\nreviewed/fork\n", encoding="utf-8")
            code = lw.main(argv, transport=httpx.MockTransport(_github()), sleep=lambda _: None, out=lines.append)
            _check(code == lw.EXIT_CLEAN, "everything reviewed: exit 0")
            only_forks = httpx.MockTransport(lambda r: _json([]) if r.url.path.endswith("/forks") else _json({}, 429))
            _check(lw.main(argv, transport=only_forks, sleep=lambda _: None, out=lines.append) == lw.EXIT_ERROR, "no search ran: exit 2")
            failing = httpx.MockTransport(lambda _: _json({}, 403))
            _check(lw.main(argv, transport=failing, sleep=lambda _: None, out=lines.append) == lw.EXIT_ERROR, "API refusal: exit 2")
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": ""}):
            _check(lw.main(argv, transport=failing, sleep=lambda _: None, out=lines.append) == lw.EXIT_ERROR, "no token: exit 2")


def _copy_site(request: httpx.Request) -> httpx.Response:
    """A site running an unchanged copy of the dashboard and the API."""
    path = request.url.path
    if path == "/":
        texts = " ".join(beach["description"] for beach in BEACHES[:4])
        return httpx.Response(200, text=f"<html><head>{lw.PAGE_MARKERS[0]}</head><body>{texts}</body></html>")
    if path.startswith(lw.STATIC_URL_PREFIX + "/"):
        local = lw.STATIC_DIR / path.removeprefix(lw.STATIC_URL_PREFIX + "/")
        return httpx.Response(200, content=local.read_bytes())
    if path == "/openapi.json":
        return _json({"info": {"title": lw.API_TITLE}, "paths": {p: {} for p in lw._our_api_paths()}})
    return httpx.Response(404)


def _other_site(request: httpx.Request) -> httpx.Response:
    """An unrelated site that answers every path with its own page."""
    if request.url.path == "/openapi.json":
        return _json({"info": {"title": "Shop API"}, "paths": {"/health": {}, "/beaches": {}}})
    return httpx.Response(200, text="<html><body>Playas del Caribe: hoteles y ofertas</body></html>")


def test_site_check_recognises_a_copy() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return _copy_site(request)

    evidence = lw.check_site(_api(handler), _SITE + "/")
    joined = "\n".join(evidence)
    _check("generator" in joined and "4 of our beach descriptions" in joined, f"page evidence: {evidence}")
    _check(f"serves {lw.STATIC_SAMPLE} of our image files" in joined, f"image evidence: {evidence}")
    _check(f'titled "{lw.API_TITLE}"' in joined and "of our routes" in joined, f"API evidence: {evidence}")
    _check(all("Authorization" not in r.headers for r in requests), "no credentials go to the site")


def test_site_check_clears_an_unrelated_site() -> None:
    _check(lw.check_site(_api(_other_site), _SITE + "/playas") == [], "shared words and two common routes are not evidence")
    _check(lw.check_site(_api(lambda _: httpx.Response(404)), _SITE) == [], "a site with nothing has no evidence")

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    _check(lw.check_site(_api(down), _SITE) == [], "an unreachable site has no evidence")


def test_site_command_exit_codes_and_token_stays_home() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _copy_site(request)

    lines: list[str] = []
    with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "t0ken"}):
        code = lw.main(["site", _SITE + "/"], transport=httpx.MockTransport(handler), sleep=lambda _: None, out=lines.append)
    _check(code == lw.EXIT_REVIEW and "matches this project" in lines[0], "a copy: exit 1")
    _check(seen and all("Authorization" not in r.headers for r in seen), "the GitHub token is never sent to a website")
    code = lw.main(["site", _SITE], transport=httpx.MockTransport(_other_site), sleep=lambda _: None, out=lines.append)
    _check(code == lw.EXIT_CLEAN, "no match: exit 0")
    code = lw.main(["site", "ftp://copy.example"], transport=httpx.MockTransport(_other_site), sleep=lambda _: None, out=lines.append)
    _check(code == lw.EXIT_ERROR, "not a web address: exit 2")


def main() -> int:
    tests = [(name, fn) for name, fn in globals().items() if name.startswith("test_") and callable(fn)]
    for name, test in tests:
        test()
        print(f"  ok {name}")
    print(f"All {len(tests)} licence watch tests passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
