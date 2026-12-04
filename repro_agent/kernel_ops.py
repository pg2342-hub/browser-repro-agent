"""Thin wrapper over the Kernel SDK: one locked-down cloud browser per repro.

Every browser is created with an egress allowlist built from the hosts the
issue itself names, so a repro can only reach the sites the reporter was
testing. Code runs inside Kernel's VM via the Playwright execute endpoint,
never on the machine running the agent.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field

MAX_OUTPUT_CHARS = 4000


def _client():
    from kernel import Kernel  # imported lazily so tests run without the SDK

    return Kernel(api_key=os.environ["KERNEL_API_KEY"])


@dataclass
class BrowserSession:
    browser_id: str
    headless: bool
    allowed_hosts: list[str]
    started: float = field(default_factory=time.time)
    executions: int = 0


class KernelOps:
    """Launch, drive and close Kernel browsers. Tracks every session it opens."""

    def __init__(self, client=None):
        self._client = client
        self.sessions: dict[str, BrowserSession] = {}

    @property
    def client(self):
        if self._client is None:
            self._client = _client()
        return self._client

    def launch(self, allowed_hosts: list[str], headless: bool = True) -> dict:
        hosts = sorted({h for h in allowed_hosts if h})
        if not hosts:
            return {"ok": False, "error": "no allowed hosts: the issue names no public site"}
        t0 = time.time()
        try:
            resp = self._create(hosts, headless)
        except Exception as exc:
            # Fall back to exact hosts if the wildcard form is rejected by the API.
            exact = [h for h in hosts if not h.startswith(("*.", "_."))]
            if "allowed_hosts" not in str(exc) or exact == hosts:
                raise
            hosts = exact
            resp = self._create(hosts, headless)
        sess = BrowserSession(resp.session_id, headless, hosts)
        self.sessions[resp.session_id] = sess
        return {
            "ok": True,
            "browser_id": resp.session_id,
            "headless": headless,
            "allowed_hosts": hosts,
            "launch_ms": round((time.time() - t0) * 1000),
        }

    def _create(self, hosts: list[str], headless: bool):
        return self.client.browsers.create(
            headless=headless,
            timeout_seconds=300,
            network={"allowed_hosts": hosts},
        )

    def run(self, browser_id: str, code: str, timeout_sec: int = 45) -> dict:
        sess = self.sessions.get(browser_id)
        if sess is None:
            return {"ok": False, "error": f"unknown browser_id {browser_id}"}
        sess.executions += 1
        t0 = time.time()
        try:
            resp = self.client.browsers.playwright.execute(
                browser_id, code=code, timeout_sec=timeout_sec
            )
        except Exception as exc:  # surfaced to the agent as evidence, not raised
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:MAX_OUTPUT_CHARS]}
        out = {
            "ok": bool(resp.success),
            "error": (resp.error or "")[:MAX_OUTPUT_CHARS] or None,
            "result": _clip(resp.result),
            "stdout": (resp.stdout or "")[-MAX_OUTPUT_CHARS:] or None,
            "stderr": (resp.stderr or "")[-1500:] or None,
            "elapsed_ms": round((time.time() - t0) * 1000),
        }
        return {k: v for k, v in out.items() if v is not None}

    def close(self, browser_id: str) -> dict:
        sess = self.sessions.pop(browser_id, None)
        try:
            self.client.browsers.delete_by_id(browser_id)
        except Exception as exc:
            return {"ok": False, "error": str(exc)[:300]}
        secs = round(time.time() - sess.started, 1) if sess else None
        return {"ok": True, "seconds_open": secs}

    def close_all(self) -> None:
        for bid in list(self.sessions):
            self.close(bid)


def _clip(value):
    if value is None:
        return None
    text = value if isinstance(value, str) else repr(value)
    if len(text) <= MAX_OUTPUT_CHARS:
        return value
    return text[:MAX_OUTPUT_CHARS] + f"... [{len(text) - MAX_OUTPUT_CHARS} chars cut]"
