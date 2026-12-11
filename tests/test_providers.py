"""The asset-pack providers: Quaternius, KayKit and itch.io, offline.

Every page here is cut down from what the live sites served on 2026-12-06, so
the parsing pinned is the parsing of those shapes. No test touches the network.
"""

import io
from urllib.error import HTTPError

import pytest

import klin.fetch as fetch
from klin import net
from klin.fetch import FetchError, _itchio, kaykit
from klin.find import FindError
from klin.find import kaykit as kaykit_site
from klin.find import quaternius as q


# --------------------------------------------------------------------------
# Quaternius
# --------------------------------------------------------------------------

Q_INDEX = """
<a href="/packs/charactersfantasyraces.html" ><img class="gallery-img" src="/x.jpg" alt="" /></a>
<div class="PackText">Characters - Fantasy Races   <!--TITLE -->
<a href="/packs/ultimatenature.html" ><img class="gallery-img" src="/y.jpg" alt="" /></a>
<div class="PackText">Ultimate Nature Pack <!--TITLE -->
<a href="/packs/ultimatenature.html" ><img src="/y.jpg" /></a>
<div class="PackText">Ultimate Nature Pack <!--TITLE -->
"""

Q_PAGE = """
<title>Quaternius • {title}</title>
<div class="infoitem"><img src="/assets/svg/models.svg" class="iconBig"> Models<div class="text-right">150</div></div>
<div class="infoitem"><img src="/assets/svg/formats.svg" class="iconBig"> Formats
    <div class="text-right tags">FBX</div>
    <div class="text-right tags">Blend</div>
    {gltf}
</div>
<div class="infoitem"><img src="/assets/svg/license.svg" class="iconBig"> License<div class="text-right"><a href="{licence_href}" target="_blank" >{licence}</a></div></div>
<div class="indPackTitle">{title}  <div class="titleDate"><i class="far fa-calendar-check fa-fw" ></i>May 2026</div></div>
{download}
<script>
        Itch.attachBuyButton(button, {{
          user: "quaternius",
          game: "{game}"
        }});
</script>
"""

DRIVE = """<button onclick="window.open('https://drive.google.com/drive/folders/1-Kl0L_Jg8awbh0S5T-z3zxh4mVlnxTpa?usp=sharing','_blank');">Download</button>"""


def q_page(licence="CC0", licence_href="https://creativecommons.org/publicdomain/zero/1.0/",
           game="", download=DRIVE, title="Ultimate Nature Pack", gltf=""):
    return Q_PAGE.format(licence=licence, licence_href=licence_href, game=game,
                         download=download, title=title, gltf=gltf)


def test_quaternius_index_lists_each_pack_once_in_order():
    assert q.parse_index(Q_INDEX) == [
        ("charactersfantasyraces", "Characters - Fantasy Races"),
        ("ultimatenature", "Ultimate Nature Pack"),
    ]


def test_an_old_pack_is_a_drive_folder_and_an_empty_itch_game_is_none():
    facts = q.parse_page(q_page(), "ultimatenature")
    assert facts["host"] == "drive"
    assert facts["itch"] is None
    assert facts["drive"].endswith("/1-Kl0L_Jg8awbh0S5T-z3zxh4mVlnxTpa")
    assert facts["formats"] == ["FBX", "Blend"]
    assert facts["released"] == "May 2026"
    assert facts["title"] == "Ultimate Nature Pack"


def test_a_new_pack_names_its_itch_page():
    facts = q.parse_page(
        q_page(game="downtown-city-megakit", download="", gltf='<div class="text-right tags">glTF</div>'),
        "downtowncitymegakit",
    )
    assert facts["host"] == "itch"
    assert facts["itch"] == "https://quaternius.itch.io/downtown-city-megakit"
    assert facts["formats"] == ["FBX", "Blend", "glTF"]


def test_cc0_is_mapped_only_when_it_links_the_cc0_deed():
    assert q.licence_id(q.parse_page(q_page(), "x")) == ("CC0-1.0", True)
    elsewhere = q.parse_page(q_page(licence_href="/license.html"), "x")
    assert q.licence_id(elsewhere) == ("LicenseRef-quaternius-CC0", False)


def test_qal_is_never_read_as_cc0():
    facts = q.parse_page(q_page(licence="QAL", licence_href="/license.html"), "x")
    assert facts["licence_url"] == "https://quaternius.com/license.html"
    assert q.licence_id(facts) == ("LicenseRef-Quaternius-QAL", False)


