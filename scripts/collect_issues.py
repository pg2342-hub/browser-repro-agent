"""Pick real, reproducible issues from public browser-automation repos.

Two stages. Code checks first (free): the issue must name a public site, include
a code block, and read like a failure report. Then one triage call per survivor,
sent as a single Message Batch at half price: can this be tried with read-only
Playwright against a public site? Output: data/issues.json with each issue's
full text and its triage note, so the agent run is reproducible from the file.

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

REPOS = ["browser-use/browser-use", "microsoft/playwright", "puppeteer/puppeteer", "microsoft/playwright-python"]
THEMES = {
    "timeouts": "timeout waiting",
    "selectors": "selector not found",
    "navigation": "navigation failed",
    "blocked": "blocked 403",
    "headless": "headless different",
    "frames": "iframe",
    "downloads": "download",
    "popups": "popup new tab",
    "waits": "networkidle wait",
    "clicks": "click not working",
    "shadow": "shadow dom",
    "cookies": "cookie consent",
}
SINCE = "2025-01-01"
TRIAGE_MODEL = "claude-opus-5-5"
TRIAGE_SCHEMA = {
    "type": "object",
    "properties": {
        "reproducible_on_public_site": {"type": "boolean"},
        "site": {"type": "string"},
        "failure": {"type": "string"},
        "why": {"type": "string"},
    },
    "required": ["reproducible_on_public_site", "site", "failure", "why"],
    "additionalProperties": False,
}
TRIAGE_PROMPT = """You triage bug reports for a support engineer who reproduces browser-automation failures on a cloud browser with read-only Playwright.

Answer reproducible_on_public_site=true only if ALL hold:
- The report is about a page or site behaving unexpectedly under automation (navigation, waits, selectors, frames, dialogs, downloads, popups, blocking, headless differences), not about installing tools, LLM providers, security design, memory leaks, or library internals with no site.
- It names a real public site that anyone can open without logging in, and the failure would show on that site.
- Reproducing it does not need a login, purchase, form that creates something, or solving a CAPTCHA.

site: the public URL to test, or "". failure: the observable symptom in one line. why: one line."""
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


def triage(issues: list[dict]) -> dict:
    """One structured-output call per issue, as a single Message Batch (50% price)."""
    import anthropic
    from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
    from anthropic.types.messages.batch_create_params import Request

    client = anthropic.Anthropic()
    reqs, ids = [], {}
    for n, issue in enumerate(issues):
        cid = f"i{n}"
        ids[cid] = issue["url"]
        reqs.append(Request(custom_id=cid, params=MessageCreateParamsNonStreaming(
            model=TRIAGE_MODEL, max_tokens=2000,
            system=[{"type": "text", "text": TRIAGE_PROMPT, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": issue_as_text(issue)[:9000]}],
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": TRIAGE_SCHEMA}},
        )))
    batch = client.messages.batches.create(requests=reqs)
    while True:
        batch = client.messages.batches.retrieve(batch.id)
        if batch.processing_status == "ended":
            break
        time.sleep(20)
    out, usage = {}, {"in": 0, "out": 0}
    for res in client.messages.batches.results(batch.id):
        if res.result.type != "succeeded":
            continue
        msg = res.result.message
        usage["in"] += msg.usage.input_tokens + (msg.usage.cache_read_input_tokens or 0) + (msg.usage.cache_creation_input_tokens or 0)
        usage["out"] += msg.usage.output_tokens
        text = next((b.text for b in msg.content if b.type == "text"), "{}")
        try:
            out[ids[res.custom_id]] = json.loads(text)
        except json.JSONDecodeError:
            pass
    est = (usage["in"] * 4 + usage["out"] * 20) / 2 / 1e6
    print(f"triage: {len(out)} of {len(issues)} judged, about ${est:.2f} at batch prices")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=24)
    ap.add_argument("--out", default="data/issues.json")
    args = ap.parse_args()
    cands = candidates()
    full = {}
    for c in cands:
        try:
            full[c["url"]] = fetch_issue(c["url"], max_comments=3)
        except Exception as exc:
            print(f"fetch failed {c['url']}: {exc}", file=sys.stderr)
        time.sleep(0.3)
    verdicts = triage([full[c["url"]] for c in cands if c["url"] in full])
    passed = [c for c in cands if verdicts.get(c["url"], {}).get("reproducible_on_public_site")]
    chosen = pick(passed, args.limit)
    issues = []
    for c in chosen:
        issue = full[c["url"]]
        issue["theme"] = c["theme"]
        issue["triage"] = verdicts[c["url"]]
        issue["target_hosts"] = target_hosts(issue_as_text(issue))
        issues.append(issue)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps({
        "collected_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "repos": REPOS, "since": SINCE, "candidates_seen": len(cands), "passed_triage": len(passed),
        "triage_model": TRIAGE_MODEL, "issues": issues,
    }, indent=2))
    print(f"{len(cands)} passed the code filter, {len(passed)} passed triage; saved {len(issues)} to {args.out}")


if __name__ == "__main__":
    main()
