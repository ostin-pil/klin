"""Quaternius: list the packs on quaternius.com, or read one pack's page.

What the site exposes, checked against the live pages on 2026-12-06:

- **No feed and no sitemap** (`/sitemap.xml` and `/robots.txt` both 404). The
  index, `https://quaternius.com/index.html`, links each pack once as
  `/packs/<slug>.html` followed by `<div class="PackText">Title <!--TITLE -->`.
  It linked 84 packs.
- **Each pack page states its licence in its details panel**, as a link whose
  text is `CC0` (to the CC0 1.0 deed) or `QAL` (to `/license.html`, the
  Quaternius Asset License). 82 pages said CC0 and two said QAL
  (`bestiarydungeonmonsterskit`, `charactersfantasyraces`). QAL allows
  commercial use without credit and forbids redistributing the files, so it is
  not CC0 and is never read as one.
- **The download is hosted in one of two places.** Older packs link a Google
  Drive folder of loose files (71 of them). Drive refused even a small file
  with "Quota exceeded" on 2026-11-22 and again on 2026-12-06, so klin does not
  fetch from it. Newer packs name an itch.io page in the page's
  `Itch.attachBuyButton(..., {game: "<slug>"})` call (13 of them). Older pages
  carry the same call with `game: ""`, which means none.
- **Formats** are the `tags` divs in the panel's Formats row: FBX, OBJ, Blend,
  and glTF on newer packs.

Every model is also on Poly Pizza (`poly.pizza/u/Quaternius`) as a CC0 GLB,
one model at a time. That is a different provider and not read here.
"""

import re

from .. import net
from . import FindError

NAME = "quaternius"
HELP = "Quaternius packs: list them, or read one pack's licence, formats and host"

SITE = "https://quaternius.com"
INDEX = SITE + "/index.html"
CC0_DEED = "creativecommons.org/publicdomain/zero/1.0"

_PACK = re.compile(
    r'href="/packs/([a-z0-9_-]+)\.html"[^>]*>.*?<div class="PackText">\s*(.*?)\s*<!--TITLE',
    re.S | re.I,
)
_TITLE = re.compile(r"<title>\s*Quaternius\s*.\s*(.*?)\s*</title>", re.S | re.I)
_DATE = re.compile(r'class="titleDate"[^>]*>.*?</i>\s*([^<]+?)\s*</div>', re.S | re.I)
_LICENCE = re.compile(
    r'License\s*<div class="text-right">\s*<a href="([^"]+)"[^>]*>\s*([^<]+?)\s*</a>',
    re.S | re.I,
)
_TAG = re.compile(r'<div class="text-right tags">\s*([^<]+?)\s*</div>', re.I)
_ITCH_GAME = re.compile(r'user:\s*"quaternius",\s*game:\s*"([^"]*)"', re.I)
_DRIVE = re.compile(r"drive\.google\.com/drive/folders/([A-Za-z0-9_-]+)", re.I)


def configure(parser):
    parser.add_argument(
        "pack", nargs="?", default=None, help="a pack's slug or page url; omit to list them all"
    )


def slug_of(target):
    m = re.match(r"^(?:https?://(?:www\.)?quaternius\.com)?/?(?:packs/)?([a-z0-9_-]+)(?:\.html)?/?$",
                 target.strip(), re.I)
    if not m:
        raise FindError("%r is not a Quaternius pack slug or page url" % target)
    return m.group(1).lower()


def page_url(slug):
    return "%s/packs/%s.html" % (SITE, slug)


def parse_index(html):
    """`[(slug, title)]`, once each, in the index's order."""
    seen, rows = set(), []
    for slug, title in _PACK.findall(html):
        slug = slug.lower()
        if slug in seen:
            continue
        seen.add(slug)
        rows.append((slug, re.sub(r"\s+", " ", title).strip()))
    return rows


def _formats_block(html):
    """The Formats row: from its icon to the next row of the panel."""
    start = html.lower().find("formats.svg")
    if start < 0:
        return ""
    end = html.find('class="infoitem"', start)
    return html[start:end if end > 0 else start + 2000]


def parse_page(html, slug):
    """What one pack page says, as a dict. Nothing is inferred.

    `licence` is the link's own text (`CC0`, `QAL`), `licence_url` its target
    made absolute, and `host` is `itch`, `drive` or None.
    """
    title = _TITLE.search(html)
    date = _DATE.search(html)
    licence = _LICENCE.search(html)
    block = _formats_block(html)
    itch = _ITCH_GAME.search(html)
    drive = _DRIVE.search(html)

    facts = {
        "slug": slug,
        "url": page_url(slug),
        "title": title.group(1).strip() if title else slug,
        "released": date.group(1).strip() if date else None,
        "formats": _TAG.findall(block),
        "licence": licence.group(2).strip() if licence else None,
        "licence_url": None,
        "itch": None,
        "drive": None,
        "host": None,
    }
    if licence:
        href = licence.group(1).strip()
        facts["licence_url"] = SITE + href if href.startswith("/") else href
    if itch and itch.group(1).strip():
        facts["itch"] = "https://quaternius.itch.io/%s" % itch.group(1).strip()
        facts["host"] = "itch"
    elif drive:
        facts["drive"] = "https://drive.google.com/drive/folders/%s" % drive.group(1)
        facts["host"] = "drive"
    return facts


def licence_id(facts):
    """`(id, mapped)`: `CC0-1.0` only for a CC0 link to the CC0 deed."""
    text = facts.get("licence")
    url = facts.get("licence_url") or ""
    if not text:
        return None, False
    if text.upper() == "CC0" and CC0_DEED in url:
        return "CC0-1.0", True
    if text.upper() == "QAL":
        return "LicenseRef-Quaternius-QAL", False
    return "LicenseRef-quaternius-%s" % re.sub(r"[^A-Za-z0-9.-]+", "-", text), False


def run(args, stream):
    def say(text=""):
        stream.write(text + "\n")

    if args.pack:
        slug = slug_of(args.pack)
        facts = parse_page(net.get_text(page_url(slug)), slug)
        say(facts["title"])
        say("page      %s" % facts["url"])
        if facts["released"]:
            say("released  %s" % facts["released"])
        say("formats   %s" % (", ".join(facts["formats"]) or "not listed"))
        say("licence   %s  %s" % (facts["licence"] or "not stated", facts["licence_url"] or ""))
        if facts["host"] == "itch":
            say("download  %s" % facts["itch"])
            say("")
            say("klin fetch quaternius %s   (needs the `itch` secret)" % slug)
        elif facts["host"] == "drive":
            say("download  %s  (Google Drive)" % facts["drive"])
            say("")
            say("Drive refuses scripted downloads of these folders with a quota")
            say("error. Download the folder in a browser (Drive zips it), then:")
            say("klin fetch quaternius %s --adopt <the zip>" % slug)
        else:
            say("download  the page names no download klin recognises")
        if facts["licence"] and facts["licence"].upper() == "QAL":
            say("")
            say("QAL is Quaternius's own licence: commercial use without credit, but")
            say("the files themselves may not be redistributed. Read %s" % facts["licence_url"])
        return 0

    rows = parse_index(net.get_text(INDEX))
    if not rows:
        raise FindError("the index linked no packs; its markup has changed")
    for slug, title in rows:
        say("%-34s %s" % (slug, title))
    say("")
    say("%d pack(s). Read one with `klin find quaternius <slug>`: the licence is" % len(rows))
    say("per pack (CC0 or QAL), so the index alone settles nothing.")
    return 0