@pytest.mark.parametrize("target", [
    "ultimatenature", "packs/ultimatenature.html",
    "https://quaternius.com/packs/ultimatenature.html",
])
def test_quaternius_slugs_and_urls_both_name_a_pack(target):
    assert q.slug_of(target) == "ultimatenature"


def test_a_foreign_url_is_not_a_quaternius_pack():
    with pytest.raises(FindError):
        q.slug_of("https://example.com/packs/ultimatenature.html")


# --------------------------------------------------------------------------
# KayKit
# --------------------------------------------------------------------------

K_PROFILE = """
<div data-game_id="3722247" class="game_cell has_cover lazy_images"><div class="game_cell_data"><div class="game_title"><a href="https://kaylousberg.itch.io/kaykit-complete" data-action="game_grid" class="title game_link" data-label="game:3722247:title">The Complete KayKit</a><div class="price_tag meta_tag"><div class="price_value">$150</div></div></div></div></div>
<div data-game_id="4636857" class="game_cell has_cover lazy_images"><div class="game_cell_data"><div class="game_title"><a href="https://kaylousberg.itch.io/kaykit-series-6" data-action="game_grid" class="title game_link" data-label="game:4636857:title">KayKit - Character Pack : Mystery Monthly Series 6</a></div></div></div>
<div data-game_id="1" class="game_cell has_cover lazy_images"><div class="game_cell_data"><div class="game_title"><a href="https://kaylousberg.itch.io/furniture-bits" data-action="game_grid" class="title game_link" data-label="game:1:title">KayKit : Furniture Bits</a></div></div></div>
<div data-game_id="4636857" class="game_cell has_cover lazy_images"><div class="game_cell_data"><div class="game_title"><a href="https://kaylousberg.itch.io/kaykit-series-6" data-action="game_grid" class="title game_link" data-label="game:4636857:title">KayKit - Character Pack : Mystery Monthly Series 6</a><div class="price_tag meta_tag"><div class="price_value">$19.99</div></div></div></div></div>
"""

K_SITE_INDEX = """
<a href='https://kaylousberg.com/game-assets/furniture-bits'>x</a>
<a href='https://kaylousberg.com/game-assets/medieval-hexagon'>y</a>
<a href='https://kaylousberg.com/game-assets/furniture-bits'>x again</a>
"""

K_SITE_PAGE = """
<title>Kay Lousberg &middot; Medieval Hexagon</title>
<p><strong><a href="https://kaylousberg.itch.io/kaykit-medieval-hexagon">Download the pack here</a></strong></p>
<ul>
<li>200+ Low poly optimized 3D models</li>
<li><strong>Free for personal and commercial use</strong>, no attribution required. (CC0 Licensed)</li>
</ul>
"""

SENTENCE = "Free for personal and commercial use, no attribution required. (CC0 Licensed)"

#: What kaylousberg.com served klin for a while on 2026-12-11, cut down.
BOT_CHECK = """<!DOCTYPE html><html lang="en"><head>
<script>(function(){setTimeout(function(){window.location.reload();}, 5000);}())</script>
<title>One moment, please...</title></head><body><div class="spinner"></div></body></html>
"""

K_LICENCE = """\tKayKit : Furniture Bits (1.0)
\tLicense: (Creative Commons Zero, CC0)
\thttp://creativecommons.org/publicdomain/zero/1.0/
\tThis content is free to use in personal, educational and commercial projects.
"""


def pages(**by_url):
    """A `get_page` that serves these urls, and a bot check for the site's other pages."""
    def get_page(url):
        if url in by_url:
            body = by_url[url]
        elif url.startswith("https://kaylousberg.com"):
            body = BOT_CHECK
        else:
            raise AssertionError("asked for %s" % url)
        if net.interstitial(body):
            raise net.NetError("kaylousberg.com answered with a bot check")
        return body
    return get_page


SITE_MH = "https://kaylousberg.com/game-assets/medieval-hexagon"


def test_the_site_index_lists_each_pack_once():
    assert kaykit_site.parse_site_index(K_SITE_INDEX) == ["furniture-bits", "medieval-hexagon"]


def test_a_site_page_gives_its_title_itch_link_and_sentence():
    assert kaykit_site.parse_site_page(K_SITE_PAGE) == (
        "Medieval Hexagon", "kaykit-medieval-hexagon", SENTENCE)


