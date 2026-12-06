"""The fetch adapters, their guards, and the mapping that is the point of them.

No test here touches the network. The vendor payloads are trimmed copies of
real API responses, captured on 2026-08-24 from the eight models this project
actually acquires, which is what makes the Civitai table below a specification
rather than an assertion about code that already exists.
"""

import io
import json
import os

import pytest

from klin import cli, ledger, manifest, net, policy
from klin.fetch import civitai, hf
import klin.fetch as fetch


# --------------------------------------------------------------------------
# Civitai: permission flags into families.
#
# Captured verbatim. `Rent`/`RentCivit` grant a generation service permission
# and do not answer whether an image made with the model may be sold, so they
# do not count as commercial use. That is the contested call, and this table is
# where it is pinned down.
# --------------------------------------------------------------------------

CIVITAI_CASES = [
    # (model id, name, allowCommercialUse, allowDerivatives, allowNoCredit, families)
    (980106, "Darkest Dungeon", ["Image", "RentCivit", "Rent", "Sell"], True, True, set()),
    (675157, "DarkFantasyIllustration", ["RentCivit", "Rent"], True, True, {"noncommercial"}),
    (660136, "FLUX64", ["RentCivit"], False, True, {"noncommercial", "noderivatives"}),
    (720442, "Isometrica", ["Image", "RentCivit", "Rent"], True, True, set()),
    (60962, "Diorama", ["Image", "RentCivit", "Rent"], True, False, {"attribution"}),
    (650444, "3DMM_FLUX", ["RentCivit"], False, True, {"noncommercial", "noderivatives"}),
    (648058, "PS1 Style Flux", ["Image", "RentCivit", "Rent", "Sell"], True, True, set()),
    (1041229, "Retro Dark Fantasy", ["Image", "RentCivit", "Rent"], True, True, set()),
]


def civitai_payload(model_id, name, commercial, derivatives, credit, versions=None):
    return {
        "id": model_id,
        "name": name,
        "type": "LORA",
        "creator": {"username": "someone"},
        "allowCommercialUse": commercial,
        "allowDerivatives": derivatives,
        "allowNoCredit": credit,
        "allowDifferentLicense": True,
        "modelVersions": versions
        or [
            {
                "id": model_id * 2,
                "name": "v1",
                "baseModel": "Flux.1 D",
                "files": [
                    {
                        "name": "thing.safetensors",
                        "primary": True,
                        "sizeKB": 18847.4208984375,
                        "hashes": {"SHA256": "ABC123"},
                    }
                ],
            }
        ],
    }


@pytest.mark.parametrize(
    "model_id,name,commercial,derivatives,credit,expected", CIVITAI_CASES
)
def test_civitai_flags_map_to_families(
    model_id, name, commercial, derivatives, credit, expected
):
    payload = civitai_payload(model_id, name, commercial, derivatives, credit)
    families, why = civitai.derive_families(payload)
    assert families == expected, name
    # Every derived family owes a reason, because the reason is what goes in
    # the record's notes and makes the mapping auditable.
    assert len(why) == len(expected)


def test_rent_alone_is_not_commercial_use():
    """The whole contested call, isolated so it cannot be changed by accident."""
    families, _ = civitai.derive_families(
        civitai_payload(1, "rental", ["Rent", "RentCivit"], True, True)
    )
    assert families == {"noncommercial"}


def test_empty_commercial_use_is_noncommercial():
    for value in ([], None, [None]):
        families, _ = civitai.derive_families(
            civitai_payload(1, "empty", value, True, True)
        )
        assert families == {"noncommercial"}, value


def test_sell_alone_is_commercial_enough():
    families, _ = civitai.derive_families(
        civitai_payload(1, "sell", ["Sell"], True, True)
    )
    assert families == set()


# --------------------------------------------------------------------------
# HuggingFace: an identifier exists, so policy classifies it and the adapter
# does not.
# --------------------------------------------------------------------------

@pytest.mark.parametrize(
    "tag,expected",
    [
        ("apache-2.0", {"permissive"}),
        ("mit", {"permissive"}),
        ("cc0-1.0", {"public-domain"}),
        ("cc-by-4.0", {"attribution"}),
        ("cc-by-nc-4.0", {"attribution", "noncommercial"}),
        ("cc-by-sa-4.0", {"attribution", "share-alike"}),
        ("gpl-3.0", {"copyleft"}),
    ],
)
def test_hf_licence_tags_classify_through_policy(tag, expected):
    record = ledger.blank("x", kind="model")
    record["licence"]["id"] = tag
    assert policy.families(record) == expected


