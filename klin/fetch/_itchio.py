"""What the itch.io adapters share: a page's facts, its free files, a download.

Not an adapter itself (the leading underscore keeps discovery away from it).
`itch`, `quaternius` and `kaykit` all end up downloading from itch.io, so the
rules for doing that live here once.

What itch.io exposes, checked against the live site on 2026-12-06:

- **`<page>/data.json` is public**: the game id, title, authors and price. No
  licence and no file list.
- **The page itself is server-rendered.** Its info table carries an
  `Asset license` row when the creator set one, whose link names a filter slug
  such as `assets-cc0`. Its file list carries every upload's display name, and
  a `min_price` line ("if you pay $14.99 USD or more") under each paid tier.
  KayKit's Medieval Hexagon page lists Free, Extra ($9.99) and Source Files
  ($14.99), and Quaternius's Downtown City lists `[Standard].zip` free and
  `[Source].zip` at $14.99.
- **robots.txt forbids the download pages.** `itch.io/robots.txt` disallows
  `/game/download/`, and every creator subdomain's disallows `/*/download/`.
  The browser's "No thanks, just take me to the downloads" flow goes through
  those pages, so klin does not script it.
- **The API with a key is the sanctioned route.** `api.itch.io` takes
  `Authorization: Bearer <key>` (itch's server-side docs). itch-dl, the
  open-source downloader, lists a game's files with `/games/<id>/uploads` and
  fetches one with `/uploads/<id>/download`, and its README says this works for
  free games the key's owner never bought. *That last claim is inherited, not
  yet run here: it needs the owner's key.*

So a file is downloaded only when **both** sides call it free: the page shows
no `min_price` under it, and the API's record of it carries no price. A paid
tier the API happened to return would otherwise be one quiet mistake away.
"""

import json
import re
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .. import net
from . import FetchError

API = "https://api.itch.io"

#: itch's own licence filter slugs, mapped only where the mapping is exact. The
#: page's link text for `assets-cc0` reads "Creative Commons Zero v1.0
#: Universal" (seen 2026-12-06 on both Quaternius's and KayKit's pages). Every
#: other slug is recorded verbatim as a `LicenseRef-` and left for a person.
LICENCE_SLUGS = {"assets-cc0": "CC0-1.0"}

#: The secret holding the itch.io API key: `klin secret set itch`.
SECRET = "itch"


def page_url(target):
    """`https://author.itch.io/slug`, from that or from `author/slug`."""
    target = target.strip()
    if re.match(r"^https://[a-z0-9_-]+\.itch\.io/[a-z0-9_-]+/?$", target, re.I):
        return target.rstrip("/")
    m = re.match(r"^([a-z0-9_-]+)/([a-z0-9_-]+)$", target, re.I)
    if m:
        return "https://%s.itch.io/%s" % (m.group(1).lower(), m.group(2).lower())
    raise FetchError("%r is neither an itch.io project url nor author/slug" % target)


def ident(url):
    """`author--slug`, the record id's tail and the library folder's name."""
    parts = urlsplit(url)
    author = parts.netloc.split(".")[0]
    slug = parts.path.strip("/")
    return "%s--%s" % (author, slug)


class PageFacts(HTMLParser):
    """The info table (with each value's first link) and the file list.

    `rows` is `[(label, text, href)]`. `uploads` is `[{"name", "size",
    "min_price"}]`, where `min_price` is the page's own words or None.
    """

    def __init__(self):
        HTMLParser.__init__(self)
        self.rows = []
        self.uploads = []
        self._panel = 0
        self._cells = None
        self._href = None
        self._in_cell = False
        self._upload_depth = 0
        self._in_name = False
        self._in_size = False
        self._in_price = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = (attrs.get("class") or "").split()
        if tag == "div":
            if "game_info_panel_widget" in classes:
                self._panel = 1
            elif self._panel:
                self._panel += 1
            if "upload" in classes and not self._upload_depth:
                self._upload_depth = 1
                self.uploads.append({"name": "", "size": "", "min_price": None})
            elif self._upload_depth:
                self._upload_depth += 1
                if "min_price" in classes:
                    self._in_price = True
                    self.uploads[-1]["min_price"] = ""
        if self._panel and tag == "tr":
            self._cells = []
            self._href = None
        if self._panel and tag == "td" and self._cells is not None:
            self._in_cell = True
            self._cells.append("")
        if self._panel and tag == "a" and self._cells and self._href is None:
            if len(self._cells) >= 2:
                self._href = attrs.get("href")
        if self._upload_depth and tag == "strong" and "name" in classes:
            self._in_name = True
        if self._upload_depth and tag == "span" and "file_size" in classes:
            self._in_size = True

    def handle_endtag(self, tag):
        if tag == "div":
            if self._panel:
                self._panel -= 1
            if self._upload_depth:
                self._upload_depth -= 1
                self._in_price = False
        if tag == "td":
            self._in_cell = False
        if tag == "tr" and self._cells is not None:
            if len(self._cells) >= 2:
                label = self._cells[0].strip()
                text = " ".join(c.strip() for c in self._cells[1:] if c.strip())
                self.rows.append((label, text, self._href))
            self._cells = None
        if tag == "strong":
            self._in_name = False
        if tag == "span":
            self._in_size = False

    def handle_data(self, data):
        if self._in_cell and self._cells:
            self._cells[-1] += data
        if self._upload_depth and self.uploads:
            current = self.uploads[-1]
            if self._in_name:
                current["name"] += data.strip()
            elif self._in_size and data.strip():
                current["size"] = data.strip()
            elif self._in_price:
                current["min_price"] = (current["min_price"] + " " + data.strip()).strip()


