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
paid Extra and Source tiers are never taken.

**kaylousberg.com is not needed.** The record's source is the pack's itch.io
page, the GitHub route reads only GitHub, and the itch.io route reads only
itch.io. The site's CC0 sentence goes into the notes when the site answers.
When it does not (it answered klin with a bot check from 2026-12-11), the
notes say so and the record is otherwise the same.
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
    repo, github = site.mirror(slug)
    via = args.via or ("github" if repo else "itch")
    if via == "github" and not repo:
        raise FetchError("%s is not mirrored on GitHub; fetch it --via itch" % slug)

    url = site.page_url(slug)
    record = record_pack(NAME, slug, url)
    record["author"]["name"] = "Kay Lousberg"
    record["author"]["url"] = "https://kaylousberg.com"
    sentence, note = site.site_sentence(slug)
    if sentence:
        record["notes"] = 'kaylousberg.com says: "%s"' % sentence
    else:
        record["notes"] = "kaylousberg.com was not read: %s" % note
        ctx.say("note: %s" % note)
    ctx.say("%s, via %s" % (slug, via))

    if via == "itch":
        data, page, _ = _itchio.game(url)
        text, href = _itchio.licence_row(page)
        ident, name, link = _itchio.licence_fields(text, href)
        record["licence"]["id"] = ident
        record["licence"]["name"] = name
        record["licence"]["url"] = link
        spdx_text(ctx, record)
        how, found = classify(ctx, record)
        report_classification(ctx, record, how, found)
        return _itchio.fetch_upload(ctx, record, url, NAME, slug, data, page)

    owner = site.GITHUB_USER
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

    write_sidecar(dest, {"commit": commit, "page": url, "github": github})
    ctx.say("fetching %s" % url)
    got = net.download(url, dest, resume=False, stream=ctx.stream, force=args.force)
    record["notes"] = " ".join(filter(None, [
        record.get("notes"),
        "GitHub's archive of commit %s; the repository's .gitattributes "
        "export-ignores the FBX folders, so the zip holds glTF, OBJ and the "
        "texture only." % sha[:12],
    ]))
    return finish(ctx, record, got)