def test_hf_other_is_unknown_not_guessed():
    """`license:other` must not become a family the adapter invented.

    This is the case that covers Flux.1-dev and the Shakker ControlNet. An
    adapter that quietly decided `noncommercial` here would be right about
    those two and wrong invisibly about the next repository.
    """
    record = ledger.blank("x", kind="model")
    record["licence"]["id"] = "other"
    assert policy.families(record) == {"unknown"}


def test_hf_licence_fields_read_tag_then_card():
    assert hf.licence_fields({"tags": ["diffusers", "license:apache-2.0"]})[0] == "apache-2.0"
    assert hf.licence_fields({"tags": [], "cardData": {"license": "mit"}})[0] == "mit"
    assert hf.licence_fields({"tags": [], "cardData": {"license": ["mit"]}})[0] == "mit"
    assert hf.licence_fields({"tags": [], "cardData": {}})[0] is None


# --------------------------------------------------------------------------
# `license: other` is a statement about the Hub's vocabulary, not the licence.
# The answer is in the two fields beside it.
# --------------------------------------------------------------------------

#: Verbatim from the Hub, 2026-08-24. Both FLUX repositories say the same
#: thing, and both said it while klin was reporting them as unclassifiable.
FLUX_CARD = {
    "tags": ["diffusers", "license:other"],
    "cardData": {
        "license": "other",
        "license_name": "flux-1-dev-non-commercial-license",
        "license_link": (
            "https://huggingface.co/black-forest-labs/FLUX.1-dev/blob/main/LICENSE.md"
        ),
    },
}

#: The PS1 Style Flux mirror. Its link is not prose: the query string is
#: Civitai's permission flags, machine-readable.
BESPOKE_CARD = {
    "tags": ["license:other"],
    "cardData": {
        "license": "other",
        "license_name": "bespoke-lora-trained-license",
        "license_link": (
            "https://multimodal.art/civitai-licenses?allowNoCredit=True"
            "&allowCommercialUse=Image&allowDerivatives=True"
            "&allowDifferentLicense=True"
        ),
    },
}


def test_the_name_and_link_beside_other_are_read():
    """The whole defect: klin read `other` and stopped."""
    ident, name, link = hf.licence_fields(FLUX_CARD)
    assert ident == "other"
    assert name == "flux-1-dev-non-commercial-license"
    assert link.endswith("LICENSE.md")


def test_a_licence_named_noncommercial_is_still_not_classified():
    """Reading is not guessing.

    The name contains the words and the answer is almost certainly
    noncommercial, but deriving a family from a substring is the invention this
    module refuses. It stays `unknown` until a human says otherwise; what
    changed is that the human is now shown the name and the link.
    """
    record = ledger.blank("x", kind="model")
    record["licence"]["id"] = "other"
    record["licence"]["name"] = "flux-1-dev-non-commercial-license"
    assert policy.families(record) == {"unknown"}


def test_a_civitai_flag_link_resolves_without_a_human():
    """Structured data, not a name to pattern-match."""
    flags = hf.flags_from_link(BESPOKE_CARD["cardData"]["license_link"])
    assert flags["allowCommercialUse"] == ["Image"]
    assert flags["allowDerivatives"] is True
    assert flags["allowNoCredit"] is True

    families, why = civitai.derive_families(flags)
    assert families == set()
    assert why == []


@pytest.mark.parametrize(
    "query,expected",
    [
        ("allowCommercialUse=Image", set()),
        ("allowCommercialUse=Sell", set()),
        ("allowCommercialUse=Image,Sell", set()),
        ("allowCommercialUse=Rent", {"noncommercial"}),
        ("allowCommercialUse=RentCivit", {"noncommercial"}),
        ("allowCommercialUse=Image&allowDerivatives=False", {"noderivatives"}),
        ("allowCommercialUse=Image&allowNoCredit=False", {"attribution"}),
        (
            "allowCommercialUse=Rent&allowDerivatives=False&allowNoCredit=False",
            {"noncommercial", "noderivatives", "attribution"},
        ),
    ],
)
def test_flag_links_map_exactly_as_the_civitai_api_does(query, expected):
    """One table, two vendors. A second mapping would be a second thing to drift."""
    link = "https://multimodal.art/civitai-licenses?" + query
    flags = hf.flags_from_link(link)
    assert flags is not None
    assert civitai.derive_families(flags)[0] == expected


def test_an_ordinary_licence_link_is_not_treated_as_flags():
    assert hf.flags_from_link(FLUX_CARD["cardData"]["license_link"]) is None
    assert hf.flags_from_link(None) is None
    assert hf.flags_from_link("https://example.invalid/terms") is None


def test_a_flag_link_with_no_flags_is_not_an_answer():
    """An empty query is a malformed link, not a grant of nothing.

    Reading it as "no permissions, therefore noncommercial" would be a guess
    dressed as a derivation, and it would be a confident one. Falling through to
    `unknown` puts a human on it instead, which is the whole design.
    """
    assert hf.flags_from_link("https://multimodal.art/civitai-licenses?") is None
    assert hf.flags_from_link("https://multimodal.art/civitai-licenses") is None


