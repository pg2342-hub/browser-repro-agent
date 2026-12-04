"""Read public GitHub issues (stdlib only, token optional)."""
from __future__ import annotations

import json
import os
import re
import urllib.request

API = "https://api.github.com"
ISSUE_URL_RE = re.compile(r"github\.com/([\w.-]+)/([\w.-]+)/issues/(\d+)")


def _get(path: str):
    req = urllib.request.Request(API + path, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "browser-repro-agent",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def parse_issue_url(url: str) -> tuple[str, str, int]:
    m = ISSUE_URL_RE.search(url)
    if not m:
        raise ValueError(f"not a GitHub issue URL: {url}")
    return m.group(1), m.group(2), int(m.group(3))


def fetch_issue(url: str, max_comments: int = 6) -> dict:
    owner, repo, num = parse_issue_url(url)
    issue = _get(f"/repos/{owner}/{repo}/issues/{num}")
    comments = []
    if issue.get("comments"):
        for c in _get(f"/repos/{owner}/{repo}/issues/{num}/comments?per_page={max_comments}"):
            comments.append({"author": c["user"]["login"], "body": (c.get("body") or "")[:2500]})
    return {
        "url": issue["html_url"],
        "repo": f"{owner}/{repo}",
        "number": num,
        "title": issue["title"],
        "state": issue["state"],
        "created_at": issue["created_at"],
        "labels": [l["name"] for l in issue.get("labels", [])],
        "body": (issue.get("body") or "")[:8000],
        "comments": comments,
    }


def search_issues(query: str, per_page: int = 50, page: int = 1) -> list[dict]:
    from urllib.parse import quote

    data = _get(f"/search/issues?q={quote(query)}&per_page={per_page}&page={page}")
    return data.get("items", [])


def issue_as_text(issue: dict) -> str:
    parts = [f"# {issue['title']}", f"{issue['url']} ({issue['state']}, opened {issue['created_at'][:10]})",
             "", issue["body"]]
    for c in issue.get("comments", []):
        parts += ["", f"--- comment by {c['author']} ---", c["body"]]
    return "\n".join(parts)
