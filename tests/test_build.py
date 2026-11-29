import json
import re
import struct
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

def png_bytes(w, h):
    import struct, zlib
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + ihdr
            + struct.pack(">I", zlib.crc32(b"IHDR" + ihdr)))


def jpeg_bytes(w, h):
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00" + b"\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    sof = b"\xff\xc0" + struct.pack(">H", 11) + b"\x08" + struct.pack(">HH", h, w) + b"\x01\x01\x11\x00"
    return b"\xff\xd8" + app0 + sof + b"\xff\xda\x00\x02" + b"\xff\xd9"


class ImageSizingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def write(self, name, data):
        p = self.tmp / name
        p.write_bytes(data)
        return p

    def test_image_size_reads_png_ihdr(self):
        self.assertEqual(build.image_size(self.write("a.png", png_bytes(1200, 928))), (1200, 928))

    def test_image_size_reads_jpeg_sof(self):
        self.assertEqual(build.image_size(self.write("a.jpg", jpeg_bytes(1600, 1237))), (1600, 1237))

    def test_truncated_jpeg_is_none(self):
        data = jpeg_bytes(1600, 1237)
        for cut in (2, 6, 20, len(data) - 12):
            self.assertIsNone(build.image_size(self.write("t.jpg", data[:cut])))

    def test_unreadable_or_non_png_is_none(self):
        self.assertIsNone(build.image_size(self.write("b.png", b"GIF89a" + b"0" * 40)))
        self.assertIsNone(build.image_size(self.write("c.png", b"\x89PNG")))
        self.assertIsNone(build.image_size(self.tmp / "missing.png"))

    def test_square_and_unknown_use_badge_size(self):
        self.assertEqual(build.badge_dims((512, 512)), (build.BADGE_WIDTH, build.BADGE_WIDTH))
        self.assertEqual(build.badge_dims((600, 500)), (build.BADGE_WIDTH, build.BADGE_WIDTH))
        self.assertEqual(build.badge_dims(None), (build.BADGE_WIDTH, build.BADGE_WIDTH))

    def test_wide_uses_fixed_height_thumbnail(self):
        w, h = build.badge_dims((1000, 564))
        self.assertEqual(h, build.WIDE_HEIGHT)
        self.assertGreater(w, build.BADGE_WIDTH * 1.5)
        self.assertLessEqual(w, build.WIDE_MAX_WIDTH)
        self.assertEqual(build.badge_dims((5000, 1000)), (build.WIDE_MAX_WIDTH, 32))

    def test_portrait_keeps_aspect_ratio(self):
        w, h = build.badge_dims((1218, 1588))
        self.assertEqual(h, build.WIDE_HEIGHT)
        self.assertEqual(w, 61)
        self.assertEqual(build.badge_dims((4, 5)), (build.BADGE_WIDTH, build.BADGE_WIDTH))

    def test_readme_sizes_wide_vs_square_and_nav_stays_together(self):
        root = self.tmp / "root"
        (root / "acme").mkdir(parents=True)
        (root / "acme" / "wide.png").write_bytes(png_bytes(1600, 900))
        (root / "acme" / "sq.png").write_bytes(png_bytes(400, 400))
        (root / "acme" / "certs.json").write_text(json.dumps([
            {"course": "Wide", "url": "https://x.test/w", "issued": "2026-02-01", "image": "wide.png", "public": True},
            {"course": "Square", "url": "https://x.test/s", "issued": "2026-01-01", "image": "sq.png", "public": True}]))
        readme = (run_build(root) / "README.md").read_text()
        self.assertRegex(readme, r'wide\.png" width="142" height="80"')
        self.assertIn('sq.png" width="64" height="64"', readme)
        self.assertIn("Acme</a>&nbsp;(2)", readme)


if __name__ == "__main__":
    unittest.main()