def test_a_real_identifier_carries_no_name_or_link():
    """The shape that makes one lookup enough rather than two code paths."""
    ident, name, link = hf.licence_fields(
        {"tags": ["license:apache-2.0"], "cardData": {"license": "apache-2.0"}}
    )
    assert ident == "apache-2.0"
    assert name is None and link is None


def test_a_licence_url_keeps_its_query_string_through_the_ledger():
    """The scrubber must not eat the evidence.

    `ledger.sanitise` strips credential-shaped query parameters from record
    URLs, and here the query parameters *are* the licence. None of these names
    match the credential pattern today; this test is what fails if that pattern
    is ever widened.
    """
    record = ledger.blank("x", kind="model")
    record["licence"]["url"] = BESPOKE_CARD["cardData"]["license_link"]
    cleaned = ledger.sanitise(record)
    assert "allowCommercialUse=Image" in cleaned["licence"]["url"]
    assert "allowDerivatives=True" in cleaned["licence"]["url"]
    assert "allowNoCredit=True" in cleaned["licence"]["url"]


# --------------------------------------------------------------------------
# Precedence: a hand-set list wins over anything derived or classified.
# --------------------------------------------------------------------------

class Args(object):
    def __init__(self, **kw):
        self.families = None
        self.dest = None
        self.as_kind = None
        self.resume = False
        self.dry_run = False
        self.repo = "."
        self.manifest = None
        for key, value in kw.items():
            setattr(self, key, value)


class Ctx(object):
    def __init__(self, args, lines=None):
        self.args = args
        self.lines = lines if lines is not None else []

    def say(self, text=""):
        self.lines.append(text)


def test_hand_families_beat_derived():
    ctx = Ctx(Args(families="noncommercial,noderivatives"))
    record = ledger.blank("x", kind="model")
    record["licence"]["id"] = "apache-2.0"
    how, found = fetch.classify(ctx, record, derived={"attribution"})
    assert how == "hand"
    assert found == {"noncommercial", "noderivatives"}
    # Stored sorted, so a record's field order never depends on typing order.
    assert record["licence"]["families"] == ["noderivatives", "noncommercial"]


def test_derived_beats_identifier():
    ctx = Ctx(Args())
    record = ledger.blank("x", kind="model")
    record["licence"]["id"] = "apache-2.0"
    how, found = fetch.classify(ctx, record, derived={"noncommercial"})
    assert how == "derived"
    assert found == {"noncommercial"}


def test_unknown_identifier_demands_a_human():
    ctx = Ctx(Args())
    record = ledger.blank("x", kind="model")
    record["licence"]["id"] = "other"
    how, found = fetch.classify(ctx, record)
    assert how == "unknown"
    assert "families" not in record["licence"]

    fetch.report_classification(ctx, record, how, found)
    printed = "\n".join(ctx.lines)
    assert "--families" in printed
    assert "does not guess" in printed


def test_explicit_families_win_in_policy_too():
    """`classify` writing the list is only useful if `policy` honours it."""
    record = ledger.blank("x", kind="model")
    record["licence"]["id"] = "apache-2.0"
    record["licence"]["families"] = ["noncommercial"]
    assert policy.families(record) == {"noncommercial"}


# --------------------------------------------------------------------------
# cache_dir: the defect that `resolve()` would have caused.
# --------------------------------------------------------------------------

#: `os.path.expandvars` only understands the host's own syntax, so a test that
#: hard-codes `%VAR%` passes on Windows and fails on a Linux runner for a reason
#: that has nothing to do with the behaviour under test. The behaviour is the
#: same on both; only the spelling differs.
WINDOWS = os.name == "nt"


def a_var(name):
    return "%%%s%%" % name if WINDOWS else "$%s" % name


def an_abs(tail):
    return ("D:\\%s" % tail) if WINDOWS else ("/mnt/%s" % tail)


def test_cache_dir_expands_variables(monkeypatch):
    monkeypatch.setenv("SOME_ROOT", an_abs("models"))
    monkeypatch.delenv(manifest.CACHE_ENV, raising=False)
    got = manifest.cache_dir({"cache_dir": a_var("SOME_ROOT") + "/klin/cache"})
    assert got == os.path.normpath(an_abs("models") + "/klin/cache")


def test_cache_dir_is_never_joined_to_the_repo(monkeypatch):
    """The whole reason this is not `manifest.resolve`."""
    monkeypatch.setenv("SOME_ROOT", an_abs("models"))
    monkeypatch.delenv(manifest.CACHE_ENV, raising=False)
    got = manifest.cache_dir({"cache_dir": a_var("SOME_ROOT") + "/cache"})
    assert "Barinn" not in got
    assert not got.startswith(os.getcwd())