def test_the_profile_lists_each_pack_once_and_keeps_any_price_it_shows():
    rows = kaykit_site.parse_profile(K_PROFILE)
    assert [r["slug"] for r in rows] == ["kaykit-complete", "kaykit-series-6", "furniture-bits"]
    assert [r["price"] for r in rows] == ["$150", "$19.99", None]
    assert rows[2]["title"] == "KayKit : Furniture Bits"


def test_when_the_site_answers_its_own_link_names_the_itch_page():
    facts = kaykit_site.resolve("medieval-hexagon", get_page=pages(**{SITE_MH: K_SITE_PAGE}))
    assert facts["slug"] == "medieval-hexagon"
    assert facts["itch"] == "kaykit-medieval-hexagon"
    assert facts["source"] == "site"
    assert facts["sentence"] == SENTENCE
    assert facts["note"] is None
    assert facts["repo"] == "KayKit-Medieval-Hexagon-Pack-1.0"


def test_when_the_site_refuses_the_table_names_the_itch_page():
    facts = kaykit_site.resolve("medieval-hexagon", get_page=pages())
    assert facts["slug"] == "medieval-hexagon"
    assert facts["itch"] == "kaykit-medieval-hexagon"
    assert facts["source"] == "itch"
    assert facts["sentence"] is None
    assert "bot check" in facts["note"]
    assert facts["repo"] == "KayKit-Medieval-Hexagon-Pack-1.0"


@pytest.mark.parametrize("target", [
    "medieval-hexagon",
    "https://kaylousberg.com/game-assets/medieval-hexagon",
    "kaykit-medieval-hexagon",
    "https://kaylousberg.itch.io/kaykit-medieval-hexagon",
])
def test_either_sites_name_or_url_is_the_same_pack(target):
    facts = kaykit_site.resolve(target, get_page=pages(**{SITE_MH: K_SITE_PAGE}))
    assert (facts["slug"], facts["itch"], facts["source"]) == (
        "medieval-hexagon", "kaykit-medieval-hexagon", "site")


def test_an_itch_redirect_is_followed_to_its_pack():
    facts = kaykit_site.resolve("kaykit-dungeon-remastered", get_page=pages())
    assert facts["itch"] == "kaykit-dungeon-pack"
    assert facts["slug"] == "dungeon-remastered"


def test_a_pack_the_site_never_listed_is_not_asked_of_it():
    facts = kaykit_site.resolve(
        "mixed-bag-2", get_page=lambda url: pytest.fail("the site was asked"))
    assert facts["slug"] == facts["itch"] == "mixed-bag-2"
    assert "no page" in facts["note"]
    assert facts["repo"] is None


def test_a_foreign_url_is_not_a_kaykit_pack():
    with pytest.raises(FindError):
        kaykit_site.slug_of("https://example.itch.io/furniture-bits")


def test_the_list_comes_from_the_site_when_it_answers():
    rows, source, note = kaykit_site.list_packs(get_page=pages(**{
        kaykit_site.SITE: K_SITE_INDEX}))
    assert source == "site" and note is None
    assert [(r["slug"], r["itch"]) for r in rows] == [
        ("furniture-bits", "furniture-bits"), ("medieval-hexagon", "kaykit-medieval-hexagon")]


def test_the_list_falls_back_to_itch_when_the_site_refuses():
    rows, source, note = kaykit_site.list_packs(get_page=pages(**{
        kaykit_site.PROFILE + "/": K_PROFILE}))
    assert source == "itch"
    assert "bot check" in note
    assert [r["slug"] for r in rows] == ["kaykit-complete", "kaykit-series-6", "furniture-bits"]


def test_the_list_falls_back_when_the_site_lists_nothing():
    rows, source, note = kaykit_site.list_packs(get_page=pages(**{
        kaykit_site.SITE: "<html><title>Kay Lousberg</title></html>",
        kaykit_site.PROFILE + "/": K_PROFILE}))
    assert source == "itch" and "markup has changed" in note


def test_kaykit_licence_file_maps_to_cc0_only_when_it_says_so():
    assert kaykit.licence_from_file(K_LICENCE) == "CC0-1.0"
    assert kaykit.licence_from_file("All rights reserved.") == "LicenseRef-KayKit"
    assert kaykit.licence_from_file(K_LICENCE.replace("publicdomain/zero", "licenses/by")) == (
        "LicenseRef-KayKit"
    )


