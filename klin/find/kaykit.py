"""KayKit (Kay Lousberg): list the packs, or read one pack's facts.

**The catalogue is itch.io, and kaylousberg.com is optional.** On 2026-12-11
kaylousberg.com began answering klin with a bot check ("One moment,
please...") where on 2026-12-06 it had served its pack pages. klin does not get
past such checks (`net.get_page`). Everything klin needs is also on itch.io
and GitHub, which still answer:

- **The list** is the profile page, `https://kaylousberg.itch.io/`, which
  robots.txt allows. Each pack is a `game_cell` whose title link names its
  slug. Paid bundles carry a `price_value` tag. The page shows some packs
  twice (a featured row, then the full grid), so rows are merged by slug. On
  2026-12-11 it held 33 distinct pages, six of them titled "(Legacy)".
- **The licence and price** are each pack's itch.io page: the `Asset license`
  row ("Creative Commons Zero v1.0 Universal" on the pages read) and the
  public `data.json`.
- **Ten packs are mirrored on GitHub** under the user `KayKit-Game-Assets`, as
  Godot addons named `KayKit-<Name>-1.0`, each with a CC0 `LICENSE.txt`. The
  repository names do not follow from the slugs, so `MIRRORS` maps them, read
  off `api.github.com/users/KayKit-Game-Assets/repos` on 2026-12-06. The
  mirrors are version 1.0, last pushed in 2023-24, and GitHub's archive zip
  leaves out the FBX folders (their `.gitattributes` export-ignores them).

kaylousberg.com's own sentence ("Free for personal and commercial use, no
attribution required. (CC0 Licensed)") is quoted when the site answers, and
its absence is reported, never filled in.

Session 16 named packs by kaylousberg.com's slugs. Those still work through
`ALIASES`, but a pack's id is now its itch.io slug.
"""

import re

from .. import net
from . import FindError

NAME = "kaykit"
HELP = "KayKit packs by Kay Lousberg: list them, or read one pack's licence and files"

PROFILE = "https://kaylousberg.itch.io"
SITE = "https://kaylousberg.com/game-assets"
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

#: kaylousberg.com slug to itch.io slug, where they differ. Read off each site
#: page's "Download the pack here" link on 2026-12-06, and the itch.io
#: profile on 2026-12-11 (`kaykit-dungeon-remastered` redirects to
#: `kaykit-dungeon-pack`).
ALIASES = {
    "characters-adventurers": "kaykit-adventurers",
    "characters-skeletons": "kaykit-skeletons",
    "character-animations": "kaykit-character-animations",
    "complete-kaykit-collection": "kaykit-complete",
    "dungeon-remastered": "kaykit-dungeon-pack",
    "kaykit-dungeon-remastered": "kaykit-dungeon-pack",
    "forest-nature-pack": "kaykit-forest",
    "medieval-hexagon": "kaykit-medieval-hexagon",
    "platformer": "kaykit-platformer",
    "rpg-tools": "rpg-tools-bits",
}

#: Every kaylousberg.com slug seen on 2026-12-06, so a pack's site page can be
#: tried for its sentence. A slug the site never had is not guessed at.
SITE_SLUGS = (
    "block-bits", "character-animations", "characters-adventurers",
    "characters-skeletons", "city-builder-bits", "complete-kaykit-collection",
    "dungeon-remastered", "forest-nature-pack", "furniture-bits",
    "halloween-bits", "holiday-bits", "medieval-hexagon", "platformer",
    "prototype-bits", "resource-bits", "restaurant-bits", "rpg-tools",
    "space-base-bits",
)

_CELL = re.compile(r'class="game_cell[ "]')
_LINK = re.compile(
    r'href="https://kaylousberg\.itch\.io/([a-z0-9_-]+)"[^>]*class="title game_link"[^>]*>([^<]*)</a>',
    re.I,
)
_PRICE = re.compile(r'<div class="price_value">\s*([^<]+?)\s*</div>', re.I)
_LICENCE_LINE = re.compile(r"<li>((?:(?!</li>).)*CC0(?:(?!</li>).)*)</li>", re.S | re.I)