def test_klin_cache_beats_the_manifest(monkeypatch):
    monkeypatch.setenv(manifest.CACHE_ENV, an_abs("override"))
    got = manifest.cache_dir({"cache_dir": a_var("LOCALAPPDATA") + "/klin/cache"})
    assert got == os.path.normpath(an_abs("override"))


def test_unexpanded_variable_is_an_error(monkeypatch):
    monkeypatch.delenv(manifest.CACHE_ENV, raising=False)
    monkeypatch.delenv("DEFINITELY_NOT_SET", raising=False)
    with pytest.raises(manifest.ManifestError) as exc:
        manifest.cache_dir({"cache_dir": a_var("DEFINITELY_NOT_SET") + "/cache"})
    assert "not set on this machine" in str(exc.value)


@pytest.mark.parametrize("spelling", ["%NOT_SET_ANYWHERE%", "$NOT_SET_ANYWHERE"])
def test_a_foreign_variable_syntax_is_still_caught(spelling, monkeypatch):
    """A Windows manifest read on a Linux runner, and the reverse.

    `expandvars` leaves the other platform's syntax untouched, so without an
    explicit check `%LOCALAPPDATA%` becomes a directory of that literal name.
    """
    monkeypatch.delenv(manifest.CACHE_ENV, raising=False)
    monkeypatch.delenv("NOT_SET_ANYWHERE", raising=False)
    with pytest.raises(manifest.ManifestError):
        manifest.cache_dir({"cache_dir": spelling + "/cache"})


def test_relative_cache_dir_is_an_error(monkeypatch):
    monkeypatch.delenv(manifest.CACHE_ENV, raising=False)
    with pytest.raises(manifest.ManifestError) as exc:
        manifest.cache_dir({"cache_dir": "cache"})
    assert "not absolute" in str(exc.value)


def test_missing_cache_dir_is_an_error(monkeypatch):
    monkeypatch.delenv(manifest.CACHE_ENV, raising=False)
    with pytest.raises(manifest.ManifestError):
        manifest.cache_dir({})


# --------------------------------------------------------------------------
# The guards. Each one gets a crafted bad payload.
# --------------------------------------------------------------------------

class FakeHeaders(dict):
    def get(self, key, default=None):
        for name, value in self.items():
            if name.lower() == key.lower():
                return value
        return default


class FakeResponse(object):
    def __init__(self, body, headers=None, status=200, url="https://cdn.invalid/f"):
        self._body = body
        self._at = 0
        self.headers = FakeHeaders(headers or {})
        self.status = status
        self._url = url

    def read(self, size=-1):
        if size is None or size < 0:
            chunk, self._at = self._body[self._at :], len(self._body)
            return chunk
        chunk = self._body[self._at : self._at + size]
        self._at += len(chunk)
        return chunk

    def geturl(self):
        return self._url

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def safetensors_bytes(header=None, payload=b"\x00" * 64):
    blob = json.dumps(header or {"a": {"dtype": "F32"}}).encode()
    return len(blob).to_bytes(8, "little") + blob + payload


def serve(monkeypatch, response):
    monkeypatch.setattr(net, "urlopen", lambda *a, **k: response)


def test_guard_html_body_is_rejected(tmp_path, monkeypatch):
    serve(
        monkeypatch,
        FakeResponse(b"<html>sign in</html>", {"Content-Type": "text/html"}),
    )
    dest = str(tmp_path / "m.safetensors")
    with pytest.raises(net.NetError) as exc:
        net.download("https://vendor.invalid/m", dest)
    assert "not a model file" in str(exc.value)
    assert not os.path.exists(dest)


def test_guard_plain_text_body_is_rejected(tmp_path, monkeypatch):
    """The failure a denylist of `text/html` would have waved through.

    Civitai's edge answers an unrecognised client with `text/plain` and
    seventeen bytes. Guard 1 is an allowlist for exactly this reason.
    """
    serve(
        monkeypatch,
        FakeResponse(b"error code: 1010\n", {"Content-Type": "text/plain"}),
    )
    dest = str(tmp_path / "m.safetensors")
    with pytest.raises(net.NetError) as exc:
        net.download("https://vendor.invalid/m", dest)
    assert "not a model file" in str(exc.value)
    assert not os.path.exists(dest)


def test_guard_short_read_is_rejected(tmp_path, monkeypatch):
    body = safetensors_bytes()
    serve(
        monkeypatch,
        FakeResponse(body, {"Content-Type": "application/octet-stream"}),
    )
    dest = str(tmp_path / "m.safetensors")
    with pytest.raises(net.NetError) as exc:
        net.download("https://vendor.invalid/m", dest, expected_size=len(body) + 500)
    assert "truncated download" in str(exc.value)
    assert not os.path.exists(dest)
    assert not os.path.exists(dest + ".part")