def _github(monkeypatch, site_body):
    commit = "https://api.github.com/repos/KayKit-Game-Assets/KayKit-Furniture-Bits-1.0/commits/HEAD"
    monkeypatch.setattr(net, "get_json", lambda url, **kw: {commit: {"sha": "9" * 40}}[url])

    def get_text(url, **kw):
        if url.startswith("https://kaylousberg.com/"):
            return site_body
        assert url.startswith("https://raw.githubusercontent.com/KayKit-Game-Assets/")
        return K_LICENCE

    monkeypatch.setattr(net, "get_text", get_text)


def _fetch_dry(tmp_path, monkeypatch):
    seen = {}
    real = fetch.record_pack

    def keep(*a):
        seen["record"] = real(*a)
        return seen["record"]

    monkeypatch.setattr(kaykit, "record_pack", keep)
    ctx = Ctx(Args(dry_run=True, via=None, pack="furniture-bits"), tmp_path)
    assert kaykit.run(ctx.args, ctx) == 0
    return seen["record"], "\n".join(ctx.lines)


def test_fetch_kaykit_reads_the_site_first(tmp_path, monkeypatch):
    _github(monkeypatch, K_SITE_PAGE.replace("kaykit-medieval-hexagon", "furniture-bits"))
    record, text = _fetch_dry(tmp_path, monkeypatch)
    assert record["source"]["url"] == "https://kaylousberg.com/game-assets/furniture-bits"
    assert record["notes"].startswith('kaylousberg.com says: "Free for personal')
    assert "licence: CC0-1.0" in text
    assert "note:" not in text


def test_fetch_kaykit_falls_back_to_itch_when_the_site_refuses(tmp_path, monkeypatch):
    _github(monkeypatch, BOT_CHECK)
    record, text = _fetch_dry(tmp_path, monkeypatch)
    assert record["source"]["url"] == "https://kaylousberg.itch.io/furniture-bits"
    assert "not named by the site" in record["notes"] and "bot check" in record["notes"]
    assert "licence: CC0-1.0" in text
    assert "note:" in text


# --------------------------------------------------------------------------
# A bot check is never a page
# --------------------------------------------------------------------------

@pytest.mark.parametrize("title", [
    "One moment, please...", "Just a moment...", "Attention Required! | Cloudflare",
])
def test_known_bot_checks_are_recognised_by_title(title):
    assert net.interstitial("<html><title> %s </title></html>" % title) == title


def test_a_page_that_mentions_a_bot_check_is_still_a_page():
    page = "<title>Kay Lousberg &middot; Furniture Bits</title><p>Just a moment...</p>"
    assert net.interstitial(page) is None


def test_get_page_refuses_a_bot_check_with_a_plain_reason(monkeypatch):
    monkeypatch.setattr(net, "get_text", lambda url, **kw: BOT_CHECK)
    with pytest.raises(net.NetError) as exc:
        net.get_page("https://kaylousberg.com/game-assets/furniture-bits")
    message = str(exc.value)
    assert "kaylousberg.com" in message
    assert "refusing scripted clients" in message
    assert "does not get past" in message


def test_get_page_passes_a_real_page_through(monkeypatch):
    monkeypatch.setattr(net, "get_text", lambda url, **kw: K_SITE_PAGE)
    assert net.get_page("https://kaylousberg.com/x") == K_SITE_PAGE


def test_quaternius_reports_a_bot_check_instead_of_an_empty_index(monkeypatch):
    monkeypatch.setattr(net, "get_text", lambda url, **kw: BOT_CHECK)

    class A(object):
        pack = None

    with pytest.raises(net.NetError, match="bot check"):
        q.run(A(), io.StringIO())


# --------------------------------------------------------------------------
# itch.io: the page, the price, the key
# --------------------------------------------------------------------------

ITCH_PAGE = """
<div class="game_info_panel_widget"><table>
<tr><td>Status</td><td>Released</td></tr>
<tr><td>Asset license</td><td><a href="{href}">{text}</a></td></tr>
</table></div>
<div class="upload_list_widget">
<div class="upload"><div class="info_column"><div class="upload_name"><strong title="Free" class="name">Free</strong> <span class="file_size"><span>33 MB</span></span></div></div></div>
<div class="upload"><div class="info_column"><div class="upload_name"><strong title="Extra" class="name">Extra</strong> <span class="file_size"><span>53 MB</span></span></div><div class="min_price">if you pay <strong class="file_price">$9.99 USD</strong> or more</div></div></div>
</div>
"""


