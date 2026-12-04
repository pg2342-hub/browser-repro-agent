"""Pick real, reproducible-looking issues from public browser-automation repos.

Code checks only (no model calls): the issue must name a public site, include a
code block, and read like a failure report. Output: data/issues.json with each
issue's full text, so the agent run is reproducible from the saved file.

    python scripts/collect_issues.py --limit 24
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from repro_agent.github_issues import fetch_issue, issue_as_text, search_issues  # noqa: E402
from repro_agent.safety import target_hosts  # noqa: E402

REPOS = ["browser-use/browser-use", "microsoft/playwright", "puppeteer/puppeteer"]
THEMES = {
    "timeouts": "timeout waiting",
    "selectors": "selector not found",
    "navigation": "navigation failed",
    "blocked": "blocked 403",
    "headless": "headless different",
    "frames": "iframe",
    "downloads": "download",
    "popups": "popup new tab",
}
SINCE = "2025-06-01"
SKIP_LABELS = {"feature", "enhancement", "question", "documentation", "type: feature", "feature request"}
FAILURE_WORDS = re.compile(r"\b(error|fail|fails|failed|timeout|timed out|not work|doesn'?t work|broken|blank|stuck|hang|crash|403|denied)\b", re.I)
HAS_CODE = re.compile(r"```")


def candidates() -> list[dict]:
    seen, out = set(), []
    for repo in REPOS:
        for theme, words in THEMES.items():
            q = f"repo:{repo} is:issue created:>{SINCE} {words} http in:body"
            try:
                items = search_issues(q, per_page=30)
            except Exception as exc:
                print(f"search failed {repo} {theme}: {exc}", file=sys.stderr)
                items = []
            time.sleep(2.5)  # search API: 30 requests/minute with a token
            for it in items:
                if it["html_url"] in seen or "pull_request" in it:
                    continue
                seen.add(it["html_url"])
                labels = {l["name"].lower() for l in it.get("labels", [])}
                body = it.get("body") or ""
                if labels & SKIP_LABELS or not HAS_CODE.search(body) or not FAILURE_WORDS.search(body + it["title"]):
                    continue
                hosts = target_hosts(body)
                if not hosts or len(hosts) > 3:
                    continue
                out.append({"url": it["html_url"], "repo": repo, "theme": theme, "hosts": hosts,
                            "created_at": it["created_at"], "comments": it.get("comments", 0)})
    return out


def pick(cands: list[dict], limit: int) -> list[dict]:
    """Round-robin over (repo, theme) so no single repo or failure type dominates; newest first."""
    buckets: dict[tuple, list] = {}
    for c in sorted(cands, key=lambda c: c["created_at"], reverse=True):
        buckets.setdefault((c["repo"], c["theme"]), []).append(c)
    chosen, used_hosts = [], set()
    while len(chosen) < limit and any(buckets.values()):
        for key in sorted(buckets):
            if not buckets[key] or len(chosen) >= limit:
                continue
            c = buckets[key].pop(0)
            if c["hosts"][0] in used_hosts:  # one issue per site keeps the sample varied
                continue
            used_hosts.add(c["hosts"][0])
            chosen.append(c)
    return chosen


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=24)
    ap.add_argument("--out", default="data/issues.json")
    args = ap.parse_args()
    cands = candidates()
    chosen = pick(cands, args.limit)
    issues = []
    for c in chosen:
        issue = fetch_issue(c["url"])
        issue["theme"] = c["theme"]
        issue["target_hosts"] = target_hosts(issue_as_text(issue))
        issues.append(issue)
        time.sleep(0.5)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps({
        "collected_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "repos": REPOS, "since": SINCE, "candidates_seen": len(cands), "issues": issues,
    }, indent=2))
    print(f"{len(cands)} candidates passed the code filter; saved {len(issues)} to {args.out}")


if __name__ == "__main__":
    main()
