import http.client
import json
import os
import threading

import pytest

from klin import desk, paths, store


@pytest.fixture(autouse=True)
def machine(tmp_path, monkeypatch):
    config = tmp_path / "config" / "config.yaml"
    config.parent.mkdir(parents=True)
    config.write_text("paths:\n  root: %s\n" % (tmp_path / "Assets").as_posix(), encoding="utf-8")
    monkeypatch.setenv(paths.CONFIG_ENV, str(config))
    return tmp_path


@pytest.fixture
def st(machine):
    s = store.Store.from_paths({}, project="fixture")
    s.init()
    return s


def _put(st, machine, name, data):
    path = machine / "in" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return st.put(str(path))[0]


@pytest.fixture
def stocked(st, machine):
    pic = _put(st, machine, "pic.png", b"\x89PNG\r\n\x1a\n fake")
    glb = _put(st, machine, "cut.glb", b"glTF fake mesh")
    st.write("projects/fixture/assets/props/armchair", {
        "id": "armchair", "name": "Armchair", "kind": "props", "project": "fixture",
        "candidates": [
            {"sha256": pic, "stage": "found", "key": "kenney/chair", "previews": [{"name": "pic.png", "sha256": pic}]},
            {"sha256": glb, "stage": "cut", "key": "kenney/chair", "from": pic, "files": [{"name": "cut.glb", "sha256": glb}]},
        ],
    })
    return st, pic, glb


@pytest.fixture
def served(stocked, tmp_path):
    st, pic, glb = stocked
    theme = tmp_path / "theme.css"
    theme.write_text(":root{--desk-accent:#123456}", encoding="utf-8")
    d = desk.Desk(st, project="fixture", theme=str(theme))
    box = {}
    started = threading.Event()

    def ready(server, url):
        box["server"] = server
        started.set()

    thread = threading.Thread(target=desk.serve, args=(d,), kwargs={"port": 0, "ready": ready}, daemon=True)
    thread.start()
    assert started.wait(5)
    server = box["server"]
    yield d, server.server_address[1], pic, glb
    server.shutdown()


def _req(port, method, path, body=None, headers=None, host="127.0.0.1"):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    head = {"Host": "%s:%d" % (host, port)}
    head.update(headers or {})
    data = json.dumps(body).encode() if body is not None else None
    if data is not None:
        head["Content-Type"] = "application/json"
    conn.request(method, path, body=data, headers=head)
    r = conn.getresponse()
    out = r.read()
    conn.close()
    return r.status, r.getheader("Content-Type"), out


def test_the_page_carries_its_token_and_the_theme_is_served(served):
    d, port, _, _ = served
    status, kind, body = _req(port, "GET", "/")
    assert status == 200 and kind.startswith("text/html")
    assert d.token.encode() in body and b"/*BOOT*/" not in body
    status, kind, body = _req(port, "GET", "/theme.css")
    assert status == 200 and b"--desk-accent" in body


def test_assets_lists_every_record_with_its_folder(served):
    _, port, pic, _ = served
    status, _, body = _req(port, "GET", "/api/assets")
    rows = json.loads(body)
    assert status == 200 and len(rows) == 1
    assert rows[0]["folder"] == "projects/fixture/assets/props/armchair"
    assert rows[0]["candidates"][0]["sha256"] == pic


def test_a_blob_is_served_with_its_kind_by_magic(served):
    _, port, pic, glb = served
    assert _req(port, "GET", "/blob/" + pic)[1] == "image/png"
    assert _req(port, "GET", "/blob/" + glb)[1] == "model/gltf-binary"
    assert _req(port, "GET", "/blob/" + "0" * 64)[0] == 404
    assert _req(port, "GET", "/blob/not-a-hash")[0] == 400


def test_a_verdict_is_appended_and_committed(served):
    d, port, _, glb = served
    folder = "projects/fixture/assets/props/armchair"
    status, _, body = _req(port, "POST", "/api/verdict",
                           {"folder": folder, "candidate": glb, "verdict": "accept", "note": "good"},
                           {"X-Klin-Token": d.token})
    assert status == 200
    rec = json.loads(body)
    assert rec["verdicts"][-1]["verdict"] == "accept" and rec["notes_now"][-1]["text"] == "good"
    assert d.st.uncommitted() == []
    status, _, body = _req(port, "GET", "/api/history?folder=" + folder)
    subjects = [r["subject"] for r in json.loads(body)]
    assert subjects[0].startswith("klin: accept ")


def test_undo_withdraws_the_last_verdict_and_keeps_both(served):
    d, port, _, glb = served
    folder = "projects/fixture/assets/props/armchair"
    for word in ("reject", "undo"):
        _req(port, "POST", "/api/verdict", {"folder": folder, "candidate": glb, "verdict": word}, {"X-Klin-Token": d.token})
    rec = d.st.read(folder)
    assert [v["verdict"] for v in rec["verdicts"]] == ["reject", "undo"]
    assert store.standing(rec) == {}