def itch_page(href="https://itch.io/game-assets/assets-cc0",
              text="Creative Commons Zero v1.0 Universal"):
    return ITCH_PAGE.format(href=href, text=text)


def test_the_page_lists_its_files_and_their_prices():
    facts = _itchio.read_page(itch_page())
    assert facts.uploads == [
        {"name": "Free", "size": "33 MB", "min_price": None},
        {"name": "Extra", "size": "53 MB", "min_price": "if you pay $9.99 USD or more"},
    ]


def test_the_cc0_slug_is_the_one_mapping():
    facts = _itchio.read_page(itch_page())
    text, href = _itchio.licence_row(facts)
    assert _itchio.licence_fields(text, href) == (
        "CC0-1.0", "Creative Commons Zero v1.0 Universal", "https://itch.io/game-assets/assets-cc0",
    )


def test_any_other_licence_row_is_recorded_verbatim_for_a_person():
    facts = _itchio.read_page(itch_page(
        href="https://itch.io/game-assets/assets-cc-by-4-0",
        text="Creative Commons Attribution v4.0 International"))
    ident, name, _ = _itchio.licence_fields(*_itchio.licence_row(facts))
    assert ident == "LicenseRef-itch-assets-cc-by-4-0"
    assert name == "Creative Commons Attribution v4.0 International"


def test_no_licence_row_is_no_licence():
    facts = _itchio.read_page("<div class='game_info_panel_widget'><table>"
                              "<tr><td>Status</td><td>Released</td></tr></table></div>")
    assert _itchio.licence_row(facts) == (None, None)
    assert _itchio.licence_fields(None, None) == (None, None, None)


def test_only_a_file_both_sides_call_free_is_taken():
    page = _itchio.read_page(itch_page()).uploads
    api = [
        {"id": 1, "display_name": "Free", "filename": "KayKit_Furniture_FREE.zip"},
        {"id": 2, "display_name": "Extra", "filename": "extra.zip"},
        {"id": 3, "display_name": None, "filename": "unlisted.zip"},
        {"id": 4, "display_name": "Free", "filename": "x.zip", "min_price": 500},
        {"id": 5, "display_name": "Free", "filename": "y.zip", "storage": "external"},
    ]
    free, refused = _itchio.free_uploads(api, page)
    assert [u["id"] for u in free] == [1]
    why = dict((u["id"], reason) for u, reason in refused)
    assert "$9.99" in why[2]
    assert "not in the page's file list" in why[3]
    assert "500 cents" in why[4]
    assert "elsewhere" in why[5]


def test_pick_takes_the_only_file_or_the_named_one():
    one = [{"id": 1, "filename": "a.zip"}]
    assert _itchio.pick(one, None)["id"] == 1
    two = one + [{"id": 2, "filename": "b.zip"}]
    assert _itchio.pick(two, "B.zip")["id"] == 2
    with pytest.raises(FetchError, match="--upload"):
        _itchio.pick(two, None)
    with pytest.raises(FetchError, match="no free file"):
        _itchio.pick([], None)


def test_no_key_is_a_clear_refusal_naming_robots_txt():
    with pytest.raises(FetchError) as exc:
        _itchio.uploads(123, None)
    assert "robots.txt" in str(exc.value)
    assert "klin secret set itch" in str(exc.value)
    assert "--adopt" in str(exc.value)


class _Opener(object):
    def __init__(self, raise_=None, body=b""):
        self.raise_ = raise_
        self.body = body
        self.seen = []

    def open(self, request, timeout=None):
        self.seen.append(request)
        if self.raise_:
            raise self.raise_
        return io.BytesIO(self.body)


def test_the_key_goes_to_the_api_and_the_redirect_is_not_followed():
    redirect = HTTPError("https://api.itch.io/uploads/7/download", 302, "Found",
                         {"Location": "https://cdn.example/signed?x=1"}, None)
    opener = _Opener(raise_=redirect)
    got = _itchio.signed_url({"id": 7}, "SECRET", opener=opener)
    assert got == "https://cdn.example/signed?x=1"
    assert opener.seen[0].full_url == "https://api.itch.io/uploads/7/download"
    assert opener.seen[0].get_header("Authorization") == "Bearer SECRET"


def test_a_json_answer_with_a_url_is_the_file():
    opener = _Opener(body=b'{"url": "https://cdn.example/f"}')
    assert _itchio.signed_url({"id": 7}, "K", opener=opener) == "https://cdn.example/f"