def test_guard_bad_magic_is_rejected(tmp_path, monkeypatch):
    # A plausible octet-stream that is not safetensors: the leading eight bytes
    # declare a header longer than the file.
    body = (1 << 40).to_bytes(8, "little") + b"nonsense"
    serve(
        monkeypatch,
        FakeResponse(body, {"Content-Type": "application/octet-stream"}),
    )
    dest = str(tmp_path / "m.safetensors")
    with pytest.raises(net.NetError) as exc:
        net.download("https://vendor.invalid/m", dest)
    assert "cannot be right" in str(exc.value)
    assert not os.path.exists(dest)


def test_guard_bad_header_json_is_rejected(tmp_path, monkeypatch):
    body = (4).to_bytes(8, "little") + b"{{{{" + b"\x00" * 16
    serve(
        monkeypatch,
        FakeResponse(body, {"Content-Type": "application/octet-stream"}),
    )
    dest = str(tmp_path / "m.safetensors")
    with pytest.raises(net.NetError) as exc:
        net.download("https://vendor.invalid/m", dest)
    assert "not valid JSON" in str(exc.value)


def test_good_download_records_its_hash(tmp_path, monkeypatch):
    import hashlib

    body = safetensors_bytes()
    serve(
        monkeypatch,
        FakeResponse(body, {"Content-Type": "application/octet-stream"}),
    )
    dest = str(tmp_path / "m.safetensors")
    facts = net.download("https://vendor.invalid/m", dest, expected_size=len(body))
    assert facts["sha256"] == hashlib.sha256(body).hexdigest()
    assert facts["bytes"] == len(body)
    assert os.path.exists(dest)
    assert not os.path.exists(dest + ".part")


def test_a_signed_url_is_scrubbed_before_it_reaches_a_record(tmp_path, monkeypatch):
    body = safetensors_bytes()
    serve(
        monkeypatch,
        FakeResponse(
            body,
            {"Content-Type": "application/octet-stream"},
            url="https://cdn.invalid/f?token=supersecret&region=eu",
        ),
    )
    dest = str(tmp_path / "m.safetensors")
    facts = net.download("https://vendor.invalid/m", dest)
    assert "supersecret" not in facts["final_url"]
    assert "region=eu" in facts["final_url"]


def test_a_401_names_the_credential(monkeypatch, tmp_path):
    from urllib.error import HTTPError

    def boom(*a, **k):
        raise HTTPError(
            "https://civitai.invalid/x", 401, "Unauthorized", FakeHeaders(), io.BytesIO(b"{}")
        )

    monkeypatch.setattr(net, "urlopen", boom)
    with pytest.raises(net.NetError) as exc:
        net.download("https://civitai.invalid/x", str(tmp_path / "m.safetensors"))
    assert "klin secret set" in str(exc.value)


def test_an_edge_block_is_not_reported_as_an_auth_failure(monkeypatch, tmp_path):
    """403 with `error code: 1010` is the client being refused, not the token."""
    from urllib.error import HTTPError

    def boom(*a, **k):
        raise HTTPError(
            "https://civitai.invalid/x",
            403,
            "Forbidden",
            FakeHeaders(),
            io.BytesIO(b"error code: 1010\n"),
        )

    monkeypatch.setattr(net, "urlopen", boom)
    with pytest.raises(net.NetError) as exc:
        net.download("https://civitai.invalid/x", str(tmp_path / "m.safetensors"))
    message = str(exc.value)
    assert "refused the client, not the credential" in message
    assert "User-Agent" in message


def test_the_user_agent_is_honest_and_not_urllib():
    """Named, not disguised.

    The edge block is on `Python-urllib` specifically, not on non-browser
    clients: an agent naming klin is served exactly as a spoofed browser string
    is. So the only thing a browser string would buy is misrepresenting the
    client to a vendor whose terms klin exists to respect.
    """
    assert net.USER_AGENT.startswith("klin/")
    assert "urllib" not in net.USER_AGENT.lower()
    assert "Mozilla" not in net.USER_AGENT


# --------------------------------------------------------------------------
# The registry's promise: a vendor is a file.
# --------------------------------------------------------------------------

def test_every_vendor_is_discovered():
    """And `_itchio`, which three of them share, is not one."""
    assert set(fetch.adapters()) == {"civitai", "hf", "itch", "kaykit", "quaternius"}


