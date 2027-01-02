#!/usr/bin/env python3
"""Record today's star counts for every repo card in docs/index.html.

Appends (or refreshes) one row in data/stars.json:
    {"repos": ["owner/name", ...], "days": [["YYYY-MM-DD", [count, ...]], ...]}

The row's list is aligned with `repos` by index. Repos added later are appended
to `repos`; older day rows are padded with nulls so every row lines up.

Run daily from .github/workflows/star-snapshot.yml. Locally:
    GITHUB_TOKEN=$(gh auth token) python3 scripts/snapshot_stars.py
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HTML = ROOT / "docs" / "index.html"
DATA = ROOT / "data" / "stars.json"
KEEP_DAYS = 730  # keep roughly two years of history
API = "https://api.github.com/repos/{}"


def list_repos() -> list:
    html = HTML.read_text(encoding="utf-8")
    found = re.findall(r'<a class="card"[^>]*href="https://github\.com/([^/"]+/[^/"]+)"', html)
    repos = []
    for repo in found:
        if repo not in repos:
            repos.append(repo)
    if not repos:
        raise SystemExit("no repo cards found in docs/index.html")
    return repos


def fetch_stars(repo: str, token: str) -> int:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "repo-picks-star-snapshot",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = "Bearer " + token
    last_err = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(API.format(repo), headers=headers)
            with urllib.request.urlopen(req, timeout=30) as resp:
                payload = json.load(resp)
            return int(payload["stargazers_count"])
        except (urllib.error.URLError, urllib.error.HTTPError, KeyError, ValueError, TimeoutError) as err:
            last_err = err
            if attempt < 2:
                time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"failed to fetch {repo}: {last_err}")


def dumps(data: dict) -> str:
    """Pretty-enough JSON: one day per line so daily commits have small diffs."""
    out = ["{", '  "repos": ' + json.dumps(data["repos"], ensure_ascii=False, separators=(",", ":")) + ",", '  "days": [']
    days = data["days"]
    for i, (day, row) in enumerate(days):
        out.append("    " + json.dumps([day, row], ensure_ascii=False, separators=(",", ":")) + ("," if i < len(days) - 1 else ""))
    out.append("  ]")
    out.append("}")
    return "\n".join(out) + "\n"


def main() -> int:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    now = datetime.now(timezone.utc)
    today = now.date().isoformat()

    repos = list_repos()
    if DATA.exists():
        data = json.loads(DATA.read_text(encoding="utf-8"))
    else:
        data = {"repos": [], "days": []}
    data.setdefault("repos", [])
    data.setdefault("days", [])

    # Register newly picked repos, padding older rows so indexes stay aligned.
    added = [r for r in repos if r not in data["repos"]]
    if added:
        data["repos"].extend(added)
        width = len(data["repos"])
        for _, row in data["days"]:
            if len(row) < width:
                row.extend([None] * (width - len(row)))

    counts = [fetch_stars(repo, token) for repo in data["repos"]]
    if len(counts) != len(data["repos"]):
        raise SystemExit("internal error: count/repo length mismatch")

    rows = data["days"]
    existing = next((row for day, row in rows if day == today), None)
    if existing is None:
        rows.append([today, counts])
    elif existing == counts:
        print(f"star snapshot {today}: unchanged ({len(counts)} repos)")
        return 0
    else:
        existing[:] = counts
    rows.sort(key=lambda pair: pair[0])

    # Drop history older than KEEP_DAYS.
    cutoff = (now - timedelta(days=KEEP_DAYS)).date().isoformat()
    rows[:] = [pair for pair in rows if pair[0] >= cutoff]

    DATA.parent.mkdir(parents=True, exist_ok=True)
    DATA.write_text(dumps(data), encoding="utf-8")
    print(f"star snapshot {today}: {len(counts)} repos, {sum(counts):,} stars, {len(rows)} day(s) recorded")
    return 0


if __name__ == "__main__":
    sys.exit(main())
