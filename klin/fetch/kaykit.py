"""KayKit (Kay Lousberg): one pack, from GitHub where mirrored, else itch.io.

**GitHub, the default for the ten mirrored packs.** No key and no robots.txt
question. The repository's head commit is read once and every URL is pinned to
it, so the record names the exact bytes. The licence is the repository's
`LICENSE.txt` at that commit, recorded whole. It becomes `CC0-1.0` only when
it says "Creative Commons Zero" and links the CC0 1.0 deed; otherwise it is
recorded as `LicenseRef-KayKit` for a person. GitHub's own licence field says
`NOASSERTION` for these repositories, so it is not read.

GitHub's archive zip keeps only what the repository's `.gitattributes` does
not export-ignore, which for these packs drops the FBX folders. The record's
notes say so. A pack needed as FBX comes `--via itch`.

**itch.io, for the rest and on request (`--via itch`).** The free tier only,
through the API with the `itch` secret. Its licence is itch's `Asset license`
row, which on KayKit's pages reads "Creative Commons Zero v1.0 Universal". The
paid Extra and Source tiers are never taken. KayKit's site quotes the same
CC0 sentence for every pack, and it goes into the notes beside whichever
licence was recorded.
"""

import re

from .. import net
from ..find import kaykit as site
from . import (
    FetchError,
    _itchio,
    classify,
    finish,
    library_path,
    record_pack,
    report_classification,
    spdx_text,
    write_sidecar,
)

NAME = "kaykit"
HELP = "a KayKit pack: GitHub mirror by default, --via itch needs the `itch` secret"

API = "https://api.github.com/repos/%s/%s/commits/HEAD"
RAW = "https://raw.githubusercontent.com/%s/%s/%s/LICENSE.txt"
ZIP = "https://codeload.github.com/%s/%s/zip/%s"
CC0_DEED = "creativecommons.org/publicdomain/zero/1.0"


def configure(parser):
    parser.add_argument("pack", help="the pack's slug, as `klin find kaykit` lists it")
    parser.add_argument(
        "--via",
        choices=("github", "itch"),
        default=None,
        help="where to download from; GitHub when the pack is mirrored there",
    )
    parser.add_argument(
        "--upload", default=None, help="which free itch.io file, when there are several"
    )


def licence_from_file(text):
    """`CC0-1.0` for a CC0 licence file, else a `LicenseRef-` for a person."""
    if text and "creative commons zero" in text.lower() and CC0_DEED in text:
        return "CC0-1.0"
    return "LicenseRef-KayKit"


def run(args, ctx):
    slug = site.slug_of(args.pack)
    facts = site.parse_page(net.get_text(site.page_url(slug)), slug)
    via = args.via or ("github" if facts["repo"] else "itch")
    if via == "github" and not facts["repo"]:
        raise FetchError(
            "%s is not mirrored on GitHub; fetch it --via itch" % slug
        )

    record = record_pack(NAME, slug, facts["url"])
    record["author"]["name"] = "Kay Lousberg"
    record["author"]["url"] = "https://kaylousberg.com"
    if facts["licence_sentence"]:
        record["notes"] = 'kaylousberg.com says: "%s"' % facts["licence_sentence"]
    ctx.say("%s, via %s" % (facts["title"], via))

    if via == "itch":
        if not facts["itch"]:
            raise FetchError("%s links no itch.io page" % facts["url"])
        data, page, _ = _itchio.game(facts["itch"])
        text, href = _itchio.licence_row(page)
        ident, name, link = _itchio.licence_fields(text, href)
        record["licence"]["id"] = ident
        record["licence"]["name"] = name
        record["licence"]["url"] = link
        spdx_text(ctx, record)
        how, found = classify(ctx, record)
        report_classification(ctx, record, how, found)
        return _itchio.fetch_upload(ctx, record, facts["itch"], NAME, slug, data, page)

    owner, repo = site.GITHUB_USER, facts["repo"]
    commit = net.get_json(API % (owner, repo))
    sha = commit.get("sha")
    if not sha or not re.match(r"^[0-9a-f]{40}$", sha):
        raise FetchError("GitHub returned no commit for %s/%s" % (owner, repo))
    licence_url = RAW % (owner, repo, sha)
    text = net.get_text(licence_url)

    record["source"]["mirror_of"] = "https://github.com/%s/%s/tree/%s" % (owner, repo, sha)
    record["source"]["upstream_version"] = sha
    record["licence"]["id"] = licence_from_file(text)
    record["licence"]["name"] = "Creative Commons Zero v1.0 Universal" if record[
        "licence"]["id"] == "CC0-1.0" else "the pack's LICENSE.txt"
    record["licence"]["url"] = licence_url
    record["licence"]["text"] = text
    ctx.say("licence text: %d characters from %s" % (len(text), licence_url))
    how, found = classify(ctx, record)
    report_classification(ctx, record, how, found)

    url = ZIP % (owner, repo, sha)
    filename = "%s-%s.zip" % (repo, sha[:12])
    dest = library_path(ctx, NAME, slug, filename)
    if args.dry_run:
        ctx.say("dry run: would fetch %s" % url)
        ctx.say("      to %s" % dest)
        return 0
    if args.adopt:
        raise FetchError(
            "--adopt is for a file downloaded by hand from itch.io; give --via itch too"
        )

    write_sidecar(dest, {"commit": commit, "page": facts})
    ctx.say("fetching %s" % url)
    got = net.download(url, dest, resume=False, stream=ctx.stream, force=args.force)
    record["notes"] = " ".join(filter(None, [
        record.get("notes"),
        "GitHub's archive of commit %s; the repository's .gitattributes "
        "export-ignores the FBX folders, so the zip holds glTF, OBJ and the "
        "texture only." % sha[:12],
    ]))
    return finish(ctx, record, got)
