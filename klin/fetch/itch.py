"""itch.io: one free file of a game-asset page, with the page's own licence.

`klin find itch` browses and previews; this downloads. The licence is the
page's `Asset license` row and nothing else. The row's link names one of
itch's filter slugs, and only `assets-cc0` is mapped (to `CC0-1.0`), because
it is the only slug whose wording was read on a live page. Every other row is
recorded verbatim as `LicenseRef-itch-<slug>` and classified by a person. A
page with no row is recorded with no licence at all, which the stage rule
refuses, so the gap is seen instead of filled.

The download needs an itch.io API key (`klin secret set itch`), for the reason
`_itchio` gives: the web download pages are disallowed by robots.txt. Without
a key, download in a browser and record the saved file with `--adopt`.
"""

from . import _itchio, classify, record_pack, report_classification, spdx_text

NAME = "itch"
HELP = "one free file of an itch.io asset page (download needs the `itch` secret)"


def configure(parser):
    parser.add_argument("page", help="https://author.itch.io/slug, or author/slug")
    parser.add_argument(
        "--upload", default=None, help="which free file, by its name on the page"
    )


def run(args, ctx):
    url = _itchio.page_url(args.page)
    data, facts, _ = _itchio.game(url)
    pack = _itchio.ident(url)

    record = record_pack(NAME, pack, url)
    authors = data.get("authors") or []
    if authors:
        record["author"]["name"] = ", ".join(a.get("name", "?") for a in authors)
        record["author"]["url"] = authors[0].get("url")

    text, href = _itchio.licence_row(facts)
    ident, name, link = _itchio.licence_fields(text, href)
    record["licence"]["id"] = ident
    record["licence"]["name"] = name
    record["licence"]["url"] = link
    ctx.say(data.get("title") or url)
    if text:
        ctx.say("the page's Asset license row: %s (%s)" % (text, href))
    else:
        ctx.say("the page declares no asset licence. If its description names one,")
        ctx.say("read it there and classify by hand with --families.")
    spdx_text(ctx, record)

    how, found = classify(ctx, record)
    report_classification(ctx, record, how, found)
    return _itchio.fetch_upload(ctx, record, url, NAME, pack, data, facts)
