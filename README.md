# browser-repro-agent

Demo page: https://pranavgudise.dev/browser-repro-agent/

An agent that works a browser-automation bug report the way a good support engineer's first hour does. It reads a real GitHub issue, opens one cloud browser that can only reach the sites the issue names, writes a minimal Playwright repro, names the cause, and tries a fix. A fix counts as verified only when the harness sees that exact code run clean in the same browser. The model's word is not enough.

The same tools ship as an MCP server, so a support engineer can do this from Claude Code or any MCP client.

## What is here

| Path | What it is |
|---|---|
| `repro_agent/agent.py` | The agent loop on the Claude API: one issue in, one checked verdict out |
| `repro_agent/tools.py` | Tool definitions and the harness that runs them and decides `fix_verified` |
| `repro_agent/kernel_ops.py` | Kernel cloud browsers: egress allowlist per issue, Playwright run inside the browser VM |
| `repro_agent/safety.py` | Code checks before anything runs: target hosts, read-only Playwright (no logins, purchases, CAPTCHA or identity changes) |
| `repro_agent/mcp_server.py` | The tools as an MCP server |
| `scripts/collect_issues.py` | Picks real issues from public browser-automation repos with code filters only |
| `run.py` | Runs the agent over `data/issues.json`, writes `runs/<stamp>/results.json` |
| `scripts/build_demo.py` | Builds the demo page from the latest run |

## Run it

```
pip install anthropic kernel
export ANTHROPIC_API_KEY=... KERNEL_API_KEY=...
python scripts/collect_issues.py --limit 24
python run.py
python scripts/build_demo.py
```

As an MCP server:

```
pip install mcp kernel
claude mcp add issue-repro -e KERNEL_API_KEY=... -- python -m repro_agent.mcp_server
```

Tests: `python -m unittest discover -s tests -t .`

## Guardrails

- Each browser's network allowlist holds only the hosts named in the issue.
- Agent code runs inside the browser's VM through Kernel's Playwright execute endpoint, never on the runner.
- Every snippet passes `safety.check_code` first: no password fields, sign-ups, logins, purchases, CAPTCHA or bot-check workarounds, user-agent or fingerprint changes, imports or environment reads.
- Bot protection, login walls and changed pages are reported as causes, not worked around.
