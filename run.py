"""Run the repro agent over data/issues.json and save runs/<stamp>/results.json.

    python run.py                 # every saved issue
    python run.py --only 3 7      # selected issue numbers (for re-checking)
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from repro_agent.agent import MODEL, solve
from repro_agent.kernel_ops import KernelOps


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--issues", default="data/issues.json")
    ap.add_argument("--only", nargs="*", type=int, default=None)
    ap.add_argument("--max", type=int, default=None, help="first N issues only (smoke test)")
    args = ap.parse_args()
    data = json.loads(Path(args.issues).read_text())
    issues = [i for i in data["issues"] if not args.only or i["number"] in args.only]
    if args.max:
        issues = issues[: args.max]
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    out_dir = Path("runs") / stamp
    out_dir.mkdir(parents=True, exist_ok=True)
    ops = KernelOps()
    results = []
    try:
        for n, issue in enumerate(issues, 1):
            try:
                r = solve(issue, ops=ops)
            except Exception as exc:  # one bad issue never sinks the run
                r = {"issue": {k: issue.get(k) for k in ("url", "repo", "number", "title")},
                     "error": f"{type(exc).__name__}: {exc}"[:500], "cost_usd": 0}
            r["theme"] = issue.get("theme")
            results.append(r)
            v = r.get("verdict", {})
            print(f"[{n}/{len(issues)}] {issue['repo']}#{issue['number']}: "
                  f"{v.get('reproduced', 'error')} / {v.get('cause', '-')} / fix_verified={v.get('fix_verified')} "
                  f"${r.get('cost_usd', 0):.3f}", flush=True)
            (out_dir / "results.json").write_text(json.dumps(
                {"model": MODEL, "stamp": stamp, "results": results}, indent=2, default=str))
    finally:
        ops.close_all()
    total = sum(r.get("cost_usd", 0) for r in results)
    print(f"done: {len(results)} issues, ${total:.2f} model spend -> {out_dir}/results.json")


if __name__ == "__main__":
    main()