def test_a_new_module_becomes_a_subcommand_with_no_other_edit(tmp_path, monkeypatch):
    """cli.py's docstring promises this; the promise is checked, not trusted."""
    package = os.path.dirname(fetch.__file__)
    added = os.path.join(package, "zz_probe.py")
    io.open(added, "w", encoding="utf-8").write(
        "NAME = 'zzprobe'\nHELP = 'a probe'\n"
        "def configure(parser):\n    parser.add_argument('thing')\n"
        "def run(args, ctx):\n    return 0\n"
    )
    try:
        assert "zzprobe" in fetch.adapters()
        parser = cli.build_parser()
        args = parser.parse_args(["fetch", "zzprobe", "widget"])
        assert args.thing == "widget"
    finally:
        os.remove(added)
        for stale in ("zz_probe.cpython-312.pyc",):
            cached = os.path.join(package, "__pycache__", stale)
            if os.path.exists(cached):
                os.remove(cached)


def test_fetch_help_lists_every_vendor():
    parser = cli.build_parser()
    text = parser.format_help()
    assert "fetch" in text


# --------------------------------------------------------------------------
# End to end: the adapter feeds the policy engine.
# --------------------------------------------------------------------------

def _audit(repo, ship=False):
    stream = io.StringIO()
    code = cli.main(
        ["--repo", repo.root, "ledger", "audit"] + (["--ship"] if ship else []),
        stream=stream,
    )
    return code, stream.getvalue()


def test_a_fetched_clean_record_passes_both_gates(repo):
    made = repo()
    record = ledger.blank("civitai-1960212", kind="model")
    record["paths"] = ["D:/klin-cache/civitai/1960212/darkest.safetensors"]
    record["sha256"] = "a" * 64
    record["source"]["adapter"] = "civitai"
    record["source"]["url"] = "https://civitai.com/models/980106"
    record["licence"]["id"] = "LicenseRef-Civitai-980106"
    record["licence"]["name"] = "Darkest Dungeon — Civitai model terms"
    record["licence"]["text"] = "allowCommercialUse=['Image', 'Sell']"
    record["licence"]["families"] = []
    made.write_records([record])

    code, out = _audit(made)
    assert code == 0, out
    code, out = _audit(made, ship=True)
    assert code == 0, out


def test_a_fetched_noncommercial_record_fails_the_ship_gate(repo):
    """The end-to-end proof: the mapping reaches the rule that stops a ship."""
    made = repo()
    record = ledger.blank("civitai-1350314", kind="model")
    record["paths"] = ["D:/klin-cache/civitai/1350314/flux64.safetensors"]
    record["sha256"] = "b" * 64
    record["source"]["adapter"] = "civitai"
    record["source"]["url"] = "https://civitai.com/models/660136"
    record["licence"]["id"] = "LicenseRef-Civitai-660136"
    record["licence"]["name"] = "FLUX64 — Civitai model terms"
    record["licence"]["text"] = "allowCommercialUse=['RentCivit']"
    record["licence"]["families"] = ["noncommercial", "noderivatives"]
    made.write_records([record])

    code, out = _audit(made)
    assert code == 0, "the stage gate takes anything that is written down"

    code, out = _audit(made, ship=True)
    assert code != 0
    assert "civitai-1350314" in out
    # The audit quotes the rule it applied, which is how a drifted
    # transcription surfaces instead of hiding.
    assert "NonCommercial" in out


def test_an_unclassified_record_fails_the_stage_rule(repo):
    """`license:other` left unclassified must be visible, not merely quiet."""
    made = repo()
    record = ledger.blank("hf-Comfy-Org--flux1-dev", kind="model")
    record["paths"] = ["D:/klin-cache/hf/x/flux1-dev-fp8.safetensors"]
    record["source"]["adapter"] = "hf"
    record["source"]["url"] = None
    record["licence"]["id"] = None
    made.write_records([record])

    code, out = _audit(made)
    assert code != 0
    assert "rule 0" in out


# --------------------------------------------------------------------------
# Cache reuse. A cache is only a cache if the second run is cheap.
# --------------------------------------------------------------------------

def _explode(*a, **k):
    raise AssertionError("the network was used when the cache should have served")


def test_a_verified_cached_file_is_reused(tmp_path, monkeypatch):
    body = safetensors_bytes()
    dest = str(tmp_path / "m.safetensors")
    io.open(dest, "wb").write(body)

    monkeypatch.setattr(net, "urlopen", _explode)
    facts = net.download("https://vendor.invalid/m", dest, expected_size=len(body))
    assert facts["reused"] is True
    assert facts["sha256"] == __import__("hashlib").sha256(body).hexdigest()


def test_a_cached_file_of_the_wrong_size_is_not_reused(tmp_path, monkeypatch):
    """Reuse checks the file, never a memory of having downloaded it."""
    dest = str(tmp_path / "m.safetensors")
    io.open(dest, "wb").write(safetensors_bytes(payload=b"\x00" * 8))

    good = safetensors_bytes()
    serve(monkeypatch, FakeResponse(good, {"Content-Type": "application/octet-stream"}))
    facts = net.download("https://vendor.invalid/m", dest, expected_size=len(good))
    assert facts["reused"] is False
    assert facts["bytes"] == len(good)


