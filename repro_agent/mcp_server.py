"""MCP server: the same repro tools, for Claude Code, Claude Desktop or any MCP client.

    claude mcp add issue-repro -e KERNEL_API_KEY=... -- python -m repro_agent.mcp_server

A support engineer pastes an issue link and the assistant can pull the issue,
open a locked-down cloud browser on the sites it names, run read-only
Playwright repros, and close the browser. The same safety checks apply here as
in the batch agent.
"""
from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from .github_issues import fetch_issue as _fetch_issue
from .github_issues import issue_as_text
from .kernel_ops import KernelOps
from .safety import allowlist_for, check_code, target_hosts

server = MCPServer(
    name="issue-repro",
    instructions=(
        "Reproduce browser-automation bug reports on cloud browsers. Start with fetch_issue, then "
        "open_repro_browser with the issue URL, run read-only Playwright with run_repro, and always "
        "close_repro_browser. Never log in, buy, submit forms that create things, or work around bot checks."
    ),
)
_ops = KernelOps()
_issue_hosts: dict[str, list[str]] = {}


@server.tool()
def fetch_issue(issue_url: str) -> dict:
    """Read a public GitHub issue (title, body, first comments) and the public hosts it names."""
    issue = _fetch_issue(issue_url)
    hosts = target_hosts(issue_as_text(issue))
    _issue_hosts[issue["url"]] = hosts
    return {"text": issue_as_text(issue), "target_hosts": hosts}


@server.tool()
def open_repro_browser(issue_url: str, headless: bool = True) -> dict:
    """Open a cloud browser whose network is limited to the hosts the issue names."""
    hosts = _issue_hosts.get(issue_url)
    if hosts is None:
        hosts = target_hosts(issue_as_text(_fetch_issue(issue_url)))
        _issue_hosts[issue_url] = hosts
    return _ops.launch(allowlist_for(hosts), headless=headless)


@server.tool()
def check_repro_code(code: str) -> dict:
    """Run the read-only safety checks on Playwright code without executing it."""
    problems = check_code(code)
    return {"ok": not problems, "problems": problems}


@server.tool()
def run_repro(browser_id: str, code: str) -> dict:
    """Run Playwright JS (async body with page/context/browser in scope) inside the cloud browser."""
    problems = check_code(code)
    if problems:
        return {"ok": False, "refused": problems}
    return _ops.run(browser_id, code)


@server.tool()
def close_repro_browser(browser_id: str) -> dict:
    """Close the browser and stop billing."""
    return _ops.close(browser_id)


def main() -> None:
    try:
        server.run()
    finally:
        _ops.close_all()


if __name__ == "__main__":
    main()
