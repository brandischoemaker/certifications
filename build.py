#!/usr/bin/env python3
"""Build README.md (and its badge folder) from per-platform certs.json files.

Usage:
    python3 build.py [--root DIR] [--out DIR]

ROOT holds one folder per platform, each with certs.json (array of
{course, url, issued, image, public}) and the badge images it names.
OUT is the repository checkout (default: the folder holding this script).
Only entries with public == true are published. Output is a pure function of
the input data, so a second run on the same data rewrites identical files.
"""
import argparse
import html
import json
import math
import re
import shutil
import sys
from datetime import date
from pathlib import Path
from urllib.parse import quote

DEFAULT_ROOT = "/data/Projects/cert-runs/brandischoemaker"
OWNER = "Brandi Schoemaker"
BADGE_WIDTH = 64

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
    "googleskills": ("Google Cloud Skills Boost", "https://www.cloudskillsboost.google"),
    "cisco": ("Cisco Networking Academy", "https://www.netacad.com"),
    "qdrant": ("Qdrant", "https://qdrant.tech/course"),
    "redis": ("Redis University", "https://university.redis.io"),
    "fortinet": ("Fortinet Training Institute", "https://training.fortinet.com"),
    "greatlearning": ("Great Learning Academy", "https://www.mygreatlearning.com/academy"),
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


def verify_link(entry, course):
    url = safe_url(entry.get("url"))
    if not url:
        return ""
    return f'<a href="{esc(url)}" aria-label="Verify {course}">Verify</a>'


def credential_row(slug, entry, issuer):
    course = esc(entry["course"])
    rel = badge_rel(slug, entry)
    badge = ""
    if rel:
        badge = (f'<img src="{esc(quote(rel))}" width="{BADGE_WIDTH}" height="{BADGE_WIDTH}" '
               f'alt="{course}, {esc(issuer)} badge">')
    issued = esc(fmt_day(entry.get("issued"))).replace(" ", "&nbsp;")
    title = f"<b>{course}</b>"
    if issued:
        title += f"<br>Issued&nbsp;{issued}"
    cells = [badge, title, verify_link(entry, course)]
    return "<tr>\n" + "\n".join(f'<td valign="middle">{c}</td>' for c in cells) + "\n</tr>"


def issuer_table(slug, entries, issuer):
    heads = ["Badge", "Credential", "Verify"]
    widths = ["", ' width="100%"', ""]
    head = "<tr>\n" + "\n".join(
        f'<th align="left"{w}>{h}</th>' for h, w in zip(heads, widths)) + "\n</tr>"
    rows = [credential_row(slug, e, issuer) for e in entries]
    return '<table width="100%">\n' + head + "\n" + "\n".join(rows) + "\n</table>"


def plural(n, word):
    return f"{n} {word}" + ("" if n == 1 else "s")


def render_readme(found):
    order = sorted_issuers(found)
    total = sum(len(v) for v in found.values())
    dates = [d for v in found.values() for e in v
             if (d := parse_date(e.get("issued")))]
    updated = fmt_month(max(dates)) if dates else "soon"

    out = [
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

    if total == 0:
        out += [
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
        return "\n".join(out).rstrip() + "\n"

    out += [
        '<p align="center">',
        f'  <img alt="{plural(total, "credential")}" src="{shield("credentials", str(total))}">',
        f'  <img alt="{plural(len(order), "issuer")}" src="{shield("issuers", str(len(order)))}">',
        f'  <img alt="Last updated {updated}" src="{shield("last updated", updated)}">',
        '</p>',
        '',
    ]
    nav = " · ".join(
        f'<a href="#{slugify(issuer_name(s))}">{esc(issuer_name(s))}</a> ({len(found[s])})'
        for s in order)
    out += ['<p align="center">AI and data credentials, each one verified by its issuer.</p>', '',
            f'<p align="center">{nav}</p>', '', '---', '']

    for slug in order:
        name = issuer_name(slug)
        entries = found[slug]
        site = issuer_site(slug)
        meta = plural(len(entries), "credential")
        if site:
            meta += f' · <a href="{esc(site)}">{esc(re.sub(r"^https?://", "", site))}</a>'
        out += [f"## {name}", '', f"<sub>{meta}</sub>", '',
                issuer_table(slug, entries, name), '']

    out += [
        '---', '',
        '<p align="center"><sub>Every badge links to the issuer\'s own verification page, '
        'so each credential can be checked at the source.</sub></p>',
    ]
    return "\n".join(out).rstrip() + "\n"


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
    w, h = 1280, 300
    cx, cy = 1130, 150
    rosettes = []
    for i, (R, r, d, turns, op) in enumerate(
            [(100, 37, 62, 37, .95), (100, 29, 48, 29, .55), (100, 13, 22, 13, .4)]):
        path = _rosette(cx, cy, 1.0 - i * .17, R, r, d, turns, i * .21)
        rosettes.append(f'<path d="{path}" fill="none" stroke="{p["seal"]}" '
                        f'stroke-width=".7" opacity="{op}"/>')
    waves = []
    for i in range(8):
        amp = 9 + i * 1.6
        ph = i * .55
        pts = " L".join(
            f"{x},{278 + amp * math.sin(x / 74 + ph) + 3 * math.sin(x / 23 + ph * 2):.1f}"
            for x in range(0, w + 1, 8))
        waves.append(f'<path d="M{pts}" fill="none" stroke="{p["line"]}" '
                     f'stroke-width=".8" opacity="{.9 - i * .07:.2f}"/>')
    serif = "Georgia, 'Times New Roman', serif"
    sans = "-apple-system, 'Segoe UI', Helvetica, Arial, sans-serif"
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="{OWNER}, certifications">
<defs><clipPath id="c"><rect width="{w}" height="{h}" rx="16"/></clipPath></defs>
<g clip-path="url(#c)">
<rect width="{w}" height="{h}" fill="{p["bg"]}"/>
{chr(10).join(waves)}
{chr(10).join(rosettes)}
<circle cx="{cx}" cy="{cy}" r="9" fill="{p["seal"]}"/>
<rect x="64" y="72" width="64" height="6" rx="3" fill="{p["rule"]}"/>
<text x="64" y="128" font-family="{sans}" font-size="30" letter-spacing="7" fill="{p["sub"]}">CERTIFICATIONS</text>
<text x="60" y="224" font-family="{serif}" font-size="104" font-weight="700" fill="{p["ink"]}">{OWNER}</text>
</g>
</svg>
'''


# ----------------------------------------------------------------- main

def build(root=DEFAULT_ROOT, out=None):
    out = Path(out) if out else Path(__file__).resolve().parent
    found = load_public(root)

    badges = out / "badges"
    if badges.exists():
        shutil.rmtree(badges)
    for slug, entries in found.items():
        for e in entries:
            rel = badge_rel(slug, e)
            if rel:
                dest = out / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(e["_src"] / e["image"], dest)

    assets = out / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    for mode in PALETTES:
        (assets / f"header-{mode}.svg").write_text(header_svg(mode), encoding="utf-8")

    readme = out / "README.md"
    readme.write_text(render_readme(found), encoding="utf-8", newline="\n")
    return found


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=DEFAULT_ROOT)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    found = build(args.root, args.out)
    total = sum(len(v) for v in found.values())
    print(f"{plural(total, 'credential')} from {plural(len(found), 'issuer')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
