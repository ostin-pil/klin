"""Quaternius: one pack, with the licence its own page states.

The licence comes from quaternius.com, not from itch.io, because the creator's
page is the one that distinguishes CC0 from QAL (`klin.find.quaternius` says
how it reads them). `CC0` linked to the CC0 deed becomes `CC0-1.0`. `QAL` is
recorded as `LicenseRef-Quaternius-QAL` with the text of `/license.html`, and
left for a person to classify: it allows commercial use and forbids
redistributing the files, which is no family klin can name on its own.

Where the bytes come from depends on the pack:

- **itch.io** (the newer packs): the free `[Standard]` file, through the API
  with the `itch` secret, as `klin fetch itch` does. The paid `[Source]` file
  is never taken.
- **Google Drive** (the older packs): Drive answers scripted downloads with a
  quota error, so klin does not try. Download the folder in a browser, which
  zips it, and record the zip with `--adopt <path>`. The record then names
  the page and the Drive folder it came from.
"""

import re

from .. import net
from ..find import quaternius as site
from . import (
    FetchError,
    _itchio,
    adopt,
    classify,
    finish,
    record_pack,
    report_classification,
    spdx_text,
    write_sidecar_beside,
)

NAME = "quaternius"
HELP = "a Quaternius pack: itch.io packs need the `itch` secret, Drive packs --adopt"


def configure(parser):
    parser.add_argument("pack", help="the pack's slug, as `klin find quaternius` lists it")
    parser.add_argument(
        "--upload", default=None, help="which free itch.io file, when there are several"
    )


def _plain(html):
    """A licence page's words, without its markup."""
    body = re.sub(r"(?is)<(script|style|nav|header|footer)\b.*?</\1>", " ", html)
    body = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</h\d>", "\n", body)
    body = re.sub(r"<[^>]+>", " ", body)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in body.splitlines()]
    return "\n".join(line for line in lines if line)


def run(args, ctx):
    slug = site.slug_of(args.pack)
    facts = site.parse_page(net.get_page(site.page_url(slug)), slug)
    if not facts["licence"]:
        raise FetchError(
            "%s states no licence in its details panel; klin will not record a "
            "pack whose licence it cannot quote" % facts["url"]
        )

    record = record_pack(NAME, slug, facts["url"])
    record["author"]["name"] = "Quaternius"
    record["author"]["url"] = site.SITE
    record["source"]["upstream_version"] = facts["released"]
    ident, mapped = site.licence_id(facts)
    record["licence"]["id"] = ident
    record["licence"]["name"] = facts["licence"]
    record["licence"]["url"] = facts["licence_url"]
    if not mapped and facts["licence_url"] and facts["licence_url"].startswith(site.SITE):
        text = _plain(net.get_page(facts["licence_url"]))
        if text:
            record["licence"]["text"] = text
            ctx.say("licence text: %d characters from %s" % (len(text), facts["licence_url"]))
    spdx_text(ctx, record)

    ctx.say("%s (%s)" % (facts["title"], facts["released"] or "undated"))
    ctx.say("formats: %s" % (", ".join(facts["formats"]) or "not listed"))
    how, found = classify(ctx, record)
    report_classification(ctx, record, how, found)

    if facts["host"] == "itch":
        url = facts["itch"]
        data, page, _ = _itchio.game(url)
        row, _ = _itchio.licence_row(page)
        if row:
            ctx.say("itch.io's Asset license row says: %s" % row)
        return _itchio.fetch_upload(ctx, record, url, NAME, slug, data, page)

    if facts["host"] == "drive":
        record["source"]["mirror_of"] = facts["drive"]
        if not args.adopt:
            ctx.say("")
            ctx.say("This pack is a Google Drive folder, and Drive refuses scripted")
            ctx.say("downloads of it with a quota error. Download it in a browser:")
            ctx.say("  %s" % facts["drive"])
            ctx.say("then record the zip Drive gives you:")
            ctx.say("  klin fetch quaternius %s --adopt <path to the zip>" % slug)
            return 0 if args.dry_run else 2
        got = adopt(ctx, args.adopt)
        write_sidecar_beside(got["path"], facts)
        record["notes"] = (
            "downloaded in a browser from the Google Drive folder %s and adopted; "
            "the hash is of the file as saved, and Drive publishes none to "
            "compare against." % facts["drive"]
        )
        return finish(ctx, record, got)

    raise FetchError("%s names no download klin recognises" % facts["url"])
