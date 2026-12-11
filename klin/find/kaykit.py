"""KayKit (Kay Lousberg): list the packs, or read one pack's facts.

**kaylousberg.com first, itch.io when the site will not answer.** The site is
the creator's own catalogue, so it is read first, as session 16 read it. On
2026-12-11 it answered klin with a bot check ("One moment, please...") for a
while, then served its pages again. klin does not get past such checks
(`net.get_page`). So when the site refuses, or fails in any other way, the
same facts are read from itch.io, and the output says which source spoke.

What each source exposes:

- **kaylousberg.com** (read 2026-12-06): the index,
  `https://kaylousberg.com/game-assets`, links each pack as
  `https://kaylousberg.com/game-assets/<slug>` in single quotes. It linked 18.
  A pack page's one download link is to itch.io ("Download the pack here"),
  and its slug there is often different (`medieval-hexagon` is
  `kaykit-medieval-hexagon`). The page states the licence in a sentence:
  "Free for personal and commercial use, no attribution required. (CC0
  Licensed)". There is no feed, sitemap or robots.txt.
- **itch.io** (read 2026-12-11): the profile, `https://kaylousberg.itch.io/`,
  which robots.txt allows. Each pack is a `game_cell` whose title link names
  its slug, and paid bundles carry a `price_value` tag. The page shows some
  packs twice (a featured row, then the full grid), so rows are merged by
  slug. It held 33 distinct pages, six of them "(Legacy)". Each pack's own
  page carries the `Asset license` row, and its `data.json` the price.
- **GitHub mirrors ten packs** under the user `KayKit-Game-Assets`, as Godot
  addons named `KayKit-<Name>-1.0`, each with a CC0 `LICENSE.txt`. `MIRRORS`
  maps them by itch.io slug, read off
  `api.github.com/users/KayKit-Game-Assets/repos` on 2026-12-06. They are
  version 1.0, last pushed in 2023-24, and GitHub's archive zip leaves out the
  FBX folders (their `.gitattributes` export-ignores them).

A pack is named by its kaylousberg.com slug, as in session 16. A pack the
site never listed is named by its itch.io slug. Either name, or either page's
url, is accepted.
"""

import re

from .. import net
from . import FindError

NAME = "kaykit"
HELP = "KayKit packs by Kay Lousberg: list them, or read one pack's licence and files"

SITE = "https://kaylousberg.com/game-assets"
PROFILE = "https://kaylousberg.itch.io"
GITHUB_USER = "KayKit-Game-Assets"

#: itch.io slug to GitHub repository, for the ten packs mirrored there.
MIRRORS = {
    "kaykit-adventurers": "KayKit-Character-Pack-Adventures-1.0",
    "kaykit-skeletons": "KayKit-Character-Pack-Skeletons-1.0",
    "city-builder-bits": "KayKit-City-Builder-Bits-1.0",
    "kaykit-dungeon-pack": "KayKit-Dungeon-Remastered-1.0",
    "furniture-bits": "KayKit-Furniture-Bits-1.0",
    "halloween-bits": "KayKit-Halloween-Bits-1.0",
    "kaykit-medieval-hexagon": "KayKit-Medieval-Hexagon-Pack-1.0",
    "prototype-bits": "KayKit-Prototype-Bits-1.0",
    "restaurant-bits": "KayKit-Restaurant-Bits-1.0",
    "space-base-bits": "KayKit-Space-Base-Bits-1.0",
}

#: kaylousberg.com slug to itch.io slug, where they differ. The fallback for
#: when the site cannot be asked: read off each site page's "Download the pack
#: here" link on 2026-12-06, and the itch.io profile on 2026-12-11
#: (`kaykit-dungeon-remastered` redirects to `kaykit-dungeon-pack`). When the
#: site answers, its own link wins.
ALIASES = {
    "characters-adventurers": "kaykit-adventurers",
    "characters-skeletons": "kaykit-skeletons",
    "character-animations": "kaykit-character-animations",
    "complete-kaykit-collection": "kaykit-complete",
    "dungeon-remastered": "kaykit-dungeon-pack",
    "forest-nature-pack": "kaykit-forest",
    "medieval-hexagon": "kaykit-medieval-hexagon",
    "platformer": "kaykit-platformer",
    "rpg-tools": "rpg-tools-bits",
}

#: itch.io slugs that redirect to another, seen 2026-12-06.
ITCH_REDIRECTS = {"kaykit-dungeon-remastered": "kaykit-dungeon-pack"}

