import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import build  # noqa: E402

FIXTURE = HERE / "fixture"


def run_build(root):
    out = Path(tempfile.mkdtemp())
    build.build(root, out)
    return out


def fixture_public_count():
    n = 0
    for f in FIXTURE.glob("*/certs.json"):
        n += sum(1 for r in json.loads(f.read_text()) if r.get("public") is True)
    return n


class BuildTests(unittest.TestCase):
    def test_only_public_entries_are_kept(self):
        found = build.load_public(FIXTURE)
        courses = [e["course"] for v in found.values() for e in v]
        self.assertNotIn("Draft course (private)", courses)
        self.assertEqual(len(courses), fixture_public_count())

    def test_private_badge_is_not_copied(self):
        out = run_build(FIXTURE)
        self.assertFalse((out / "badges/anthropic/anthropic-private.png").exists())
        self.assertTrue((out / "badges/anthropic/anthropic-mcp.png").exists())

    def test_issuers_sorted_by_count_then_name(self):
        found = build.load_public(FIXTURE)
        self.assertEqual(build.sorted_issuers(found),
                         ["anthropic", "huggingface", "langchain"])
        tied = {"zeta": [1], "alpha": [1], "mid": [1, 2]}
        self.assertEqual(build.sorted_issuers(tied), ["mid", "alpha", "zeta"])

    def test_entries_sorted_newest_first(self):
        found = build.load_public(FIXTURE)
        dates = [e["issued"] for e in found["anthropic"]]
        self.assertEqual(dates, sorted(dates, reverse=True))

    def test_pretty_issuer_names(self):
        readme = (run_build(FIXTURE) / "README.md").read_text()
        self.assertIn("## Anthropic Academy", readme)
        self.assertIn("## Hugging Face Learn", readme)
        self.assertEqual(build.issuer_name("some_new-issuer"), "Some New Issuer")

    def test_deterministic_output(self):
        a, b = run_build(FIXTURE), run_build(FIXTURE)
        for rel in ["README.md", "assets/header-light.svg", "assets/header-dark.svg"]:
            self.assertEqual((a / rel).read_bytes(), (b / rel).read_bytes(), rel)
        build.build(FIXTURE, a)
        self.assertEqual((a / "README.md").read_bytes(), (b / "README.md").read_bytes())

    def test_readme_entry_count_matches_public_rows(self):
        readme = (run_build(FIXTURE) / "README.md").read_text()
        self.assertEqual(len(re.findall(r"<b>.*?</b>", readme)), fixture_public_count())
        self.assertIn("credentials-6-", readme)

    def test_every_entry_links_to_verify_url(self):
        readme = (run_build(FIXTURE) / "README.md").read_text()
        self.assertNotIn(">Verify<", readme)
        self.assertNotIn("<th align=\"left\">Verify", readme)
        self.assertEqual(len(re.findall(r"<b><a href=\"https?://[^\"]+\">[^<]+</a></b>", readme)),
                         fixture_public_count())
        self.assertIn("Issued&nbsp;14&nbsp;Mar&nbsp;2026", readme)

    def test_badge_images_are_linked(self):
        readme = (run_build(FIXTURE) / "README.md").read_text()
        linked = re.findall(r'<a href="https?://[^"]+"><img src="badges/', readme)
        self.assertEqual(len(linked), len(re.findall(r'<img src="badges/', readme)))
        self.assertGreater(len(linked), 0)

    def test_latest_credential_label(self):
        readme = (run_build(FIXTURE) / "README.md").read_text()
        self.assertIn("latest%20credential-", readme)
        self.assertNotIn("last updated", readme.lower())

    def test_text_h1_and_uniform_tables(self):
        readme = (run_build(FIXTURE) / "README.md").read_text()
        self.assertIn("\n# Brandi Schoemaker \u2014 Certifications\n", readme)
        self.assertEqual(readme.count("<table width=\"100%\">"), 3)
        self.assertEqual(len(set(re.findall(r'width="(\d+)" height="\d+"', readme))), 1)
        self.assertNotIn("<td width", readme)

    def test_empty_state(self):
        root = Path(tempfile.mkdtemp())
        (root / "anthropic").mkdir()
        (root / "anthropic/certs.json").write_text(
            json.dumps([{"course": "x", "url": "https://e.com", "issued": "2026-01-01",
                         "image": "x.png", "public": False}]))
        (root / "openai").mkdir()
        (root / "openai/certs.json").write_text("[]")
        out = run_build(root)
        readme = (out / "README.md").read_text()
        self.assertIn("Certificates are on the way", readme)
        self.assertNotIn("<table>", readme)
        self.assertFalse((out / "badges").exists())

    def test_missing_root_gives_empty_state(self):
        out = run_build(Path(tempfile.mkdtemp()) / "nope")
        self.assertIn("Certificates are on the way", (out / "README.md").read_text())

    def test_html_is_escaped_and_bad_urls_not_linked(self):
        root = Path(tempfile.mkdtemp())
        (root / "anthropic").mkdir()
        (root / "anthropic/certs.json").write_text(json.dumps([
            {"course": "<script>x</script>", "url": "javascript:alert(1)",
             "issued": "2026-01-01", "image": "", "public": True}]))
        readme = (run_build(root) / "README.md").read_text()
        self.assertNotIn("<script>", readme)
        self.assertNotIn("javascript:", readme)

    def test_no_forbidden_content(self):
        out = run_build(FIXTURE)
        text = "".join(p.read_text() for p in [out / "README.md", *out.glob("assets/*.svg")])
        self.assertIsNone(re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", text))
        self.assertIsNone(re.search(r"generated by|ai-generated|written by|built with", text, re.I))


if __name__ == "__main__":
    unittest.main()