def read_page(html):
    facts = PageFacts()
    facts.feed(html)
    return facts


def licence_row(facts):
    """`(text, href)` of the `Asset license` row, or `(None, None)`."""
    for label, text, href in facts.rows:
        if label.lower() == "asset license":
            return text, href
    return None, None


def licence_fields(text, href):
    """`(id, name, url)` for a record, mapping only the exact slugs.

    No row is no licence: the id stays None and the stage rule's `licence.id`
    requirement fails the record visibly, which is the point.
    """
    if not text:
        return None, None, None
    slug = (urlsplit(href or "").path.rstrip("/").rsplit("/", 1)[-1]) or None
    if slug in LICENCE_SLUGS:
        return LICENCE_SLUGS[slug], text, href
    tail = re.sub(r"[^A-Za-z0-9.-]+", "-", slug or text).strip("-")
    return "LicenseRef-itch-%s" % tail, text, href


def _price_cents(value):
    """An API price field as cents, or None when it is absent."""
    if value in (None, "", False):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def free_uploads(api_uploads, page_uploads):
    """`(free, refused)`: uploads both sides call free, and the rest with why.

    An upload is matched to the page by its display name, then its filename,
    because KayKit names its tiers ("Free", "Extra") while the files are named
    otherwise. An upload the page does not list is refused: the page is the
    only place a price is written in words, so an unmatched file has no price
    anybody has read.
    """
    on_page = {}
    for item in page_uploads:
        if item.get("name"):
            on_page[item["name"].strip().lower()] = item
    free, refused = [], []
    for upload in api_uploads:
        names = [upload.get("display_name"), upload.get("filename")]
        match = None
        for name in names:
            if name and name.strip().lower() in on_page:
                match = on_page[name.strip().lower()]
                break
        label = upload.get("display_name") or upload.get("filename") or str(upload.get("id"))
        if match is None:
            refused.append((upload, "%s is not in the page's file list" % label))
            continue
        if match.get("min_price"):
            refused.append((upload, "%s: %s" % (label, match["min_price"])))
            continue
        cents = _price_cents(upload.get("min_price"))
        if cents:
            refused.append((upload, "%s: the API prices it at %d cents" % (label, cents)))
            continue
        if upload.get("storage") == "external":
            refused.append((upload, "%s is hosted elsewhere" % label))
            continue
        free.append(upload)
    return free, refused


def pick(free, wanted):
    """The one free upload to fetch, by name, or the only one there is."""
    if wanted:
        low = wanted.strip().lower()
        for upload in free:
            for name in (upload.get("display_name"), upload.get("filename")):
                if name and name.strip().lower() == low:
                    return upload
        raise FetchError(
            "no free file named %r; the free ones are: %s"
            % (wanted, ", ".join(_label(u) for u in free) or "none")
        )
    if len(free) == 1:
        return free[0]
    if not free:
        raise FetchError("this page has no free file klin may download")
    raise FetchError(
        "this page has %d free files; name one with --upload: %s"
        % (len(free), ", ".join(_label(u) for u in free))
    )


def _label(upload):
    return repr(upload.get("display_name") or upload.get("filename"))


def game(url, html=None):
    """`(data.json, page facts, html)` for a project page."""
    data = net.get_json(url + "/data.json")
    if html is None:
        html = net.get_page(url)
    return data, read_page(html), html


