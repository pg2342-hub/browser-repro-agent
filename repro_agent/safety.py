"""Code checks that run before any model call or browser launch.

1. Which hosts an issue names (the browser's egress allowlist).
2. Whether agent-written Playwright code stays read-only: no credentials,
   no purchases, no CAPTCHA or bot-check workarounds, no account actions.
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

URL_RE = re.compile(r"https?://[^\s)\]>'\"`]+", re.I)

# Hosts that are never the site under test (code hosts, docs, image CDNs, local).
NOT_A_TARGET = (
    "github.com", "githubusercontent.com", "github.io", "gist.github.com",
    "npmjs.com", "pypi.org", "playwright.dev", "pptr.dev", "docs.browser-use.com",
    "browser-use.com", "kernel.sh", "onkernel.com", "stackoverflow.com",
    "localhost", "127.0.0.1", "0.0.0.0", "example.com", "example.org",
    "imgur.com", "youtube.com", "youtu.be", "discord.gg", "discord.com",
    "x.com", "twitter.com", "chromium.org", "googlesource.com", "w3.org",
    "mozilla.org", "nodejs.org", "python.org", "openai.com", "anthropic.com",
    "sslip.io", "nip.io", "localtest.me", "registry.npmjs.org", "amazonaws.com",
    "aliyuncs.com", "deepseek.com", "googleapis.com", "google-analytics.com",
    "googletagmanager.com", "circleci.com",
)
RESERVED_TLDS = (".test", ".example", ".invalid", ".localhost", ".local", ".internal")


def target_hosts(text: str) -> list[str]:
    """Public hosts named in an issue body, minus code hosts and docs."""
    hosts = []
    for url in URL_RE.findall(text or ""):
        try:
            host = (urlparse(url.rstrip(".,;:")).hostname or "").lower()
        except ValueError:  # malformed URL in free text (e.g. stray brackets)
            continue
        if not host or "." not in host or _is_ip(host):
            continue
        if host.endswith(RESERVED_TLDS) or host.startswith("api."):
            continue
        if any(host == b or host.endswith("." + b) for b in NOT_A_TARGET):
            continue
        if host not in hosts:
            hosts.append(host)
    return hosts


def allowlist_for(hosts: list[str]) -> list[str]:
    """Each host plus its registrable parent's subdomains (pages load CDNs on www/static)."""
    out = set()
    for h in hosts:
        out.add(h)
        parts = h.split(".")
        if len(parts) >= 2:
            root = ".".join(parts[-2:])
            if len(parts[-1]) == 2 and len(parts) >= 3 and parts[-2] in {"co", "com", "org", "net", "ac", "gov"}:
                root = ".".join(parts[-3:])
            out.add(root)
            out.add("*." + root)
    return sorted(out)


def _is_ip(host: str) -> bool:
    return bool(re.fullmatch(r"[\d.]+", host)) or ":" in host


# Patterns the agent's code may not contain. Each maps to a short reason that is
# returned to the agent so it can rewrite the repro.
BLOCKED_CODE = [
    (re.compile(r"type\s*=\s*['\"]?password|\bpassword\b", re.I), "touches a password field"),
    (re.compile(r"captcha|turnstile|recaptcha|hcaptcha|cf-chl|challenge-platform", re.I),
     "interacts with a CAPTCHA or bot check (classify it from the evidence instead)"),
    (re.compile(r"checkout|add[-_ ]?to[-_ ]?cart|place[-_ ]?order|\bbuy\b|purchase|payment", re.I),
     "drives a purchase flow"),
    (re.compile(r"sign[-_ ]?up|register|create[-_ ]?account|log[-_ ]?in\b|login", re.I),
     "drives an account or login flow"),
    # Reading navigator.userAgent to log the engine version is fine; overriding identity is not.
    (re.compile(r"defineProperty\s*\(\s*navigator|webdriver\s*[:=]|stealth|fingerprint|"
                r"['\"]user-?agent['\"]\s*:|userAgent\s*:|setUserAgent|setExtraHTTPHeaders", re.I),
     "changes how the browser identifies itself"),
    (re.compile(r"require\s*\(|import\s*\(|child_process|process\.env|fs\.", re.I),
     "loads modules or reads the environment"),
]

# Reading text that mentions these words is fine; acting on them is not.
_READ_ONLY_CONTEXT = re.compile(r"(textContent|innerText|title\(\)|url\(\)|content\(\)|includes\()", re.I)


def check_code(code: str) -> list[str]:
    """Reasons the code is refused. Empty list means it may run."""
    problems = []
    for line in code.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("//"):
            continue
        acts = re.search(r"\.(click|fill|type|press|check|selectOption|setInputFiles|submit|evaluate|goto)\s*\(", line)
        for pattern, reason in BLOCKED_CODE:
            if not pattern.search(line):
                continue
            # A selector or string inside a pure read (includes/textContent) is allowed for the
            # first four rules; module and identity rules always apply.
            if reason in {"loads modules or reads the environment",
                          "changes how the browser identifies itself"}:
                problems.append(reason)
            elif acts and not _READ_ONLY_CONTEXT.search(line):
                problems.append(reason)
    if re.search(r"\.goto\s*\(\s*[`'\"]https?://(localhost|127\.|0\.0\.0\.0)", code):
        problems.append("navigates to a local address")
    if len(code) > 6000:
        problems.append("repro is longer than 6,000 characters; cut it to the minimal case")
    return sorted(set(problems))