def test_a_queue_mark_is_appended(served):
    d, port, pic, glb = served
    folder = "projects/fixture/assets/props/armchair"
    status, _, body = _req(port, "POST", "/api/queue", {"folder": folder, "candidate": pic, "mark": "queued"}, {"X-Klin-Token": d.token})
    assert status == 200
    status, _, body = _req(port, "POST", "/api/queue", {"folder": folder, "mark": "none"}, {"X-Klin-Token": d.token})
    marks = [e["mark"] for e in json.loads(body)["queue"]]
    assert marks == ["queued", "none"]
    assert json.loads(body)["queue"][0]["key"] == "kenney/chair"


def test_a_write_without_the_token_or_from_another_host_is_refused(served):
    d, port, _, glb = served
    folder = "projects/fixture/assets/props/armchair"
    body = {"folder": folder, "candidate": glb, "verdict": "accept"}
    assert _req(port, "POST", "/api/verdict", body)[0] == 403
    assert _req(port, "POST", "/api/verdict", body, {"X-Klin-Token": "wrong"})[0] == 403
    assert _req(port, "POST", "/api/verdict", body, {"X-Klin-Token": d.token}, host="evil.example")[0] == 403
    assert _req(port, "GET", "/api/assets", host="evil.example")[0] == 403
    assert d.st.read(folder).get("verdicts") is None


def test_a_refused_write_says_why(served):
    d, port, pic, _ = served
    status, _, body = _req(port, "POST", "/api/verdict",
                           {"folder": "projects/fixture/assets/props/armchair", "candidate": pic, "verdict": "maybe"},
                           {"X-Klin-Token": d.token})
    assert status == 400 and b"a verdict is one of" in body


def test_the_store_refuses_a_rewritten_queue(stocked):
    st, pic, _ = stocked
    folder = "projects/fixture/assets/props/armchair"
    st.append_queue(folder, "queued", candidate=pic)
    rec = st.read(folder)
    rec["queue"] = []
    with pytest.raises(store.StoreError, match="queue"):
        st.write(folder, rec)
    with pytest.raises(store.StoreError, match="needs a candidate"):
        st.append_queue(folder, "queued")


def test_the_page_ships_with_the_package():
    assert os.path.isfile(desk.PAGE)


def test_a_verdicts_note_is_its_own_note_and_edits_append(served):
    d, port, _, glb = served
    folder = "projects/fixture/assets/props/armchair"
    tok = {"X-Klin-Token": d.token}
    _, _, body = _req(port, "POST", "/api/verdict", {"folder": folder, "candidate": glb, "verdict": "redo", "note": "too **shiny**"}, tok)
    rec = json.loads(body)
    assert "note" not in rec["verdicts"][0]
    [n] = rec["notes_now"]
    assert n["text"] == "too **shiny**" and n["verdict"] == 0 and n["candidate"] == glb
    _, _, body = _req(port, "POST", "/api/note", {"folder": folder, "supersedes": n["id"], "text": "too shiny, and grey"}, tok)
    rec = json.loads(body)
    [m] = rec["notes_now"]
    assert m["text"] == "too shiny, and grey" and m["revisions"] == 2 and m["verdict"] == 0
    assert [x.get("text") for x in rec["notes"]] == ["too **shiny**", "too shiny, and grey"]
    status, _, body = _req(port, "POST", "/api/note", {"folder": folder, "supersedes": m["id"], "delete": True}, tok)
    rec = json.loads(body)
    assert status == 200 and rec["notes_now"] == [] and len(rec["notes"]) == 3
    assert _req(port, "POST", "/api/note", {"folder": folder, "supersedes": m["id"], "text": "again"}, tok)[0] == 400


def test_a_standalone_note_and_an_old_verdict_note_can_both_be_edited(stocked):
    st, pic, glb = stocked
    folder = "projects/fixture/assets/props/armchair"
    rec = st.read(folder)
    rec["verdicts"] = [{"verdict": "reject", "candidate": glb, "date": "2026-12-15T10:00:00+00:00", "note": "not a chair"}]
    st.write(folder, rec)
    st.append_note(folder, text="look at the second one", candidate=pic)
    now = store.notes_now(st.read(folder))
    assert [n["id"] for n in now][0] == "v0" and now[1]["candidate"] == pic
    st.append_note(folder, text="not a chair, a stool", supersedes="v0")
    now = store.notes_now(st.read(folder))
    assert now[0]["text"] == "not a chair, a stool" and now[0]["root"] == "v0"
    with pytest.raises(store.StoreError, match="needs some text"):
        st.append_note(folder, text="  ", candidate=pic)
    with pytest.raises(store.StoreError, match="names the note"):
        st.append_note(folder, delete=True)
    rec = st.read(folder)
    rec["notes"] = rec["notes"][:1]
    with pytest.raises(store.StoreError, match="notes"):
        st.write(folder, rec)


def test_the_page_carries_the_notes_editor_and_its_sanitiser(served):
    _, port, _, _ = served
    _, _, body = _req(port, "GET", "/")
    for needle in (b"easymde", b"function clean(", b"notesPanel", b"queuesPanel", b'data-show='):
        assert needle in body
