"""Build docs/index.html from the latest runs/<stamp>/results.json."""
from __future__ import annotations

import html
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = "browser-repro-agent"
CSS = (ROOT / "scripts" / "starter.css").read_text()

OUTSIDE = {"bot_protection", "auth_or_session_required", "page_changed_since_report"}
CAUSE_LABEL = {
    "bot_protection": "Bot protection",
    "selector_or_timing": "Selector or timing",
    "page_changed_since_report": "Page changed since report",
    "framework_or_library_bug": "Library bug",
    "browser_env_difference": "Browser environment",
    "auth_or_session_required": "Needs a logged-in session",
    "user_code_error": "Error in the user's script",
    "not_enough_info": "Not enough to go on",
}
OUTCOME = {
    "fixed": ("Working script verified", "Reproduced, and a corrected script ran clean in the same browser"),
    "outside": ("Outside the script", "Cause is the site, not the code: bot check, login wall or a changed page"),
    "repro": ("Reproduced", "Failure shown, cause named, no verified fix"),
    "no": ("Not reproduced", "Could not trigger it, or the issue did not say enough"),
}


def outcome(r: dict) -> str:
    v = r.get("verdict") or {}
    if v.get("fix_verified"):
        return "fixed"
    if v.get("cause") in OUTSIDE and v.get("reproduced") in ("yes", "partly"):
        return "outside"
    if v.get("reproduced") in ("yes", "partly") and v.get("repro_ran"):
        return "repro"
    return "no"


def e(x) -> str:
    return html.escape(str(x if x is not None else ""))


def latest() -> dict:
    """Every saved run merged, newest result per issue, limited to the current issue set."""
    runs = sorted((ROOT / "runs").glob("*/results.json"))
    if not runs:
        sys.exit("no runs yet")
    current = {i["url"] for i in json.loads((ROOT / "data" / "issues.json").read_text())["issues"]}
    by_url, model = {}, None
    for path in runs:
        d = json.loads(path.read_text())
        model = d.get("model", model)
        for r in d["results"]:
            if r["issue"]["url"] in current:
                by_url[r["issue"]["url"]] = r
    order = [i["url"] for i in json.loads((ROOT / "data" / "issues.json").read_text())["issues"]]
    return {"model": model, "results": [by_url[u] for u in order if u in by_url]}


