#!/usr/bin/env python3
"""Build README.md (and its badge folder) from per-platform certs.json files.

Usage:
    python3 build.py [--root DIR] [--out DIR]

ROOT holds one folder per platform, each with certs.json (array of
{course, url, issued, image, public}) and the badge images it names.
OUT is the repository checkout (default: the folder holding this script).
Entries with public == true are published with their verification links.
Entries with public == false that have a certificate PDF (and no "held" field)
are published in a second section, linking the PDF itself, with a small
first-page thumbnail rendered by pdftoppm. Output is a pure function of the
input data, so a second run on the same data rewrites identical files.
"""
import argparse
import html
import json
import math
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path
from urllib.parse import quote

DEFAULT_ROOT = "/data/Projects/cert-runs/brandischoemaker"
OWNER = "Brandi Schoemaker"
BADGE_WIDTH = 64
WIDE_RATIO = 1.25   # width/height above this is a landscape certificate
WIDE_HEIGHT = 80    # fixed thumbnail height for wide certificates
WIDE_MAX_WIDTH = 160
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
PDF_SECTION = "Certificates of completion"
PDF_THUMB_RENDER_W = 280    # pixels rendered by pdftoppm (2.5x the display width)
PDF_THUMB_W = 112           # display width of a PDF thumbnail
BADGE_RENDER_W = 320        # oversized badge PNGs are re-rendered from their PDF
BADGE_MAX_BYTES = 300_000

ISSUERS = {
    "anthropic": ("Anthropic Academy", "https://anthropic.skilljar.com"),
    "openai": ("OpenAI Academy", "https://academy.openai.com"),
    "huggingface": ("Hugging Face Learn", "https://huggingface.co/learn"),
    "langchain": ("LangChain Academy", "https://academy.langchain.com"),
    "neo4j": ("Neo4j GraphAcademy", "https://graphacademy.neo4j.com"),
    "amd": ("AMD AI Academy", "https://academy.amd.com"),
    "analyticsvidhya": ("Analytics Vidhya", "https://courses.analyticsvidhya.com"),
    "microsoft": ("Microsoft Learn", "https://learn.microsoft.com/training"),
    "databricks": ("Databricks Academy", "https://customer-academy.databricks.com"),
    "ibm": ("IBM SkillsBuild", "https://skillsbuild.org"),
    "trailhead": ("Salesforce Trailhead", "https://trailhead.salesforce.com"),
    "sap": ("SAP Learning", "https://learning.sap.com"),
    "snowflake": ("Snowflake", "https://training.snowflake.com"),
    "hplife": ("HP LIFE", "https://www.life-global.org"),
    "bluedot": ("BlueDot Impact", "https://bluedot.org"),
    "elastic": ("Elastic", "https://learn.elastic.co"),
    "linuxfoundation": ("Linux Foundation", "https://training.linuxfoundation.org"),
    "kaggle": ("Kaggle Learn", "https://www.kaggle.com/learn"),
    "cisco": ("Cisco Networking Academy", "https://www.netacad.com"),
    "qdrant": ("Qdrant", "https://qdrant.tech/course"),
    "redis": ("Redis University", "https://university.redis.io"),
    "datadog": ("Datadog Learning Center", "https://learn.datadoghq.com"),
    "fortinet": ("Fortinet Training Institute", "https://training.fortinet.com"),
    "greatlearning": ("Great Learning Academy", "https://www.mygreatlearning.com/academy"),
    "aws": ("AWS Skill Builder", "https://skillbuilder.aws"),
    "paloalto": ("Palo Alto Networks", "https://learn.paloaltonetworks.com"),
    "googleskills": ("Google Skills", "https://www.skills.google"),
    "uipath": ("UiPath Academy", "https://academy.uipath.com"),
    "simplilearn": ("Simplilearn SkillUp", "https://www.simplilearn.com/skillup-free-online-courses"),
    "iugenai": ("Indiana University GenAI 101", "https://expand.iu.edu"),
    "sas": ("SAS Learn", "https://learn.sas.com"),
    "openlearn": ("The Open University OpenLearn", "https://www.open.edu/openlearn"),
    "semrush": ("Semrush Academy", "https://www.semrush.com/academy"),
    "oracle": ("Oracle University", "https://mylearn.oracle.com"),
    "redhat": ("Red Hat Training", "https://www.redhat.com/en/services/training"),
    "mixpanel": ("Mixpanel University", "https://university.mixpanel.com"),
    "dbt": ("dbt Learn", "https://learn.getdbt.com"),
    "notion": ("Notion Academy", "https://academy.notion.com"),
    "alteryx": ("Alteryx Academy", "https://academy.alteryx.com"),
    "tau": ("Test Automation University", "https://testautomationu.applitools.com"),
    "pega": ("Pega Academy", "https://academy.pega.com"),
    "santander": ("Santander Open Academy", "https://www.santanderopenacademy.com"),
}