#: Every kaylousberg.com slug seen on 2026-12-06. The fallback's way to tell a
#: site slug from an itch.io slug without asking the site.
SITE_SLUGS = (
    "block-bits", "character-animations", "characters-adventurers",
    "characters-skeletons", "city-builder-bits", "complete-kaykit-collection",
    "dungeon-remastered", "forest-nature-pack", "furniture-bits",
    "halloween-bits", "holiday-bits", "medieval-hexagon", "platformer",
    "prototype-bits", "resource-bits", "restaurant-bits", "rpg-tools",
    "space-base-bits",
)

_SITE_PACK = re.compile(r"""href=['"]https://kaylousberg\.com/game-assets/([a-z0-9_-]+)['"]""", re.I)
_SITE_TITLE = re.compile(r"<title>\s*Kay Lousberg\s*(?:&middot;|·)\s*(.*?)\s*</title>", re.S | re.I)
_SITE_ITCH = re.compile(
    r"""href=['"]https://kaylousberg\.itch\.io/([a-z0-9_-]+)/?['"][^>]*>\s*Download the pack here""",
    re.I,
)
_LICENCE_LINE = re.compile(r"<li>((?:(?!</li>).)*CC0(?:(?!</li>).)*)</li>", re.S | re.I)
_CELL = re.compile(r'class="game_cell[ "]')
_LINK = re.compile(
    r'href="https://kaylousberg\.itch\.io/([a-z0-9_-]+)"[^>]*class="title game_link"[^>]*>([^<]*)</a>',
    re.I,
)
_PRICE = re.compile(r'<div class="price_value">\s*([^<]+?)\s*</div>', re.I)


def configure(parser):
    parser.add_argument(
        "pack", nargs="?", default=None,
        help="a pack's kaylousberg.com or itch.io slug or url; omit to list",
    )


def slug_of(target):
    """`(slug, where)`: the name given, and `site`, `itch` or None if unsaid."""
    m = re.match(
        r"^(?:https?://(kaylousberg\.itch\.io|(?:www\.)?kaylousberg\.com/game-assets)/)?"
        r"([a-z0-9_-]+)/?$",
        target.strip(), re.I,
    )
    if not m:
        raise FindError("%r is not a KayKit pack slug or url" % target)
    host = (m.group(1) or "").lower()
    where = "itch" if host.endswith("itch.io") else ("site" if host else None)
    return m.group(2).lower(), where


def site_url(slug):
    return "%s/%s" % (SITE, slug)


def itch_url(slug):
    return "%s/%s" % (PROFILE, slug)


def mirror(itch_slug):
    repo = MIRRORS.get(itch_slug)
    return repo, ("https://github.com/%s/%s" % (GITHUB_USER, repo) if repo else None)


def parse_site_index(html):
    seen, rows = set(), []
    for slug in _SITE_PACK.findall(html):
        slug = slug.lower()
        if slug not in seen:
            seen.add(slug)
            rows.append(slug)
    return rows


def parse_site_page(html):
    """`(title, itch slug, licence sentence)`, each None when absent."""
    title = _SITE_TITLE.search(html)
    itch = _SITE_ITCH.search(html)
    line = _LICENCE_LINE.search(html)
    sentence = None
    if line:
        sentence = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", line.group(1))).strip()
    return (
        title.group(1).strip() if title else None,
        itch.group(1).lower() if itch else None,
        sentence,
    )


def parse_profile(html):
    """`[{"slug", "title", "price"}]`, once each, in the profile's order.

    A pack shown twice keeps its first title and any price either listing
    shows, because the featured row and the grid do not both carry the tag.
    """
    rows, by_slug = [], {}
    for cell in _CELL.split(html)[1:]:
        link = _LINK.search(cell)
        if not link:
            continue
        slug = link.group(1).lower()
        price = _PRICE.search(cell)
        if slug in by_slug:
            if price and not by_slug[slug]["price"]:
                by_slug[slug]["price"] = price.group(1)
            continue
        row = {"slug": slug, "title": link.group(2).strip(), "price": price.group(1) if price else None}
        by_slug[slug] = row
        rows.append(row)
    return rows


def _site_slug_for(itch_slug):
    for site, itch in ALIASES.items():
        if itch == itch_slug:
            return site
    return itch_slug if itch_slug in SITE_SLUGS else None