def funnel_svg(n_total, n_ran, n_repro, n_fixed) -> str:
    rows = [("Issues picked", n_total), ("Repro ran on a cloud browser", n_ran),
            ("Failure shown, fully or in part", n_repro), ("Working script verified", n_fixed)]
    w, bar_h, gap, label_w = 640, 30, 14, 220
    h = len(rows) * (bar_h + gap)
    parts = [f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="Funnel from issues picked to working scripts verified" class="funnel">']
    for i, (label, n) in enumerate(rows):
        y = i * (bar_h + gap)
        bw = 0 if not n_total else (w - label_w - 60) * n / n_total
        fill = "var(--green)" if i == 3 else "var(--ink)" if i == 0 else "var(--ink-2)"
        parts.append(f'<text x="0" y="{y + 20}" class="fl">{e(label)}</text>')
        parts.append(f'<rect x="{label_w}" y="{y}" width="{bw:.1f}" height="{bar_h}" rx="6" fill="{fill}"/>')
        parts.append(f'<text x="{label_w + bw + 10:.1f}" y="{y + 20}" class="fn">{n}</text>')
    parts.append("</svg>")
    return "".join(parts)


def build() -> str:
    data = latest()
    res = [r for r in data["results"] if "verdict" in r]
    errs = [r for r in data["results"] if "verdict" not in r]
    for r in res:
        r["_o"] = outcome(r)
    n = len(res)
    count = Counter(r["_o"] for r in res)
    ran = sum(1 for r in res if r["verdict"].get("repro_ran"))
    repro = sum(1 for r in res if r["verdict"].get("reproduced") in ("yes", "partly") and r["verdict"].get("repro_ran"))
    fixed = count["fixed"]
    causes = Counter(r["verdict"].get("cause") for r in res)
    spend = sum(r.get("cost_usd", 0) for r in data["results"])
    refused = sum(r["verdict"].get("refused_runs", 0) for r in res)
    meta = json.loads((ROOT / "data" / "issues.json").read_text())
    cands, kept = meta.get("candidates_seen"), meta.get("passed_triage")
    triage_cost = "0.89"  # printed by collect_issues.py in the collection run log

    tiles = []
    for i, r in enumerate(res, 1):
        v, iss = r["verdict"], r["issue"]
        tiles.append(
            f'<button type="button" class="tile o-{r["_o"]}" data-i="{i}" data-cause="{e(v.get("cause"))}" '
            f'aria-label="{e(iss["repo"])} issue {iss["number"]}: {e(OUTCOME[r["_o"]][0])}">'
            f'<span class="tr">{e(iss["repo"].split("/")[0])} #{iss["number"]}</span>'
            f'<span class="tt">{e(iss["title"][:70])}</span>'
            f'<span class="tc">{e(CAUSE_LABEL.get(v.get("cause"), v.get("cause")))}</span></button>')

    details = []
    for i, r in enumerate(res, 1):
        v, iss = r["verdict"], r["issue"]
        fix = (f'<h4>Script that ran clean</h4><pre><code>{e(v.get("fix_code"))}</code></pre>'
               f'<p>{e(v.get("fix_summary"))}</p>') if v.get("fix_verified") else (
               f'<h4>Suggested change (not run)</h4><p>{e(v.get("fix_summary"))}</p>' if v.get("fix_summary") else "")
        details.append(f'''<article class="det" id="d{i}" hidden>
<p class="dm"><a href="{e(iss["url"])}">{e(iss["repo"])} #{iss["number"]}</a> · opened {e(iss["created_at"][:10])} · {e(iss["state"])} · hosts: {e(", ".join(r.get("target_hosts", [])) or "none")}</p>
<h3>{e(iss["title"])}</h3>
<div class="dg"><div><span class="k">Outcome</span><b>{e(OUTCOME[r["_o"]][0])}</b></div><div><span class="k">Cause</span><b>{e(CAUSE_LABEL.get(v.get("cause"), v.get("cause")))}</b></div><div><span class="k">Confidence</span><b>{e(v.get("confidence"))}</b></div><div><span class="k">Browser runs</span><b>{v.get("runs", 0)}</b></div><div><span class="k">Model cost</span><b>${r.get("cost_usd", 0):.2f}</b></div></div>
<h4>What the browser showed</h4><p>{e(v.get("symptom_observed"))}</p>
<h4>Evidence</h4><pre class="ev">{e(v.get("evidence"))}</pre>
<h4>Repro</h4><pre><code>{e(v.get("repro_code"))}</code></pre>
{fix}
<h4>Reply drafted for the issue</h4><blockquote>{e(v.get("customer_reply"))}</blockquote>
<h4>Product signal</h4><p>{e(v.get("product_signal"))}</p>
</article>''')

    seg = ['<button type="button" role="radio" aria-checked="true" data-c="all">All&nbsp; <span>%d</span></button>' % n]
    for c, k in causes.most_common():
        seg.append(f'<button type="button" role="radio" aria-checked="false" data-c="{e(c)}">{e(CAUSE_LABEL.get(c, c))}&nbsp; <span>{k}</span></button>')

    signals = "".join(
        f'<li><b>{e(CAUSE_LABEL.get(r["verdict"].get("cause")))}</b>: {e(r["verdict"].get("product_signal"))} '
        f'<a href="{e(r["issue"]["url"])}" class="n">#{r["issue"]["number"]}</a></li>'
        for r in res if r["verdict"].get("product_signal"))
    cause_rows = "".join(
        f'<tr><td>{e(CAUSE_LABEL.get(c, c))}</td><td class="n">{k}</td><td class="n">{sum(1 for r in res if r["verdict"].get("cause") == c and r["_o"] == "fixed")}</td></tr>'
        for c, k in causes.most_common())
    full = sum(1 for r in res if r["verdict"].get("reproduced") == "yes")
    part = sum(1 for r in res if r["verdict"].get("reproduced") == "partly")
    summary = " ".join(
        f'<span class="sb o-{o}"><b>{count[o]}</b> {e(OUTCOME[o][0].lower())}'
        + (f' ({full} fully reproduced, {part} in part)' if o == "fixed" else "") + '</span>'
        for o in OUTCOME if count[o])

    page = f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Browser issue repro agent</title>
<meta name="description" content="An agent reproduced {repro} of {n} real browser-automation bug reports on locked-down cloud browsers and verified a working fix for {fixed}.">
<style>{CSS}
.board{{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px;padding:20px 24px}}
.tile{{all:unset;cursor:pointer;display:grid;gap:6px;padding:12px 14px;border-radius:12px;border:1.5px solid var(--rule);background:var(--paper);min-height:96px;align-content:start}}
.tile:focus-visible,.tile[aria-current=true]{{box-shadow:0 0 0 2px var(--ink)}}
.tile .tr{{font:400 12px/1 var(--mono);color:var(--ink-2)}}
.tile .tt{{font-size:14px;line-height:1.35}}
.tile .tc{{font:500 12px/1.2 var(--mono)}}
.o-fixed{{background:var(--green-wash);border-color:var(--green)}}
.o-fixed .tc{{color:var(--green-deep)}}
.o-repro{{border-color:var(--ink)}}
.o-outside{{background:repeating-linear-gradient(135deg,var(--paper) 0 6px,#ecebe7 6px 8px);border-color:var(--ink-2)}}
.o-no{{color:var(--ink-2)}}
.tile[hidden]{{display:none}}
.sumbar{{display:flex;flex-wrap:wrap;gap:8px 18px;padding:14px 24px;border-top:1px solid var(--rule);font-size:14px}}
.sb{{display:inline-flex;gap:6px;align-items:baseline;padding:4px 10px;border-radius:999px;border:1.5px solid var(--rule)}}
.sb b{{font:300 20px/1 var(--serif)}}
.detwrap{{padding:0 24px 22px}}
.det{{border-top:1px solid var(--rule);padding-top:18px}}
.det h3{{font:300 24px/1.25 var(--serif);margin:6px 0 14px}}
.det h4{{font:500 13px/1.3 var(--sans);margin:18px 0 6px}}
.det pre{{white-space:pre-wrap;word-break:break-word;font-size:12.5px;max-height:320px;overflow:auto}}
.det blockquote{{margin:0;padding:12px 16px;border:1px solid var(--rule);border-radius:12px;background:var(--paper);font-size:15px}}
.dm{{font-size:13px;color:var(--ink-2);margin:0}}
.dg{{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:10px}}
.dg .k{{display:block;font:400 12px/1.2 var(--mono);color:var(--ink-2)}}
.dg b{{font:300 19px/1.3 var(--serif)}}
.funnel{{width:100%;max-width:640px;height:auto;margin:8px 0 0}}
.funnel .fl{{font:400 14px var(--sans);fill:var(--ink)}}
.funnel .fn{{font:300 20px var(--serif);fill:var(--ink);font-variant-numeric:tabular-nums}}
.signals li{{margin:0 0 10px;font-size:15px}}
</style></head><body><main>
<div class="head">
<h1>Browser issue repro agent</h1>
<p class="lead">An agent that takes a real bug report about a browser automation, reproduces it on a cloud browser locked to the sites the report names, names the cause, and counts a fix as verified only when the corrected script runs clean. The same tools ship as an MCP server for a support engineer's own assistant.</p>
</div>

<section class="verdict" aria-labelledby="board-h">
  <div class="vhead"><h2 id="board-h">{n} real issues from public browser-automation repos</h2><p>A script counts as verified only when <b>that exact code ran clean in the same browser</b></p></div>
  <div class="sumbar">{summary}</div>
  <div class="board" id="board">{"".join(tiles)}</div>
  <div class="legend"><span><i class="pass"></i>Working script verified</span><span><i class="fail"></i>Reproduced, no verified script</span><span><i style="background:repeating-linear-gradient(135deg,#fff 0 3px,#bbb 3px 4px);border-color:#888"></i>Outside the script</span><span><i style="border-color:var(--rule)"></i>Not reproduced</span><span>Select a tile to read the repro, evidence and drafted reply.</span></div>
  <div class="detwrap">{"".join(details)}</div>
</section>

<div class="layout">
<div class="content">
  <h2 id="why">Why start with the repro</h2>
  <p class="point">Most automation tickets arrive as a paragraph and a stack trace. The slow part is getting from that to a browser showing the same failure, on the same site, so the cause is a fact instead of a guess. Doing that first, every time, is what makes the reply useful and the pattern counts trustworthy.</p>

  <h2 id="funnel">From report to working fix</h2>
  {funnel_svg(n, ran, repro, fixed)}
  <p class="note">{refused} snippets were refused by the safety checks before reaching a browser. One tried a login page; the other five only read the browser's user agent to log its version, so that rule was too strict and now blocks only attempts to change the browser's identity.{" " + str(len(errs)) + " issues errored before a verdict." if errs else ""}</p>

  <h2 id="patterns">What keeps breaking</h2>
  <div class="seg" role="radiogroup" aria-label="Filter the board by cause">{"".join(seg)}</div>
  <div class="scroll"><table class="t"><thead><tr><th>Cause</th><th>Issues</th><th>Script verified</th></tr></thead><tbody>{cause_rows}</tbody></table></div>
  <h3 style="font:300 22px/1.2 var(--serif);margin:28px 0 10px">Product and docs signals, one per issue</h3>
  <ul class="signals">{signals}</ul>

  <h2 id="how">How it works</h2>
  <p class="point">A code filter picks issues that name a public site, include code and describe a failure. For each one the agent gets one cloud browser whose network allowlist holds only the hosts in the issue. It writes Playwright JavaScript that runs inside the browser's VM, never on the runner. Every snippet passes a read-only check first. The harness, not the model, decides whether a fix is verified.</p>
</div>
<aside class="side" aria-label="About this build">
  <nav aria-label="On this page"><a href="#board-h">Every issue</a><a href="#why">Why start with the repro</a><a href="#funnel">From report to working fix</a><a href="#patterns">What keeps breaking</a><a href="#how">How it works</a></nav>
  <div><h3>Data</h3><p>Real public GitHub issues from browser-use, Playwright, Playwright for Python and Puppeteer. {cands} passed a code filter, a batched Claude triage kept {kept} that could be tried on a public site without logging in, and the newest {n} across repos and failure types are in data/issues.json. Browsers ran on Kernel; the agent ran on {e(data.get("model"))}. Nothing is synthetic, except two issues whose sites could not be reached in the browser, where the agent rebuilt the markup. Model spend: ${spend:.2f} for the agent, ${triage_cost} for triage.</p></div>
  <div><h3>Run it yourself</h3><p>Needs ANTHROPIC_API_KEY and KERNEL_API_KEY.</p><pre>pip install anthropic kernel
python scripts/collect_issues.py
python run.py</pre><p>As an MCP server:</p><pre>python -m repro_agent.mcp_server</pre></div>
  <div><a class="pill" href="https://github.com/pg2342-hub/{REPO}">Code on GitHub</a></div>
</aside>
</div>
</main>
<script>
const tiles=[...document.querySelectorAll('.tile')];
tiles.forEach(t=>t.addEventListener('click',()=>{{
 tiles.forEach(x=>x.setAttribute('aria-current',String(x===t)));
 document.querySelectorAll('.det').forEach(d=>d.hidden=d.id!=='d'+t.dataset.i);
}}));
const seg=[...document.querySelectorAll('.seg button')];
seg.forEach(b=>b.addEventListener('click',()=>{{
 seg.forEach(x=>x.setAttribute('aria-checked',String(x===b)));
 tiles.forEach(t=>t.hidden=!(b.dataset.c==='all'||t.dataset.cause===b.dataset.c));
}}));
const first=document.querySelector('.tile.o-fixed')||tiles[0]; first&&first.click();
</script></body></html>'''
    return page


def main() -> None:
    out = ROOT / "docs" / "index.html"
    out.parent.mkdir(exist_ok=True)
    out.write_text(build(), encoding="utf-8")
    subprocess.run([sys.executable, str(ROOT / "scripts" / "demo_chrome.py"), str(out), "--repo", REPO], check=True)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
