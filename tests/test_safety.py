import unittest

from repro_agent.safety import allowlist_for, check_code, target_hosts


class TargetHosts(unittest.TestCase):
    def test_skips_code_hosts_and_local(self):
        text = ("Fails on https://www.zillow.com/homes/ but works on http://localhost:3000 "
                "see https://github.com/x/y/issues/1 and https://playwright.dev/docs/api")
        self.assertEqual(target_hosts(text), ["www.zillow.com"])

    def test_skips_reserved_and_api_hosts(self):
        self.assertEqual(target_hosts("https://good.test/x https://api.site.com/v1 https://top.example/"), [])

    def test_dedupes_and_strips_punctuation(self):
        self.assertEqual(target_hosts("go to https://shop.example.net/a, then https://shop.example.net/b."),
                         ["shop.example.net"])

    def test_allowlist_adds_parent_and_wildcard(self):
        self.assertEqual(allowlist_for(["www.bbc.co.uk"]), ["*.bbc.co.uk", "bbc.co.uk", "www.bbc.co.uk"])


class CheckCode(unittest.TestCase):
    def test_plain_read_is_allowed(self):
        code = "await page.goto('https://news.ycombinator.com');\nreturn {title: await page.title()};"
        self.assertEqual(check_code(code), [])

    def test_password_fill_is_refused(self):
        self.assertIn("touches a password field", check_code("await page.fill('input[type=password]', 'x')"))

    def test_captcha_click_is_refused(self):
        self.assertTrue(check_code("await page.click('#recaptcha-anchor')"))

    def test_reading_a_challenge_title_is_allowed(self):
        self.assertEqual(check_code("const t = await page.title(); return {blocked: t.includes('captcha')};"), [])

    def test_identity_change_is_refused_even_without_action(self):
        self.assertIn("changes how the browser identifies itself",
                      check_code("await context.setExtraHTTPHeaders({'User-Agent': 'x'})"))

    def test_reading_user_agent_is_allowed(self):
        self.assertEqual(check_code("return {ua: await page.evaluate(() => navigator.userAgent)};"), [])

    def test_overriding_webdriver_flag_is_refused(self):
        self.assertTrue(check_code("await page.addInitScript(() => Object.defineProperty(navigator, 'webdriver', {get: () => false}))"))

    def test_require_is_refused(self):
        self.assertTrue(check_code("const fs = require('fs')"))

    def test_buy_click_is_refused(self):
        self.assertIn("drives a purchase flow", check_code("await page.click('button:has-text(\"Buy now\")')"))


if __name__ == "__main__":
    unittest.main()
