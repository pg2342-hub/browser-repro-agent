"""Repro-and-fix agent: one GitHub issue in, one checked verdict out."""
from __future__ import annotations

import json
import os
import time

from .github_issues import issue_as_text
from .kernel_ops import KernelOps
from .safety import allowlist_for, target_hosts
from .tools import AGENT_TOOLS, ToolBox

MODEL = os.environ.get("REPRO_MODEL", "claude-opus-5-5")
# USD per million tokens (Claude Opus 5.5): input, output, cache write (5 min), cache read.
PRICES = {"claude-opus-5-5": (4.0, 20.0, 5.0, 0.20)}
MAX_TURNS = 14

SYSTEM = """You are a customer engineer for a cloud browser platform used by AI agents and automation teams. A developer filed the GitHub issue below about a browser automation failing. Your job is the first hour of a good support engineer: reproduce it, find the cause, and hand back something that works.

How to work:
1. Read the issue. Decide what minimal page interaction would show the failure. Translate Python, Puppeteer or agent-framework code into plain Playwright JavaScript.
2. launch_browser (headless unless the issue is specifically about headless vs headful), then run_playwright with purpose "repro". Return observations as a small object: HTTP status, final URL, title, element counts, error messages, timing. Facts, not prose.
3. If it reproduces, write the smallest change that makes it work and run it with purpose "fix". If the cause is outside the user's control (bot protection, a login wall, the page changed), say so; do not try to get around a bot check or log in.
4. submit_verdict exactly once. Evidence must quote tool output. customer_reply is what you would post on the issue: under 120 words, specific, no filler. product_signal is one sentence on what product or docs change would stop this class of ticket.

Rules: read-only browsing only. No passwords, sign-ups, logins, purchases, form submissions that create anything, CAPTCHA or bot-check workarounds, or changes to the browser's identity. The browser can only reach hosts the issue names; a blocked host is a fact to report, not a problem to solve. Use at most 6 runs. If the issue lacks a public URL or enough detail, submit cause not_enough_info without launching."""


def solve(issue: dict, ops: KernelOps | None = None, client=None) -> dict:
    import anthropic

    client = client or anthropic.Anthropic()
    ops = ops or KernelOps()
    text = issue_as_text(issue)
    hosts = target_hosts(text)
    box = ToolBox(ops, allowlist_for(hosts))
    messages = [{"role": "user", "content": f"Hosts the browser may reach: {', '.join(hosts) or 'none'}\n\n{text}"}]
    usage = {"input": 0, "output": 0, "cache_write": 0, "cache_read": 0}
    t0 = time.time()
    stop = None
    try:
        for _ in range(MAX_TURNS):
            resp = client.beta.messages.create(
                model=MODEL,
                max_tokens=16000,
                system=SYSTEM,
                tools=AGENT_TOOLS,
                messages=messages,
                thinking={"type": "adaptive"},
                output_config={"effort": "high"},
                cache_control={"type": "ephemeral"},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
            _add_usage(usage, resp.usage)
            stop = resp.stop_reason
            if stop == "refusal":
                break
            messages.append({"role": "assistant", "content": resp.content})
            calls = [b for b in resp.content if b.type == "tool_use"]
            if not calls:
                if box.verdict is None:
                    messages.append({"role": "user", "content": "Call submit_verdict now."})
                    continue
                break
            results = []
            for call in calls:
                out, is_err = box.call(call.name, call.input if isinstance(call.input, dict) else json.loads(call.input))
                results.append({"type": "tool_result", "tool_use_id": call.id, "content": out, "is_error": is_err})
            messages.append({"role": "user", "content": results})
            if box.verdict is not None:
                break
    finally:
        box.close()
    verdict = box.finalize()
    return {
        "issue": {k: issue[k] for k in ("url", "repo", "number", "title", "state", "created_at")},
        "target_hosts": hosts,
        "verdict": verdict,
        "trace": box.runs,
        "stop_reason": stop,
        "usage": usage,
        "cost_usd": round(cost(usage), 4),
        "seconds": round(time.time() - t0, 1),
        "model": MODEL,
    }


def _add_usage(acc: dict, u) -> None:
    acc["input"] += getattr(u, "input_tokens", 0) or 0
    acc["output"] += getattr(u, "output_tokens", 0) or 0
    acc["cache_write"] += getattr(u, "cache_creation_input_tokens", 0) or 0
    acc["cache_read"] += getattr(u, "cache_read_input_tokens", 0) or 0


def cost(usage: dict, model: str = MODEL) -> float:
    pin, pout, pw, pr = PRICES.get(model, PRICES["claude-opus-5-5"])
    return (usage["input"] * pin + usage["output"] * pout
            + usage["cache_write"] * pw + usage["cache_read"] * pr) / 1e6