def test_an_answer_with_no_url_is_an_error_not_a_guess():
    with pytest.raises(FetchError, match="neither a redirect nor a url"):
        _itchio.signed_url({"id": 7}, "K", opener=_Opener(body=b"<html>hi</html>"))


class Args(object):
    def __init__(self, **kw):
        self.families = None
        self.dest = None
        self.resume = False
        self.dry_run = False
        self.force = False
        self.adopt = None
        self.upload = None
        for key, value in kw.items():
            setattr(self, key, value)


class Ctx(object):
    def __init__(self, args, dest):
        self.args = args
        self.manifest = {}
        self.lines = []
        self.dest = dest
        self.stream = io.StringIO()

    def say(self, text=""):
        self.lines.append(text)

    def token(self, name):
        return "SECRET" if name == "itch" else None


def test_the_download_itself_carries_no_credential(tmp_path, monkeypatch):
    calls = {}
    monkeypatch.setattr(_itchio, "uploads", lambda gid, token: [
        {"id": 1, "display_name": "Free", "filename": "pack.zip", "size": 3}])
    monkeypatch.setattr(_itchio, "signed_url", lambda upload, token: "https://cdn.example/f")

    def fake_download(url, dest, **kw):
        calls["url"], calls["kw"] = url, kw
        return {"path": dest, "bytes": 3, "sha256": "0" * 64}

    monkeypatch.setattr(net, "download", fake_download)
    monkeypatch.setattr(fetch, "finish", lambda ctx, record, got: 0)
    ctx = Ctx(Args(dest=str(tmp_path)), tmp_path)
    record = fetch.record_pack("itch", "a--b", "https://a.itch.io/b")
    page = _itchio.read_page(itch_page())
    assert _itchio.fetch_upload(ctx, record, "https://a.itch.io/b", "itch", "a--b",
                                {"id": 9}, page) == 0
    assert calls["url"] == "https://cdn.example/f"
    assert "token" not in calls["kw"]


def test_a_dry_run_lists_free_and_paid_and_asks_nothing_of_the_api(tmp_path, monkeypatch):
    monkeypatch.setattr(_itchio, "uploads", lambda *a: pytest.fail("the API was called"))
    ctx = Ctx(Args(dry_run=True), tmp_path)
    record = fetch.record_pack("itch", "a--b", "https://a.itch.io/b")
    page = _itchio.read_page(itch_page())
    assert _itchio.fetch_upload(ctx, record, "https://a.itch.io/b", "itch", "a--b", {}, page) == 0
    text = "\n".join(ctx.lines)
    assert "free on the page   Free" in text
    assert "paid, skipped      Extra" in text


# --------------------------------------------------------------------------
# Where a pack lands
# --------------------------------------------------------------------------

def test_a_pack_lands_in_the_store_library(tmp_path, monkeypatch):
    monkeypatch.setenv("KLIN_CONFIG", str(tmp_path / "none.yaml"))
    ctx = Ctx(Args(), tmp_path)
    ctx.manifest = {"paths": {"root": str(tmp_path / "store")}}
    got = fetch.library_path(ctx, "kaykit", "furniture-bits", "f.zip")
    assert got == str(tmp_path / "store" / "library" / "kaykit" / "furniture-bits" / "f.zip")


def test_dest_still_wins(tmp_path):
    ctx = Ctx(Args(dest=str(tmp_path)), tmp_path)
    assert fetch.library_path(ctx, "kaykit", "p", "f.zip") == str(tmp_path / "f.zip")


def test_a_pack_record_is_a_pack():
    record = fetch.record_pack("quaternius", "ultimatenature", "https://quaternius.com/packs/ultimatenature.html")
    assert record["id"] == "quaternius-ultimatenature"
    assert record["kind"] == "pack"
    assert record["source"]["url"].endswith("ultimatenature.html")


def test_github_rate_limit_names_the_fix(monkeypatch):
    def refuse(url, **kw):
        raise net.NetError("api.github.com refused the request (403). Body: API rate limit exceeded")

    monkeypatch.setattr(net, "get_json", refuse)
    with pytest.raises(FetchError, match="klin secret set github"):
        kaykit.head_commit("KayKit-Game-Assets", "KayKit-Furniture-Bits-1.0")


def test_a_github_token_goes_to_the_api(monkeypatch):
    seen = {}
    monkeypatch.setattr(net, "get_json", lambda url, token=None: seen.setdefault("token", token) and {"sha": "1"})
    kaykit.head_commit("o", "r", token="T")
    assert seen["token"] == "T"
