from pathlib import Path
import re
import tomllib
import unittest


class SecurityCI(unittest.TestCase):
    def test_pins_and_redaction(self):
        for workflow in Path(".github/workflows").glob("*.yml"):
            text = workflow.read_text(encoding="utf-8")
            self.assertIn("contents: read", text)
            self.assertNotIn("write", text)
            self.assertIn("persist-credentials: false", text)
            for ref in re.findall(r"uses: (\S+)", text):
                self.assertRegex(ref, "@[0-9a-f]{40}$")
        text = Path(".github/workflows/security.yml").read_text(encoding="utf-8")
        for marker in ("push:", "pull_request:", "schedule:", "--redact=100",
                       "pip_audit --strict", "fetch-depth: 0", ">/dev/null 2>&1"):
            self.assertIn(marker, text)

    def test_velton_rules(self):
        cfg = tomllib.loads(Path(".github/velton-gitleaks.toml").read_text(encoding="utf-8"))
        self.assertTrue(cfg["extend"]["useDefault"])
        for prefix, length in (("/sub/", 36), ("vless://", 36), ("?hash=", 64)):
            self.assertTrue(any(re.search(r["regex"], prefix + "a" * length) for r in cfg["rules"]))

    def test_only_nil_vless_placeholder_is_excluded(self):
        cfg = tomllib.loads(Path(".github/velton-gitleaks.toml").read_text(encoding="utf-8"))
        rule = cfg["rules"][0]
        placeholder = "vless://" + "-".join("0" * n for n in (8, 4, 4, 4, 12))
        for value, excluded in ((placeholder, True), (placeholder[:-1] + "1", False)):
            self.assertTrue(re.fullmatch(rule["regex"], value))
            self.assertEqual(any(re.search(regex, value) for entry in rule["allowlists"]
                                 for regex in entry["regexes"]), excluded)
