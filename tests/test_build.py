import json
import re
import shutil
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


def mini_pdf(text="Certificate"):
    objs = ["<< /Type /Catalog /Pages 2 0 R >>",
            "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 792 612] /Contents 4 0 R "
            "/Resources << /Font << /F1 5 0 R >> >> >>"]
    stream = f"BT /F1 40 Tf 100 300 Td ({text}) Tj ET"
    objs += [f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
             "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offs)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


def pdf_root():
    root = Path(tempfile.mkdtemp())
    (root / "aws").mkdir()
    (root / "aws" / "a.pdf").write_bytes(mini_pdf("A"))
    (root / "aws" / "b.pdf").write_bytes(mini_pdf("B"))
    (root / "aws" / "h.pdf").write_bytes(mini_pdf("H"))
    (root / "aws" / "c.png").write_bytes(png_bytes(10, 10))
    (root / "aws" / "certs.json").write_text(json.dumps([
        {"course": "Alpha", "url": None, "issued": "2026-11-28", "image": "a.png", "pdf": "a.pdf", "public": False},
        {"course": "Bravo", "url": None, "issued": "2026-11-27", "image": "b.png", "public": False},
        {"course": "Held", "url": None, "issued": "2026-11-27", "pdf": "h.pdf", "public": False, "held": "duplicate"},
        {"course": "No file", "url": None, "issued": "2026-11-27", "image": "c.png", "public": False},
        {"course": "Verified", "url": "https://v.test/1", "issued": "2026-11-26", "image": "c.png", "public": True},
        {"course": "Missing pdf", "url": None, "issued": "2026-11-26", "pdf": "zzz.pdf", "public": False}]))
    (root / "snowflake").mkdir()
    (root / "snowflake" / "exec.pdf").write_bytes(mini_pdf("S"))
    (root / "snowflake" / "certs.json").write_text(json.dumps([
        {"course": "Executive AI", "url": None, "issued": "2026-11-28", "image": "exec.pdf", "public": False}]))
    return root


@unittest.skipUnless(shutil.which("pdftoppm"), "pdftoppm not installed")
class PdfSectionTests(unittest.TestCase):
    def test_inclusion_rules(self):
        found = build.load_pdf_certs(pdf_root())
        courses = {s: [e["course"] for e in v] for s, v in found.items()}
        self.assertEqual(courses, {"aws": ["Alpha", "Bravo"], "snowflake": ["Executive AI"]})

    def test_fixture_without_pdfs_has_no_pdf_section(self):
        self.assertEqual(build.load_pdf_certs(FIXTURE), {})
        out = run_build(FIXTURE)
        self.assertFalse((out / "certificates").exists())
        self.assertNotIn(build.PDF_SECTION, (out / "README.md").read_text())

    def test_files_and_thumbnails_are_published(self):
        out = run_build(pdf_root())
        for rel in ["aws/a", "aws/b", "snowflake/exec"]:
            self.assertEqual((out / f"certificates/{rel}.pdf").read_bytes()[:5], b"%PDF-")
            self.assertEqual(build.image_size(out / f"certificates/{rel}.png"), (280, 217))
            self.assertLess((out / f"certificates/{rel}.png").stat().st_size, 80_000)
        self.assertFalse((out / "certificates/aws/h.pdf").exists())
        self.assertFalse((out / "certificates/aws/h.png").exists())

    def test_readme_counts_links_and_sections(self):
        readme = (run_build(pdf_root()) / "README.md").read_text()
        self.assertIn("verified%20credentials-1-", readme)
        self.assertIn("certificate%20PDFs-3-", readme)
        self.assertIn("total-4-", readme)
        self.assertGreater(readme.index(f"# {build.PDF_SECTION}"), readme.index("v.test/1"))
        self.assertIn("## AWS Skill Builder", readme)
        self.assertIn("## Snowflake", readme)
        self.assertIn('<b><a href="certificates/aws/a.pdf">Alpha</a></b>', readme)
        self.assertIn('<a href="certificates/aws/a.pdf"><img src="certificates/aws/a.png"', readme)
        self.assertNotIn("Held", readme)
        self.assertNotIn("No file", readme)
        self.assertIn('href="#aws-skill-builder-1">AWS&nbsp;Skill&nbsp;Builder</a>&nbsp;(2)', readme)

    def test_pdf_rows_never_link_the_private_url(self):
        root = pdf_root()
        rows = json.loads((root / "aws/certs.json").read_text())
        rows[0]["url"] = "https://private.test/login"
        (root / "aws/certs.json").write_text(json.dumps(rows))
        self.assertNotIn("private.test", (run_build(root) / "README.md").read_text())

    def test_pdf_output_is_deterministic_and_incremental(self):
        root = pdf_root()
        a, b = run_build(root), run_build(root)
        files = sorted(p.relative_to(a).as_posix() for p in (a / "certificates").rglob("*") if p.is_file())
        self.assertEqual(len(files), 6)
        for rel in files + ["README.md"]:
            self.assertEqual((a / rel).read_bytes(), (b / rel).read_bytes(), rel)
        thumb = a / "certificates/aws/a.png"
        before = thumb.stat().st_mtime_ns
        build.build(root, a)
        self.assertEqual(thumb.stat().st_mtime_ns, before)
        self.assertEqual((a / "README.md").read_bytes(), (b / "README.md").read_bytes())

    def test_stale_files_are_pruned(self):
        root = pdf_root()
        out = run_build(root)
        (root / "aws/certs.json").write_text("[]")
        build.build(root, out)
        self.assertFalse((out / "certificates/aws").exists())
        self.assertTrue((out / "certificates/snowflake/exec.pdf").exists())

    def test_duplicate_issuer_anchors_are_numbered(self):
        root = pdf_root()
        (root / "snowflake/certs.json").write_text(json.dumps([
            {"course": "V", "url": "https://v.test/s", "issued": "2026-01-01", "image": "", "public": True},
            {"course": "Executive AI", "url": None, "issued": "2026-11-28", "image": "exec.pdf", "public": False}]))
        readme = (run_build(root) / "README.md").read_text()
        self.assertIn('href="#snowflake">Snowflake</a>&nbsp;(1)', readme)
        self.assertIn('href="#snowflake-1">Snowflake</a>&nbsp;(1)', readme)

    def test_oversized_badge_is_rerendered_from_its_pdf(self):
        root = Path(tempfile.mkdtemp())
        (root / "dd").mkdir()
        (root / "dd/big.png").write_bytes(png_bytes(1638, 1157) + b"\0" * (build.BADGE_MAX_BYTES + 1))
        (root / "dd/big.pdf").write_bytes(mini_pdf("D"))
        (root / "dd/certs.json").write_text(json.dumps([
            {"course": "Big", "url": "https://d.test/1", "issued": "2026-01-01", "image": "big.png", "public": True}]))
        out = run_build(root)
        self.assertLess((out / "badges/dd/big.png").stat().st_size, 80_000)
        self.assertEqual(build.image_size(out / "badges/dd/big.png"), (320, 248))


if __name__ == "__main__":
    unittest.main()