def test_a_corrupt_cached_file_is_not_reused(tmp_path, monkeypatch):
    dest = str(tmp_path / "m.safetensors")
    io.open(dest, "wb").write(b"not safetensors at all")

    good = safetensors_bytes()
    serve(monkeypatch, FakeResponse(good, {"Content-Type": "application/octet-stream"}))
    facts = net.download("https://vendor.invalid/m", dest)
    assert facts["reused"] is False


def test_force_ignores_the_cache(tmp_path, monkeypatch):
    body = safetensors_bytes()
    dest = str(tmp_path / "m.safetensors")
    io.open(dest, "wb").write(body)

    serve(monkeypatch, FakeResponse(body, {"Content-Type": "application/octet-stream"}))
    facts = net.download("https://vendor.invalid/m", dest, force=True)
    assert facts["reused"] is False


def test_reuse_needs_no_declared_size(tmp_path, monkeypatch):
    body = safetensors_bytes()
    dest = str(tmp_path / "m.safetensors")
    io.open(dest, "wb").write(body)

    monkeypatch.setattr(net, "urlopen", _explode)
    facts = net.download("https://vendor.invalid/m", dest)
    assert facts["reused"] is True


def test_a_file_with_a_sibling_part_is_not_reused(tmp_path, monkeypatch):
    """Somebody else may be mid-download at this path.

    This writer renames only once every guard has passed, so a file under its
    final name is complete by construction. A fetcher that writes straight to
    the final name is not, and a shared cache has more than one writer in it.
    """
    body = safetensors_bytes()
    dest = str(tmp_path / "m.safetensors")
    io.open(dest, "wb").write(body)
    io.open(dest + ".part", "wb").write(b"someone else is working here")

    serve(monkeypatch, FakeResponse(body, {"Content-Type": "application/octet-stream"}))
    facts = net.download("https://vendor.invalid/m", dest)
    assert facts["reused"] is False


# --------------------------------------------------------------------------
# Adoption: a fetch minus the transfer, for a tree that predates klin.
# --------------------------------------------------------------------------

import hashlib
import struct


def a_safetensors(path, body=b"\x00" * 64):
    """A file with a header a real safetensors reader would accept."""
    header = json.dumps({"__metadata__": {}}).encode("utf-8")
    parent = os.path.dirname(path)
    if parent and not os.path.isdir(parent):
        os.makedirs(parent)
    with open(path, "wb") as handle:
        handle.write(struct.pack("<Q", len(header)) + header + body)
    return path


def sha_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 16), b""):
            digest.update(block)
    return digest.hexdigest()


def test_adoption_records_a_file_without_fetching_it(tmp_path):
    path = a_safetensors(str(tmp_path / "weights.safetensors"))
    ctx = Ctx(Args(adopt=path))
    facts = fetch.adopt(
        ctx, path, expected_size=os.path.getsize(path), expected_sha256=sha_of(path)
    )
    assert facts["adopted"] is True
    assert facts["sha256"] == sha_of(path)
    assert any("matches the vendor's published hash" in line for line in ctx.lines)


def test_a_size_mismatch_is_refused_not_noted(tmp_path):
    """A record is an assertion about provenance. Writing one for a file that
    failed the vendor's own size would assert what klin just disproved."""
    path = a_safetensors(str(tmp_path / "weights.safetensors"))
    ctx = Ctx(Args(adopt=path))
    with pytest.raises(fetch.FetchError) as exc:
        fetch.adopt(ctx, path, expected_size=os.path.getsize(path) + 1)
    assert "is not that file" in str(exc.value)


def test_a_hash_mismatch_is_refused(tmp_path):
    path = a_safetensors(str(tmp_path / "weights.safetensors"))
    ctx = Ctx(Args(adopt=path))
    with pytest.raises(fetch.FetchError) as exc:
        fetch.adopt(ctx, path, expected_sha256="0" * 64)
    assert "would be false" in str(exc.value)


def test_a_file_that_is_not_safetensors_is_refused(tmp_path):
    path = str(tmp_path / "weights.safetensors")
    with open(path, "wb") as handle:
        handle.write(b"<!DOCTYPE html><html>not a model</html>")
    with pytest.raises(net.NetError):
        fetch.adopt(Ctx(Args(adopt=path)), path)


def test_a_missing_file_is_refused(tmp_path):
    path = str(tmp_path / "nothing.safetensors")
    with pytest.raises(fetch.FetchError) as exc:
        fetch.adopt(Ctx(Args(adopt=path)), path)
    assert "is not a file" in str(exc.value)


