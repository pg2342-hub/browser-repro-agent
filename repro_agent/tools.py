"""Tool definitions shared by the batch agent and the MCP server."""
from __future__ import annotations

import json

from .kernel_ops import KernelOps
from .safety import check_code

CAUSES = [
    "bot_protection",            # site blocks automation; evidence is a challenge page or 403
    "selector_or_timing",        # element not ready, wrong wait, brittle selector
    "page_changed_since_report", # the markup or flow the reporter used no longer exists
    "framework_or_library_bug",  # the automation library itself misbehaves
    "browser_env_difference",    # headless vs headful, viewport, locale, missing codecs/fonts
    "auth_or_session_required",  # needs a logged-in session the repro cannot have
    "user_code_error",           # the reporter's script is wrong
    "not_enough_info",           # the issue does not say enough to reproduce
]

AGENT_TOOLS = [
    {
        "name": "launch_browser",
        "description": "Start one cloud browser for this issue. Its network is limited to the hosts named in the issue. Headless is cheaper; choose headful only when the issue is about a headless-only difference.",
        "input_schema": {
            "type": "object",
            "properties": {"headless": {"type": "boolean"}},
            "required": ["headless"],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "name": "run_playwright",
        "description": (
            "Run Playwright JavaScript inside the cloud browser's VM. The code is the body of an async "
            "function with `page`, `context` and `browser` in scope; `return` a small JSON-able object "
            "with what you observed (status, final URL, title, counts, error text). No imports, no "
            "require, no process or fs. Read-only: no logins, forms that create anything, purchases, "
            "or CAPTCHA/bot-check workarounds. purpose='repro' tries to trigger the reported failure; "
            "purpose='fix' runs your corrected version."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "browser_id": {"type": "string"},
                "purpose": {"type": "string", "enum": ["repro", "fix"]},
                "code": {"type": "string"},
            },
            "required": ["browser_id", "purpose", "code"],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "name": "submit_verdict",
        "description": "Finish the issue. Call exactly once. fix_code must be the exact code of a purpose='fix' run that succeeded, or empty.",
        "input_schema": {
            "type": "object",
            "properties": {
                "reproduced": {"type": "string", "enum": ["yes", "partly", "no"]},
                "cause": {"type": "string", "enum": CAUSES},
                "symptom_observed": {"type": "string"},
                "evidence": {"type": "string"},
                "repro_code": {"type": "string"},
                "fix_code": {"type": "string"},
                "fix_summary": {"type": "string"},
                "customer_reply": {"type": "string"},
                "product_signal": {"type": "string"},
                "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
            },
            "required": ["reproduced", "cause", "symptom_observed", "evidence", "repro_code",
                         "fix_code", "fix_summary", "customer_reply", "product_signal", "confidence"],
            "additionalProperties": False,
        },
        "strict": True,
    },
]


class ToolBox:
    """Executes agent tool calls for one issue and keeps the audit trail."""

    def __init__(self, ops: KernelOps, allowed_hosts: list[str], max_runs: int = 8):
        self.ops = ops
        self.allowed_hosts = allowed_hosts
        self.max_runs = max_runs
        self.runs: list[dict] = []
        self.browser_id: str | None = None
        self.verdict: dict | None = None

    def call(self, name: str, args: dict) -> tuple[str, bool]:
        """Returns (json text, is_error)."""
        if name == "launch_browser":
            if self.browser_id:
                return _j({"error": "a browser is already open", "browser_id": self.browser_id}), True
            try:
                out = self.ops.launch(self.allowed_hosts, headless=bool(args.get("headless", True)))
            except Exception as exc:
                out = {"ok": False, "error": f"launch failed: {exc}"[:600]}
            if out.get("ok"):
                self.browser_id = out["browser_id"]
            return _j(out), not out.get("ok")
        if name == "run_playwright":
            if len(self.runs) >= self.max_runs:
                return _j({"error": f"run budget of {self.max_runs} used; submit your verdict"}), True
            code = args.get("code", "")
            refused = check_code(code)
            if refused:
                self.runs.append({"purpose": args.get("purpose"), "code": code, "refused": refused, "ok": False})
                return _j({"refused": refused, "hint": "rewrite as a read-only repro"}), True
            out = self.ops.run(args.get("browser_id") or self.browser_id or "", code)
            self.runs.append({"purpose": args.get("purpose"), "code": code, **out})
            return _j(out), False
        if name == "submit_verdict":
            self.verdict = dict(args)
            return _j({"ok": True}), False
        return _j({"error": f"unknown tool {name}"}), True

    def finalize(self) -> dict:
        """Verdict with harness-checked fields; the model's word is not taken for verification."""
        v = dict(self.verdict or {})
        fix = _norm(v.get("fix_code", ""))
        v["fix_verified"] = bool(fix) and any(
            r.get("purpose") == "fix" and r.get("ok") and _norm(r["code"]) == fix for r in self.runs
        )
        v["repro_ran"] = any(r.get("purpose") == "repro" and "refused" not in r for r in self.runs)
        v["runs"] = len(self.runs)
        v["refused_runs"] = sum(1 for r in self.runs if "refused" in r)
        return v

    def close(self):
        if self.browser_id:
            self.ops.close(self.browser_id)
            self.browser_id = None


def _norm(code: str) -> str:
    return "\n".join(l.rstrip() for l in (code or "").strip().splitlines())


def _j(obj) -> str:
    return json.dumps(obj, default=str)[:8000]