def configure(parser):
    parser.add_argument(
        "pack", nargs="?", default=None,
        help="a pack's itch.io slug or url (kaylousberg.com slugs work too); omit to list",
    )


def slug_of(target):
    """The pack's itch.io slug, from an itch.io url, a site url or a slug."""
    text = target.strip()
    m = re.match(
        r"^(?:https?://(?:kaylousberg\.itch\.io|(?:www\.)?kaylousberg\.com/game-assets)/)?"
        r"([a-z0-9_-]+)/?$",
        text, re.I,
    )
    if not m:
        raise FindError("%r is not a KayKit pack slug or url" % target)
    slug = m.group(1).lower()
    return ALIASES.get(slug, slug)


def page_url(slug):
    return "%s/%s" % (PROFILE, slug)


def site_slug(slug):
    """The pack's kaylousberg.com slug, or None when the site never had one."""
    for site, itch in ALIASES.items():
        if itch == slug and site in SITE_SLUGS:
            return site
    return slug if slug in SITE_SLUGS else None


def mirror(slug):
    repo = MIRRORS.get(slug)
    return repo, ("https://github.com/%s/%s" % (GITHUB_USER, repo) if repo else None)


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


def parse_site_sentence(html):
    """The site page's CC0 sentence, or None."""
    line = _LICENCE_LINE.search(html or "")
    if not line:
        return None
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", line.group(1))).strip()


def site_sentence(slug, get_page=None):
    """`(sentence, note)`: the site's licence sentence, or why there is none.

    Never raises. The site is a second witness to the licence, so its silence
    is reported and the pack is still read from itch.io and GitHub.
    """
    get_page = get_page or net.get_page
    site = site_slug(slug)
    if not site:
        return None, "kaylousberg.com has no page for this pack"
    url = "%s/%s" % (SITE, site)
    try:
        sentence = parse_site_sentence(get_page(url))
    except net.NetError as exc:
        return None, str(exc)
    if not sentence:
        return None, "%s states no CC0 sentence" % url
    return sentence, None


def run(args, stream):
    from ..fetch import _itchio

    def say(text=""):
        stream.write(text + "\n")

    if args.pack:
        slug = slug_of(args.pack)
        url = page_url(slug)
        data, facts, _ = _itchio.game(url)
        say(data.get("title") or slug)
        say("itch.io   %s" % url)
        price = data.get("price") or "?"
        if data.get("suggested_price"):
            price += " (suggested %s)" % data["suggested_price"]
        say("price     %s" % price)
        text, href = _itchio.licence_row(facts)
        say("licence   %s" % ("%s (%s)" % (text, href) if text else "the page sets no Asset license row"))
        for item in facts.uploads:
            if item.get("min_price"):
                say("file      %s  %s  (%s)" % (item["name"], item["size"], item["min_price"]))
            else:
                say("file      %s  %s  free" % (item["name"], item["size"]))
        repo, github = mirror(slug)
        say("github    %s" % (github or "not mirrored"))
        sentence, note = site_sentence(slug)
        say("site      %s" % (sentence or note))
        say("")
        if github:
            say("klin fetch kaykit %s   (from GitHub, no key; glTF/OBJ, no FBX)" % slug)
        say("klin fetch kaykit %s --via itch   (needs the `itch` secret)" % slug)
        return 0

    rows = parse_profile(net.get_page(PROFILE + "/"))
    if not rows:
        raise FindError("the itch.io profile listed no packs; its markup has changed")
    for row in rows:
        where = "github" if row["slug"] in MIRRORS else "itch.io"
        say("%-30s %-8s %-8s %s" % (row["slug"], row["price"] or "free?", where, row["title"]))
    say("")
    say("%d pack(s); %d mirrored on GitHub. \"free?\" means the profile shows no"
        % (len(rows), sum(1 for r in rows if r["slug"] in MIRRORS)))
    say("price tag; read one with `klin find kaykit <slug>` before believing it.")
    return 0