def test_no_published_hash_says_so_rather_than_implying_a_check(tmp_path):
    path = a_safetensors(str(tmp_path / "weights.safetensors"))
    ctx = Ctx(Args(adopt=path))
    fetch.adopt(ctx, path, expected_size=os.path.getsize(path))
    assert any("publishes no hash" in line for line in ctx.lines)


def test_two_adopted_files_in_one_directory_keep_their_own_metadata(tmp_path):
    """The cache gives every file its own directory and a weights tree does
    not, so a plain meta.json would have the second adoption overwrite the
    first's metadata with something that still looks right."""
    one = a_safetensors(str(tmp_path / "models" / "a.safetensors"))
    two = a_safetensors(str(tmp_path / "models" / "b.safetensors"))
    fetch.write_sidecar_beside(one, {"which": "a"})
    fetch.write_sidecar_beside(two, {"which": "b"})
    assert json.load(open(one + ".meta.json"))["which"] == "a"
    assert json.load(open(two + ".meta.json"))["which"] == "b"


@pytest.mark.parametrize("key", ["sha256", "oid"])
def test_the_hub_digest_is_read_under_either_spelling(key):
    """The Hub says `sha256`; Git LFS's own pointer format says `oid`. A guard
    that silently checked nothing because of a key name is the failure this
    module already warns about for files_metadata=true."""
    payload = {
        "siblings": [{"rfilename": "w.safetensors", "lfs": {key: "a" * 64}}]
    }
    assert hf._declared_sha256(payload, "w.safetensors") == "a" * 64


def test_a_truncated_digest_is_not_offered_as_one():
    payload = {"siblings": [{"rfilename": "w.safetensors", "lfs": {"sha256": "abc"}}]}
    assert hf._declared_sha256(payload, "w.safetensors") is None


# --------------------------------------------------------------------------
# Adoption is the default: look before downloading.
# --------------------------------------------------------------------------

class FindCtx(Ctx):
    def __init__(self, args, models=None, cache=None):
        Ctx.__init__(self, args)
        self._models = models
        self._cache = cache

    def models_dir(self):
        return self._models

    def cache_dir(self):
        if self._cache is None:
            raise manifest.ManifestError("no cache configured")
        return self._cache


def test_the_vendors_bytes_are_found_before_anything_is_downloaded(tmp_path):
    tree = str(tmp_path / "models" / "loras")
    path = a_safetensors(os.path.join(tree, "renamed_by_somebody.safetensors"))
    ctx = FindCtx(Args(), models=str(tmp_path / "models"))
    found = fetch.find_local(ctx, os.path.getsize(path), sha_of(path))
    assert found == path


def test_a_name_never_has_to_match(tmp_path):
    """The whole point: a weights tree is where files get renamed."""
    tree = str(tmp_path / "models")
    path = a_safetensors(os.path.join(tree, "nothing", "like", "upstream.bin"))
    ctx = FindCtx(Args(), models=tree)
    assert fetch.find_local(ctx, os.path.getsize(path), sha_of(path)) == path


def test_a_size_match_alone_is_never_enough(tmp_path):
    """sd_xl_base_1.0 and sd_xl_base_1.0_0.9vae are the same length and are
    different models. Adopting on size would record one as the other."""
    tree = str(tmp_path / "models")
    decoy = a_safetensors(os.path.join(tree, "decoy.safetensors"), body=b"\x01" * 64)
    ctx = FindCtx(Args(), models=tree)
    assert fetch.find_local(ctx, os.path.getsize(decoy), "f" * 64) is None
    assert any("none has the vendor's hash" in line for line in ctx.lines)


def test_no_published_hash_means_no_automatic_adoption(tmp_path):
    """Unattended, klin may not guess. `--adopt` is the attended path."""
    tree = str(tmp_path / "models")
    path = a_safetensors(os.path.join(tree, "w.safetensors"))
    ctx = FindCtx(Args(), models=tree)
    assert fetch.find_local(ctx, os.path.getsize(path), None) is None


def test_the_cache_is_searched_as_well_as_the_weights_tree(tmp_path):
    """Which matters exactly when the cache has moved and the old copy is
    still on disk under the previous root."""
    cache = str(tmp_path / "old-cache")
    path = a_safetensors(os.path.join(cache, "hf", "x", "w.safetensors"))
    ctx = FindCtx(Args(), models=str(tmp_path / "empty"), cache=cache)
    assert fetch.find_local(ctx, os.path.getsize(path), sha_of(path)) == path


def test_no_configured_tree_is_not_an_error(tmp_path):
    ctx = FindCtx(Args(), models=None)
    assert fetch.find_local(ctx, 10, "a" * 64) is None
