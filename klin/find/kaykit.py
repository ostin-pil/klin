"""KayKit (Kay Lousberg): list the packs, or read one pack's page.

What the site exposes, checked against the live pages on 2026-12-06:

- **No feed, no sitemap, no robots.txt** (all three 404). The index,
  `https://kaylousberg.com/game-assets`, links each pack as
  `https://kaylousberg.com/game-assets/<slug>`, in single quotes. It linked 18.
- **A pack page's one download link is to itch.io**, as "Download the pack
  here". Its itch slug is not the site's (`medieval-hexagon` is
  `kaykit-medieval-hexagon` on itch), so it is read off the link.
- **The page states the licence in a sentence**: "Free for personal and
  commercial use, no attribution required. (CC0 Licensed)". It is quoted, not
  parsed into an id: the fetch adapter takes its id from a licence file or
  itch's licence row, whichever it downloads through.
- **Ten packs are mirrored on GitHub** under the user `KayKit-Game-Assets`, as
  Godot addons named `KayKit-<Name>-1.0`, each with a CC0 `LICENSE.txt`. The
  names do not follow from the site's slugs, so `MIRRORS` maps them, read off
  `api.github.com/users/KayKit-Game-Assets/repos` that day. The mirrors are
  version 1.0 and were last pushed in 2023-24, so itch.io may hold a newer
  version, and GitHub's archive zip leaves out the FBX folders (the repos'
  `.gitattributes` export-ignores them). glTF, OBJ and the texture are in it.
"""

import re

from .. import net
from . import FindError

NAME = "kaykit"
HELP = "KayKit packs by Kay Lousberg: list them, or read one pack's page"

SITE = "https://kaylousberg.com/game-assets"
GITHUB_USER = "KayKit-Game-Assets"

#: Site slug to GitHub repository, for the ten packs mirrored there.
MIRRORS = {
    "characters-adventurers": "KayKit-Character-Pack-Adventures-1.0",
    "characters-skeletons": "KayKit-Character-Pack-Skeletons-1.0",
    "city-builder-bits": "KayKit-City-Builder-Bits-1.0",
    "dungeon-remastered": "KayKit-Dungeon-Remastered-1.0",
    "furniture-bits": "KayKit-Furniture-Bits-1.0",
    "halloween-bits": "KayKit-Halloween-Bits-1.0",
    "medieval-hexagon": "KayKit-Medieval-Hexagon-Pack-1.0",
    "prototype-bits": "KayKit-Prototype-Bits-1.0",
    "restaurant-bits": "KayKit-Restaurant-Bits-1.0",
    "space-base-bits": "KayKit-Space-Base-Bits-1.0",
}

_PACK = re.compile(r"""href=['"]https://kaylousberg\.com/game-assets/([a-z0-9_-]+)['"]""", re.I)
_TITLE = re.compile(r"<title>\s*Kay Lousberg\s*(?:&middot;|·)\s*(.*?)\s*</title>", re.S | re.I)
_ITCH = re.compile(
    r"""href=['"](https://kaylousberg\.itch\.io/[a-z0-9_-]+)['"][^>]*>\s*Download the pack here""",
    re.I,
)
_LICENCE_LINE = re.compile(r"<li>((?:(?!</li>).)*CC0(?:(?!</li>).)*)</li>", re.S | re.I)


def configure(parser):
    parser.add_argument(
        "pack", nargs="?", default=None, help="a pack's slug or page url; omit to list them"
    )


def slug_of(target):
    m = re.match(r"^(?:https?://(?:www\.)?kaylousberg\.com/game-assets/)?([a-z0-9_-]+)/?$",
                 target.strip(), re.I)
    if not m:
        raise FindError("%r is not a KayKit pack slug or page url" % target)
    return m.group(1).lower()


def page_url(slug):
    return "%s/%s" % (SITE, slug)


def parse_index(html):
    seen, rows = set(), []
    for slug in _PACK.findall(html):
        slug = slug.lower()
        if slug not in seen:
            seen.add(slug)
            rows.append(slug)
    return rows


def parse_page(html, slug):
    title = _TITLE.search(html)
    itch = _ITCH.search(html)
    line = _LICENCE_LINE.search(html)
    sentence = None
    if line:
        sentence = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", line.group(1))).strip()
    repo = MIRRORS.get(slug)
    return {
        "slug": slug,
        "url": page_url(slug),
        "title": title.group(1).strip() if title else slug,
        "itch": itch.group(1) if itch else None,
        "licence_sentence": sentence,
        "github": "https://github.com/%s/%s" % (GITHUB_USER, repo) if repo else None,
        "repo": repo,
    }


def run(args, stream):
    def say(text=""):
        stream.write(text + "\n")

    if args.pack:
        slug = slug_of(args.pack)
        facts = parse_page(net.get_text(page_url(slug)), slug)
        say(facts["title"])
        say("page      %s" % facts["url"])
        say("licence   %s" % (facts["licence_sentence"] or "the page states none"))
        say("itch.io   %s" % (facts["itch"] or "no download link found"))
        if facts["itch"]:
            data = net.get_json(facts["itch"] + "/data.json")
            price = data.get("price") or "?"
            if data.get("suggested_price"):
                price += " (suggested %s)" % data["suggested_price"]
            say("price     %s" % price)
        say("github    %s" % (facts["github"] or "not mirrored"))
        say("")
        if facts["github"]:
            say("klin fetch kaykit %s   (from GitHub, no key; glTF/OBJ, no FBX)" % slug)
        say("klin fetch kaykit %s --via itch   (needs the `itch` secret)" % slug)
        return 0

    rows = parse_index(net.get_text(SITE))
    if not rows:
        raise FindError("the index linked no packs; its markup has changed")
    for slug in rows:
        say("%-28s %s" % (slug, "github" if slug in MIRRORS else "itch.io only"))
    say("")
    say("%d pack(s); %d mirrored on GitHub. Read one with `klin find kaykit <slug>`."
        % (len(rows), sum(1 for s in rows if s in MIRRORS)))
    return 0
