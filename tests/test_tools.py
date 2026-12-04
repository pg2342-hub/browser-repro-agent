import json
import unittest

from repro_agent.tools import ToolBox


class FakeOps:
    def __init__(self, ok=True):
        self.ok, self.closed = ok, []

    def launch(self, hosts, headless=True):
        return {"ok": True, "browser_id": "b1", "allowed_hosts": hosts}

    def run(self, browser_id, code, timeout_sec=45):
        return {"ok": self.ok, "result": {"status": 200}}

    def close(self, browser_id):
        self.closed.append(browser_id)
        return {"ok": True}


class ToolBoxTests(unittest.TestCase):
    def setUp(self):
        self.ops = FakeOps()
        self.box = ToolBox(self.ops, ["example.net"], max_runs=3)

    def verdict(self, fix_code):
        return {"reproduced": "yes", "cause": "selector_or_timing", "symptom_observed": "s", "evidence": "e",
                "repro_code": "r", "fix_code": fix_code, "fix_summary": "f", "customer_reply": "c",
                "product_signal": "p", "confidence": "high"}

    def test_fix_verified_only_when_that_exact_code_ran_ok(self):
        self.box.call("launch_browser", {"headless": True})
        self.box.call("run_playwright", {"browser_id": "b1", "purpose": "repro", "code": "return 1"})
        self.box.call("run_playwright", {"browser_id": "b1", "purpose": "fix", "code": "return 2  "})
        self.box.call("submit_verdict", self.verdict("return 2"))
        v = self.box.finalize()
        self.assertTrue(v["fix_verified"])
        self.assertTrue(v["repro_ran"])

    def test_claimed_fix_that_never_ran_is_not_verified(self):
        self.box.call("submit_verdict", self.verdict("return 99"))
        self.assertFalse(self.box.finalize()["fix_verified"])

    def test_refused_code_counts_and_is_error(self):
        self.box.call("launch_browser", {"headless": True})
        out, err = self.box.call("run_playwright", {"browser_id": "b1", "purpose": "repro",
                                                    "code": "await page.fill('#password', 'x')"})
        self.assertTrue(err)
        self.assertIn("refused", json.loads(out))
        self.assertEqual(self.box.finalize()["refused_runs"], 1)

    def test_run_budget(self):
        self.box.call("launch_browser", {"headless": True})
        for _ in range(3):
            self.box.call("run_playwright", {"browser_id": "b1", "purpose": "repro", "code": "return 1"})
        out, err = self.box.call("run_playwright", {"browser_id": "b1", "purpose": "repro", "code": "return 1"})
        self.assertTrue(err)

    def test_close_releases_browser(self):
        self.box.call("launch_browser", {"headless": True})
        self.box.close()
        self.assertEqual(self.ops.closed, ["b1"])


if __name__ == "__main__":
    unittest.main()