def resolve(target, get_page=None):
    """Everything known about one pack, from the site first and itch.io after.

    Returns a dict: `slug` (the pack's name: its site slug, else its itch.io
    slug), `site` and `itch` (the slugs, either may be None for the site),
    `title`, `sentence` (the site's licence sentence), `source` (`site` or
    `itch`, whichever named the itch.io page), `note` (why the site was not
    the source, else None), and `repo` and `github` for a mirror.

    Never raises on the site's account. A refusal or a failure there is the
    `note`, and the pack is still resolved from the tables and itch.io.
    """
    get_page = get_page or net.get_page
    given, where = slug_of(target)
    if where == "itch":
        itch = ITCH_REDIRECTS.get(given, given)
        site = _site_slug_for(itch)
    elif where == "site" or given in SITE_SLUGS:
        site = given
        itch = ALIASES.get(given, given)
    else:
        itch = ITCH_REDIRECTS.get(given, given)
        site = _site_slug_for(itch)

    facts = {"site": site, "itch": itch, "title": None, "sentence": None,
             "source": "itch", "note": None}
    if site:
        try:
            title, linked, sentence = parse_site_page(get_page(site_url(site)))
        except net.NetError as exc:
            facts["note"] = str(exc)
        else:
            facts["title"], facts["sentence"] = title, sentence
            if linked:
                facts["itch"] = ITCH_REDIRECTS.get(linked, linked)
                facts["source"] = "site"
            else:
                facts["note"] = "%s links no itch.io page" % site_url(site)
    else:
        facts["note"] = "kaylousberg.com has no page for this pack"

    facts["slug"] = site or facts["itch"]
    facts["repo"], facts["github"] = mirror(facts["itch"])
    return facts


def list_packs(get_page=None):
    """`(rows, source, note)`: the site's index, or the itch.io profile.

    Site rows carry the site slug and no price, since the site shows none.
    Profile rows carry the itch.io slug and any price tag the profile shows.
    """
    get_page = get_page or net.get_page
    try:
        slugs = parse_site_index(get_page(SITE))
    except net.NetError as exc:
        note = str(exc)
    else:
        if slugs:
            rows = [{"slug": s, "itch": ALIASES.get(s, s), "title": None, "price": None}
                    for s in slugs]
            return rows, "site", None
        note = "%s linked no packs; its markup has changed" % SITE
    rows = parse_profile(get_page(PROFILE + "/"))
    for row in rows:
        row["itch"] = row["slug"]
    if not rows:
        raise FindError("neither kaylousberg.com nor the itch.io profile listed any pack")
    return rows, "itch", note


def run(args, stream):
    from ..fetch import _itchio

    def say(text=""):
        stream.write(text + "\n")

    if args.pack:
        facts = resolve(args.pack)
        url = itch_url(facts["itch"])
        data, page, _ = _itchio.game(url)
        say(facts["title"] or data.get("title") or facts["slug"])
        if facts["site"] and facts["source"] == "site":
            say("site      %s" % site_url(facts["site"]))
        say("itch.io   %s  (named by %s)" % (url, "the site" if facts["source"] == "site" else "klin's table"))
        price = data.get("price") or "?"
        if data.get("suggested_price"):
            price += " (suggested %s)" % data["suggested_price"]
        say("price     %s" % price)
        say("licence   %s" % (facts["sentence"] or "the site was not read"))
        text, href = _itchio.licence_row(page)
        say("itch row  %s" % ("%s (%s)" % (text, href) if text else "the page sets no Asset license row"))
        for item in page.uploads:
            say("file      %s  %s  %s" % (item["name"], item["size"], item["min_price"] or "free"))
        say("github    %s" % (facts["github"] or "not mirrored"))
        if facts["note"]:
            say("")
            say("note: %s" % facts["note"])
        say("")
        if facts["github"]:
            say("klin fetch kaykit %s   (from GitHub, no key; glTF/OBJ, no FBX)" % facts["slug"])
        say("klin fetch kaykit %s --via itch   (needs the `itch` secret)" % facts["slug"])
        return 0

    rows, source, note = list_packs()
    if note:
        say("note: %s" % note)
        say("listing KayKit's itch.io profile instead.")
        say("")
    for row in rows:
        where = "github" if row["itch"] in MIRRORS else "itch.io"
        if source == "site":
            say("%-28s %s" % (row["slug"], where))
        else:
            say("%-30s %-8s %-8s %s" % (row["slug"], row["price"] or "free?", where, row["title"]))
    say("")
    say("%d pack(s) from %s; %d mirrored on GitHub. Read one with `klin find kaykit <slug>`."
        % (len(rows), "kaylousberg.com" if source == "site" else "itch.io",
           sum(1 for r in rows if r["itch"] in MIRRORS)))
    return 0