PALETTES = {
    "light": {"bg": "#EEF2F6", "ink": "#14213D", "sub": "#4A5A73",
              "line": "#9DB0C8", "seal": "#0F8B8D", "rule": "#0F8B8D"},
    "dark": {"bg": "#111A2E", "ink": "#EAF0F8", "sub": "#9FB1C9",
             "line": "#2B3F5C", "seal": "#35C4C0", "rule": "#35C4C0"},
}


# ---------------------------------------------------------------- data

def issuer_name(slug):
    if slug in ISSUERS:
        return ISSUERS[slug][0]
    return slug.replace("-", " ").replace("_", " ").title()


def issuer_site(slug):
    return ISSUERS.get(slug, (None, None))[1]


def parse_date(value):
    """Return a date for ISO-ish strings, else None."""
    if not isinstance(value, str):
        return None
    m = re.match(r"\s*(\d{4})-(\d{2})-(\d{2})", value)
    if not m:
        return None
    try:
        return date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return None


def load_public(root):
    """Return {slug: [entry, ...]} holding only public entries, each tagged
    with its source folder. Entries are sorted newest first, then by name."""
    root = Path(root)
    found = {}
    for certs_file in sorted(root.glob("*/certs.json")):
        slug = certs_file.parent.name
        try:
            rows = json.loads(certs_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(rows, list):
            continue
        keep = []
        for row in rows:
            if not isinstance(row, dict) or row.get("public") is not True:
                continue
            if not str(row.get("course", "")).strip():
                continue
            keep.append(dict(row, _src=certs_file.parent))
        if keep:
            keep.sort(key=lambda r: (_neg_ordinal(r.get("issued")),
                                     str(r["course"]).casefold()))
            found[slug] = keep
    return found


def _plain_name(value):
    return isinstance(value, str) and value != "" and Path(value).name == value


def pdf_source(row, folder):
    """Path of the certificate PDF for a row: its `pdf` field, an `image` that is
    itself a PDF, or a same-stem .pdf beside the image. None when there is none."""
    img = row.get("image")
    cands = [row.get("pdf")]
    if _plain_name(img):
        cands += [img if img.lower().endswith(".pdf") else None, Path(img).with_suffix(".pdf").name]
    for name in cands:
        if _plain_name(name) and name.lower().endswith(".pdf") and (folder / name).is_file():
            return folder / name
    return None


def load_pdf_certs(root):
    """Return {slug: [entry, ...]} for rows with public == false, a certificate PDF
    and no `held` field. Each entry is tagged with _pdf (source path). Sorted like
    load_public; a PDF listed twice in one folder appears once."""
    root = Path(root)
    found = {}
    for certs_file in sorted(root.glob("*/certs.json")):
        slug = certs_file.parent.name
        try:
            rows = json.loads(certs_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(rows, list):
            continue
        keep, seen = [], set()
        for row in rows:
            if not isinstance(row, dict) or row.get("public") is not False or "held" in row:
                continue
            if not str(row.get("course", "")).strip():
                continue
            pdf = pdf_source(row, certs_file.parent)
            if pdf is None or pdf.name in seen:
                continue
            seen.add(pdf.name)
            keep.append(dict(row, _src=certs_file.parent, _pdf=pdf))
        if keep:
            keep.sort(key=lambda r: (_neg_ordinal(r.get("issued")),
                                     str(r["course"]).casefold()))
            found[slug] = keep
    return found


def pdf_rel(slug, entry):
    return f"certificates/{slug}/{entry['_pdf'].name}"


def thumb_rel(slug, entry):
    return f"certificates/{slug}/{entry['_pdf'].stem}.png"


def _neg_ordinal(issued):
    d = parse_date(issued)
    return -d.toordinal() if d else 0


def sorted_issuers(found):
    """Most credentials first, then pretty name."""
    return sorted(found, key=lambda s: (-len(found[s]), issuer_name(s).casefold(), s))


# ------------------------------------------------------------ rendering

def fmt_day(issued):
    d = parse_date(issued)
    if d:
        return f"{d.day} {d.strftime('%b %Y')}"
    return str(issued).strip() if issued else ""


def fmt_month(d):
    return d.strftime("%b %Y")


def shield(label, message, color="0F8B8D"):
    def enc(s):
        return quote(s.replace("-", "--").replace("_", "__"), safe="")
    return (f"https://img.shields.io/badge/{enc(label)}-{enc(message)}-{color}"
            f"?style=for-the-badge&labelColor=14213D")


def slugify(heading):
    s = re.sub(r"[^\w\- ]", "", heading.lower())
    return s.replace(" ", "-")


def safe_url(url):
    return url if isinstance(url, str) and re.match(r"https?://", url.strip()) else None


def esc(s):
    return html.escape(str(s), quote=True)


def badge_rel(slug, entry):
    img = entry.get("image")
    if not img or Path(str(img)).name != str(img):
        return None
    if not (entry["_src"] / img).is_file():
        return None
    return f"badges/{slug}/{img}"


def _jpeg_size(data):
    """Walk JPEG markers to the first SOFn segment; None if absent/truncated."""
    n, i = len(data), 2
    while i + 4 <= n:
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker == 0xFF:
            i += 1
            continue
        if marker in (0x01, 0xD8) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        if marker in (0xD9, 0xDA):
            return None
        seglen = struct.unpack(">H", data[i + 2:i + 4])[0]
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            if seglen < 7 or i + 9 > n:
                return None
            h, w = struct.unpack(">HH", data[i + 5:i + 9])
            return (w, h) if w and h else None
        i += 2 + seglen
    return None


def image_size(path):
    """Return (width, height) of a PNG (IHDR) or JPEG (SOFn), else None."""
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError:
        return None
    if data[:2] == b"\xff\xd8":
        return _jpeg_size(data)
    if len(data) < 24 or data[:8] != PNG_MAGIC or data[12:16] != b"IHDR":
        return None
    w, h = struct.unpack(">II", data[16:24])
    return (w, h) if w and h else None


def badge_dims(size):
    """Display (width, height) for an image of the given pixel size.
    Square-ish or unknown -> BADGE_WIDTH square; wide or tall -> fixed height."""
    if not size:
        return BADGE_WIDTH, BADGE_WIDTH
    ratio = size[0] / size[1]
    if ratio < 1 / WIDE_RATIO:  # portrait: keep the aspect, cap the height
        return round(WIDE_HEIGHT * ratio), WIDE_HEIGHT
    if ratio <= WIDE_RATIO:
        return BADGE_WIDTH, BADGE_WIDTH
    w = min(WIDE_MAX_WIDTH, round(WIDE_HEIGHT * ratio))
    return w, round(w / ratio)


def badge_size(slug, entry, out=None):
    """Display size of the badge. Measures the published copy when OUT holds it
    (it may have been re-rendered), else the source image."""
    rel = badge_rel(slug, entry)
    if not rel:
        return 0, 0
    path = entry["_src"] / entry["image"]
    if out is not None and (Path(out) / rel).is_file():
        path = Path(out) / rel
    return badge_dims(image_size(path))


def credential_row(slug, entry, issuer, col_width=BADGE_WIDTH, out=None):
    course = esc(entry["course"])
    url = safe_url(entry.get("url"))
    link = (lambda inner: f'<a href="{esc(url)}">{inner}</a>') if url else (lambda inner: inner)
    rel = badge_rel(slug, entry)
    badge = ""
    if rel:
        bw, bh = badge_size(slug, entry, out)
        badge = link(f'<img src="{esc(quote(rel))}" width="{bw}" height="{bh}" '
                     f'alt="{course}, {esc(issuer)} badge">')
    issued = esc(fmt_day(entry.get("issued"))).replace(" ", "&nbsp;")
    title = f"<b>{link(course)}</b>"
    if issued:
        title += f"<br>Issued&nbsp;{issued}"
    return ("<tr>\n"
            f'<td valign="middle" width="{col_width}">{badge}</td>\n'
            f'<td valign="middle">{title}</td>\n</tr>')


def issuer_table(slug, entries, issuer, out=None):
    # GitHub adds max-width:100% to images, so the badge column needs an explicit
    # width or the 100%-wide Credential column squeezes thumbnails.
    col = WIDE_MAX_WIDTH + 16 if any(badge_size(slug, e, out)[0] > BADGE_WIDTH for e in entries) else BADGE_WIDTH + 16
    heads = ["Badge", "Credential"]
    widths = [f' width="{col}"', ' width="240"']
    head = "<tr>\n" + "\n".join(
        f'<th align="left"{w}>{h}</th>' for h, w in zip(heads, widths)) + "\n</tr>"
    rows = [credential_row(slug, e, issuer, col, out) for e in entries]
    return '<table width="100%">\n' + head + "\n" + "\n".join(rows) + "\n</table>"


def plural(n, word):
    return f"{n} {word}" + ("" if n == 1 else "s")


def pdf_row(slug, entry, issuer, col_width, out=None):
    course = esc(entry["course"])
    pdf = esc(quote(pdf_rel(slug, entry)))
    thumb = thumb_rel(slug, entry)
    img = ""
    if out is not None and (Path(out) / thumb).is_file():
        size = image_size(Path(out) / thumb)
        w = PDF_THUMB_W
        h = round(w * size[1] / size[0]) if size else round(w * 0.78)
        img = (f'<a href="{pdf}"><img src="{esc(quote(thumb))}" width="{w}" height="{h}" '
               f'alt="{course}, {esc(issuer)} certificate (PDF)"></a>')
    issued = esc(fmt_day(entry.get("issued"))).replace(" ", "&nbsp;")
    title = f'<b><a href="{pdf}">{course}</a></b>'
    if issued:
        title += f"<br>Issued&nbsp;{issued}"
    return ("<tr>\n"
            f'<td valign="middle" width="{col_width}">{img}</td>\n'
            f'<td valign="middle">{title}</td>\n</tr>')


def pdf_table(slug, entries, issuer, out=None):
    col = PDF_THUMB_W + 16
    head = ("<tr>\n"
            f'<th align="left" width="{col}">Certificate</th>\n'
            '<th align="left" width="560">Course</th>\n</tr>')
    rows = [pdf_row(slug, e, issuer, col, out) for e in entries]
    return '<table width="100%">\n' + head + "\n" + "\n".join(rows) + "\n</table>"


def render_readme(found, pdf_found=None, out=None):
    pdf_found = pdf_found or {}
    order = sorted_issuers(found)
    pdf_order = sorted_issuers(pdf_found)
    total = sum(len(v) for v in found.values())
    pdf_total = sum(len(v) for v in pdf_found.values())
    dates = [d for grp in (found, pdf_found) for v in grp.values() for e in v
             if (d := parse_date(e.get("issued")))]
    updated = fmt_month(max(dates)) if dates else "soon"

    out_lines = [
        '<p align="center">',
        '  <picture>',
        '    <source media="(prefers-color-scheme: dark)" srcset="assets/header-dark.svg">',
        f'    <img src="assets/header-light.svg" alt="" width="100%">',
        '  </picture>',
        '</p>',
        '',
        f'# {OWNER} — Certifications',
        '',
    ]
    o = out_lines

    if total + pdf_total == 0:
        o += [
            '<p align="center">',
            f'  <img alt="0 credentials" src="{shield("credentials", "0")}">',
            f'  <img alt="Status: on the way" src="{shield("status", "on the way", "4A5A73")}">',
            '</p>',
            '',
            '<h2 align="center">Certificates are on the way</h2>',
            '',
            '<p align="center">',
            '  Courses are in progress. Each finished credential will appear here with its badge,',
            '  the date it was issued, and a link to the issuer\'s public verification page.',
            '</p>',
            '',
        ]
        return "\n".join(o).rstrip() + "\n"

    # GitHub numbers repeated heading anchors (-1, -2); mirror that in document order.
    seen = {}

    def anchor(name):
        base = slugify(name)
        n = seen.get(base, 0)
        seen[base] = n + 1
        return base if n == 0 else f"{base}-{n}"

    v_anchor = {s: anchor(issuer_name(s)) for s in order}
    sec_anchor = anchor(PDF_SECTION) if pdf_total else None
    p_anchor = {s: anchor(issuer_name(s)) for s in pdf_order}

    def nav(slugs, groups, anchors):
        return " · ".join(
            f'<a href="#{anchors[s]}">{esc(issuer_name(s)).replace(" ", "&nbsp;")}</a>&nbsp;({len(groups[s])})'
            for s in slugs)

    if pdf_total:
        o += [
            '<p align="center">',
            f'  <img alt="{total} verified credentials" src="{shield("verified credentials", str(total))}">',
            f'  <img alt="{plural(pdf_total, "certificate PDF")}" src="{shield("certificate PDFs", str(pdf_total), "6B7A99")}">',
            f'  <img alt="{total + pdf_total} certificates in total" src="{shield("total", str(total + pdf_total), "14213D")}">',
            f'  <img alt="Latest credential {updated}" src="{shield("latest credential", updated)}">',
            '</p>',
            '',
        ]
        if total:
            o += [f'<p align="center"><strong>Verified at the issuer</strong><br>{nav(order, found, v_anchor)}</p>', '']
        o += [f'<p align="center"><strong>Certificates of completion (PDF)</strong><br>'
              f'{nav(pdf_order, pdf_found, p_anchor)}</p>', '']
    else:
        o += [
            '<p align="center">',
            f'  <img alt="{plural(total, "credential")}" src="{shield("verified credentials", str(total))}">',
            f'  <img alt="{plural(len(order), "issuer")}" src="{shield("issuers", str(len(order)))}">',
            f'  <img alt="Latest credential {updated}" src="{shield("latest credential", updated)}">',
            '</p>',
            '',
            f'<p align="center">{nav(order, found, v_anchor)}</p>', '',
        ]

    for slug in order:
        name = issuer_name(slug)
        entries = found[slug]
        site = issuer_site(slug)
        meta = plural(len(entries), "credential")
        if site:
            meta += f' · <a href="{esc(site)}">{esc(re.sub(r"^https?://", "", site))}</a>'
        o += [f"## {name}", '', f"<sub>{meta}</sub>", '',
              issuer_table(slug, entries, name, out), '']

    if total:
        o += [
            '---', '',
            '<p align="center"><sub>Every badge and course title links to the issuer\'s own verification page, '
            'so each credential can be checked at the source.</sub></p>', '',
        ]

    if pdf_total:
        o += [
            f"# {PDF_SECTION}", '',
            '<p>These issuers don\'t offer a public verification page, so the certificate PDF '
            'itself is linked instead. Each one shows the course and completion date.</p>', '',
        ]
        for slug in pdf_order:
            name = issuer_name(slug)
            entries = pdf_found[slug]
            site = issuer_site(slug)
            meta = plural(len(entries), "certificate")
            if site:
                meta += f' · <a href="{esc(site)}">{esc(re.sub(r"^https?://", "", site))}</a>'
            o += [f"## {name}", '', f"<sub>{meta}</sub>", '',
                  pdf_table(slug, entries, name, out), '']

    return "\n".join(o).rstrip() + "\n"


# --------------------------------------------------------------- header

def _rosette(cx, cy, scale, R, r, d, turns, rot):
    pts = []
    n = 420
    k = (R - r) / r
    for i in range(n + 1):
        t = turns * 2 * math.pi * i / n
        x = (R - r) * math.cos(t) + d * math.cos(k * t)
        y = (R - r) * math.sin(t) - d * math.sin(k * t)
        xr = x * math.cos(rot) - y * math.sin(rot)
        yr = x * math.sin(rot) + y * math.cos(rot)
        pts.append(f"{cx + xr * scale:.1f},{cy + yr * scale:.1f}")
    return "M" + " L".join(pts)


def header_svg(mode):
    p = PALETTES[mode]
    w, h = 1280, 140
    cx, cy = 1130, 70
    rosettes = []
    for i, (R, r, d, turns, op) in enumerate(
            [(100, 37, 62, 37, .95), (100, 29, 48, 29, .55), (100, 13, 22, 13, .4)]):
        path = _rosette(cx, cy, 0.62 - i * .1, R, r, d, turns, i * .21)
        rosettes.append(f'<path d="{path}" fill="none" stroke="{p["seal"]}" '
                        f'stroke-width=".7" opacity="{op}"/>')
    waves = []
    for i in range(8):
        amp = 4 + i * .8
        ph = i * .55
        pts = " L".join(
            f"{x},{122 + amp * math.sin(x / 74 + ph) + 3 * math.sin(x / 23 + ph * 2):.1f}"
            for x in range(0, w + 1, 8))
        waves.append(f'<path d="M{pts}" fill="none" stroke="{p["line"]}" '
                     f'stroke-width=".8" opacity="{.9 - i * .07:.2f}"/>')
    sans = "-apple-system, 'Segoe UI', Helvetica, Arial, sans-serif"
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" aria-hidden="true">
<defs><clipPath id="c"><rect width="{w}" height="{h}" rx="16"/></clipPath></defs>
<g clip-path="url(#c)">
<rect width="{w}" height="{h}" fill="{p["bg"]}"/>
{chr(10).join(waves)}
{chr(10).join(rosettes)}
<circle cx="{cx}" cy="{cy}" r="9" fill="{p["seal"]}"/>
<rect x="64" y="58" width="64" height="6" rx="3" fill="{p["rule"]}"/>
<text x="64" y="104" font-family="{sans}" font-size="30" letter-spacing="7" fill="{p["sub"]}">CERTIFICATIONS</text>
</g>
</svg>
'''


# ----------------------------------------------------------------- main

def make_thumb(pdf, dest, width):
    """Render page 1 of PDF to a PNG DEST of the given pixel width. Skipped when
    DEST is already newer than the PDF. Returns True when DEST exists afterwards."""
    pdf, dest = Path(pdf), Path(dest)
    if dest.is_file() and dest.stat().st_mtime >= pdf.stat().st_mtime:
        return True
    tool = shutil.which("pdftoppm")
    if not tool:
        return dest.is_file()
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        stem = Path(tmp) / "t"
        res = subprocess.run([tool, "-png", "-singlefile", "-f", "1", "-l", "1",
                              "-scale-to-x", str(width), "-scale-to-y", "-1",
                              str(pdf), str(stem)], capture_output=True)
        if res.returncode != 0 or not stem.with_suffix(".png").is_file():
            return dest.is_file()
        shutil.move(str(stem.with_suffix(".png")), dest)
    return True


def sync_pdfs(out, pdf_found):
    """Copy certificate PDFs and their thumbnails into OUT/certificates and drop
    anything there that is no longer listed. Files are only rewritten when stale."""
    cert_root = out / "certificates"
    keep = set()
    for slug, entries in pdf_found.items():
        for e in entries:
            pdf_dest, thumb_dest = out / pdf_rel(slug, e), out / thumb_rel(slug, e)
            keep |= {pdf_dest, thumb_dest}
            pdf_dest.parent.mkdir(parents=True, exist_ok=True)
            src = e["_pdf"]
            if not pdf_dest.is_file() or pdf_dest.read_bytes() != src.read_bytes():
                shutil.copy2(src, pdf_dest)
            make_thumb(pdf_dest, thumb_dest, PDF_THUMB_RENDER_W)
    if cert_root.exists():
        for f in sorted(cert_root.rglob("*"), reverse=True):
            if f.is_file() and f not in keep:
                f.unlink()
            elif f.is_dir() and not any(f.iterdir()):
                f.rmdir()
        if not any(cert_root.iterdir()):
            cert_root.rmdir()


def build(root=DEFAULT_ROOT, out=None):
    out = Path(out) if out else Path(__file__).resolve().parent
    found = load_public(root)
    pdf_found = load_pdf_certs(root)

    badges = out / "badges"
    if badges.exists():
        shutil.rmtree(badges)
    for slug, entries in found.items():
        for e in entries:
            rel = badge_rel(slug, e)
            if rel:
                src, dest = e["_src"] / e["image"], out / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                twin = src.with_suffix(".pdf")
                if (src.suffix.lower() == ".png" and src.stat().st_size > BADGE_MAX_BYTES
                        and twin.is_file() and make_thumb(twin, dest, BADGE_RENDER_W)):
                    continue
                shutil.copyfile(src, dest)

    sync_pdfs(out, pdf_found)

    assets = out / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    for mode in PALETTES:
        (assets / f"header-{mode}.svg").write_text(header_svg(mode), encoding="utf-8")

    readme = out / "README.md"
    readme.write_text(render_readme(found, pdf_found, out), encoding="utf-8", newline="\n")
    return found, pdf_found


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=DEFAULT_ROOT)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    found, pdf_found = build(args.root, args.out)
    total = sum(len(v) for v in found.values())
    pdfs = sum(len(v) for v in pdf_found.values())
    print(f"{total} verified + {pdfs} PDF = {total + pdfs} certificates from "
          f"{plural(len(set(found) | set(pdf_found)), 'issuer')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