def uploads(game_id, token):
    """The API's list of a game's uploads. Needs the key."""
    if not token:
        raise FetchError(
            "downloading from itch.io needs an API key, because its download "
            "pages are disallowed by robots.txt and klin does not script them. "
            "Make one at https://itch.io/user/settings/api-keys and store it "
            "with `klin secret set %s`. Or download it in a browser and record "
            "the file with --adopt <path>." % SECRET
        )
    got = net.get_json("%s/games/%s/uploads" % (API, game_id), token=token)
    if isinstance(got, dict) and got.get("errors"):
        raise FetchError("api.itch.io said: %s" % "; ".join(got["errors"]))
    return (got or {}).get("uploads") or []


def download_url(upload):
    return "%s/uploads/%s/download" % (API, upload["id"])


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def signed_url(upload, token, opener=None):
    """Where the file really is, asked of the API without following it there.

    urllib forwards every header but the content ones when it follows a
    redirect, the `Authorization` header included, so letting it follow would
    hand the owner's key to whichever host the API points at. So the API is
    asked once with redirects off, and the file is fetched from the answer
    with no credential at all. The answer is a redirect's `Location`, or a
    JSON body carrying `url`; anything else is an error, not a guess.
    """
    opener = opener or build_opener(_NoRedirect)
    request = Request(download_url(upload), headers=net._headers(token), method="GET")
    try:
        response = opener.open(request, timeout=60)
    except HTTPError as exc:
        if exc.code in (301, 302, 303, 307, 308) and exc.headers.get("Location"):
            return exc.headers["Location"]
        raise net._describe_http_error(exc, download_url(upload))
    except URLError as exc:
        raise FetchError("could not reach api.itch.io: %s" % exc.reason)
    with response:
        body = response.read(1 << 16).decode("utf-8", "replace")
    try:
        got = json.loads(body)
    except ValueError:
        got = None
    if isinstance(got, dict) and got.get("url"):
        return got["url"]
    if isinstance(got, dict) and got.get("errors"):
        raise FetchError("api.itch.io said: %s" % "; ".join(got["errors"]))
    raise FetchError(
        "api.itch.io answered the download request with neither a redirect "
        "nor a url, so klin has nothing to fetch. First 200 characters: %r"
        % body[:200]
    )


def fetch_upload(ctx, record, url, source, pack, data, facts):
    """Download one free upload of an itch.io page into the library, and record it.

    The caller has already settled the record's licence and author, because
    where the licence is read differs by provider: itch's row for `itch`, the
    creator's own page for `quaternius` and `kaykit`.
    """
    from . import adopt, finish, library_path, write_sidecar, write_sidecar_beside

    args = ctx.args
    record["source"]["mirror_of"] = url
    record["source"]["upstream_version"] = str(data.get("id")) if data.get("id") else None

    if args.adopt:
        facts_on_disk = adopt(ctx, args.adopt)
        write_sidecar_beside(facts_on_disk["path"], {"data.json": data, "page": url})
        record["notes"] = _join(
            record.get("notes"),
            "adopted from disk: downloaded in a browser from %s, so the size "
            "and hash are of the file as saved, with no published hash to "
            "compare against." % url,
        )
        return finish(ctx, record, facts_on_disk)

    page_free = [u for u in facts.uploads if u.get("name") and not u.get("min_price")]
    page_paid = [u for u in facts.uploads if u.get("min_price")]
    for item in page_free:
        ctx.say("free on the page   %s  %s" % (item["name"], item["size"]))
    for item in page_paid:
        ctx.say("paid, skipped      %s  %s  (%s)" % (item["name"], item["size"], item["min_price"]))

    if args.dry_run:
        ctx.say("dry run: nothing downloaded. The file list comes from the API")
        ctx.say("with your key, and only a file both sides call free is taken.")
        return 0

    token = ctx.token(SECRET)
    api_uploads = uploads(data.get("id"), token)
    free, refused = free_uploads(api_uploads, facts.uploads)
    for upload, why in refused:
        ctx.say("refused  %s" % why)
    upload = pick(free, getattr(args, "upload", None))

    filename = upload.get("filename") or ("upload-%s.zip" % upload["id"])
    dest = library_path(ctx, source, pack, filename)
    write_sidecar(dest, {"data.json": data, "upload": upload, "page": url})
    ctx.say("fetching %s from %s" % (filename, url))
    got = net.download(
        signed_url(upload, token),
        dest,
        expected_size=upload.get("size"),
        resume=args.resume,
        stream=ctx.stream,
        force=args.force,
    )
    record["notes"] = _join(
        record.get("notes"),
        "itch.io upload %s (%s), via api.itch.io with the owner's key."
        % (upload["id"], filename),
    )
    return finish(ctx, record, got)


def _join(*parts):
    return " ".join(p for p in parts if p) or None
