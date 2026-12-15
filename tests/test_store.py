import io
import json
import os
import stat
import subprocess

import pytest

from klin import cli, paths, store


@pytest.fixture(autouse=True)
def machine(tmp_path, monkeypatch):
    """A machine whose global file puts the store's root in the test's folder."""
    config = tmp_path / "config" / "config.yaml"
    config.parent.mkdir(parents=True)
    config.write_text("paths:\n  root: %s\n" % (tmp_path / "Assets").as_posix(), encoding="utf-8")
    monkeypatch.setenv(paths.CONFIG_ENV, str(config))
    monkeypatch.delenv("KLIN_CACHE", raising=False)
    return tmp_path


@pytest.fixture
def st(machine):
    s = store.Store.from_paths({}, project="fixture")
    s.init()
    return s


def _file(machine, name, data):
    path = machine / "in" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return str(path)


def _log(s):
    return s._git("log", "--format=%s")[1].splitlines()


def _record(sha, **extra):
    rec = {
        "id": "armchair",
        "kind": "props",
        "project": "fixture",
        "candidates": [{"sha256": sha, "files": [{"name": "armchair.glb", "sha256": sha}]}],
    }
    rec.update(extra)
    return rec


def _run(argv):
    out = io.StringIO()
    code = cli.main(argv, out)
    return code, out.getvalue()


def test_init_makes_a_git_store_that_ignores_blobs_cache_and_catalogue(st):
    assert st.is_initialised()
    ignore = io.open(os.path.join(st.root, ".gitignore"), encoding="utf-8").read()
    for line in ("/blobs/", "/cache/", "/catalogue.sqlite", "*.klin-partial"):
        assert line in ignore.splitlines()
    assert _log(st) == ["klin: store init"]
    assert st.init() == []
    assert _log(st) == ["klin: store init"]


def test_a_blob_is_named_by_its_hash_written_once_and_read_only(st, machine):
    path = _file(machine, "a.glb", b"mesh bytes")
    sha, written = st.put(path)
    assert written and len(sha) == 64
    blob = st.blob_path(sha)
    assert open(blob, "rb").read() == b"mesh bytes"
    assert not os.access(blob, os.W_OK)
    again, written = st.put(_file(machine, "copy.glb", b"mesh bytes"))
    assert again == sha and not written
    assert not [n for n in os.listdir(st.blobs) if n.endswith(store.PARTIAL)]


def test_writing_a_record_commits_it(st, machine):
    sha, _ = st.put(_file(machine, "a.glb", b"mesh"))
    folder = os.path.join(st.root, "projects", "fixture", "assets", "props", "armchair")
    commit = st.write(folder, _record(sha))
    assert commit
    assert _log(st)[0] == "klin: record projects/fixture/assets/props/armchair"
    assert st.write(folder, _record(sha)) is None
    assert st.uncommitted() == []


def test_a_record_naming_a_file_not_in_the_store_is_refused(st):
    with pytest.raises(store.StoreError, match="not in the store's blobs"):
        st.write("projects/fixture/assets/props/armchair", _record("a" * 64))


def test_a_record_outside_the_store_or_in_its_blobs_is_refused(st, machine):
    sha, _ = st.put(_file(machine, "a.glb", b"mesh"))
    with pytest.raises(store.StoreError, match="not an asset folder"):
        st.write(str(machine / "elsewhere"), _record(sha))
    with pytest.raises(store.StoreError, match="holds no records"):
        st.write(os.path.join(st.blobs, "x"), _record(sha))


def test_verdicts_are_appended_and_never_edited(st, machine):
    sha, _ = st.put(_file(machine, "a.glb", b"mesh"))
    folder = "library/kenney/armchair"
    st.write(folder, _record(sha))
    st.append_verdict(folder, sha, "redo", note="too shiny", when="2026-12-12T10:00:00+00:00")
    st.append_verdict(folder, sha, "accept")
    rec = st.read(folder)
    assert [v["verdict"] for v in rec["verdicts"]] == ["redo", "accept"]
    assert store.notes_now(rec)[0]["text"] == "too shiny" and store.notes_now(rec)[0]["verdict"] == 0
    assert _log(st)[0].startswith("klin: accept ")
    rec["verdicts"][0]["verdict"] = "accept"
    with pytest.raises(store.StoreError, match="only ever appended"):
        st.write(folder, rec)
    rec = st.read(folder)
    rec["verdicts"] = rec["verdicts"][1:]
    with pytest.raises(store.StoreError, match="only ever appended"):
        st.write(folder, rec)


def test_a_verdict_must_name_a_candidate_and_a_known_word(st, machine):
    sha, _ = st.put(_file(machine, "a.glb", b"mesh"))
    st.write("library/kenney/armchair", _record(sha))
    with pytest.raises(store.StoreError, match="not one of this asset's candidates"):
        st.append_verdict("library/kenney/armchair", "b" * 64, "accept")
    with pytest.raises(store.StoreError, match="a verdict is one of"):
        st.append_verdict("library/kenney/armchair", sha, "maybe")


def test_verify_passes_a_whole_store(st, machine):
    sha, _ = st.put(_file(machine, "a.glb", b"mesh"))
    st.write("library/kenney/armchair", _record(sha))
    assert st.verify() == []


def test_verify_finds_a_missing_a_changed_and_a_writable_blob(st, machine):
    sha, _ = st.put(_file(machine, "a.glb", b"mesh"))
    other, _ = st.put(_file(machine, "b.png", b"picture"))
    rec = _record(sha)
    rec["candidates"][0]["previews"] = [{"sha256": other}]
    st.write("library/kenney/armchair", rec)
    blob = st.blob_path(sha)
    os.chmod(blob, stat.S_IWRITE | stat.S_IREAD)
    with open(blob, "ab") as handle:
        handle.write(b"!")
    os.chmod(st.blob_path(other), stat.S_IWRITE | stat.S_IREAD)
    os.remove(st.blob_path(other))
    found = [what for _, what in st.verify()]
    assert any("no longer has its hash" in w for w in found)
    assert any("is writable" in w for w in found)
    assert any(other in w and "missing" in w for w in found)
    quick = [what for _, what in st.verify(quick=True)]
    assert not any("no longer has its hash" in w for w in quick)


def test_verify_reads_a_projects_lock_file(st, machine):
    sha, _ = st.put(_file(machine, "a.glb", b"mesh"))
    lock = machine / "assets.lock.json"
    lock.write_text(json.dumps({"assets": {"props/armchair": {"files": {
        "game/assets/armchair.glb": {"sha256": sha},
        "game/assets/armchair.png": {"sha256": "c" * 64},
    }}}}), encoding="utf-8")
    found = st.verify(locks=[str(lock)])
    assert len(found) == 1 and "c" * 64 in found[0][1]


def test_verify_reports_a_record_changed_outside_klin(st, machine):
    sha, _ = st.put(_file(machine, "a.glb", b"mesh"))
    st.write("library/kenney/armchair", _record(sha))
    path = st.record_path("library/kenney/armchair")
    rec = json.loads(open(path, encoding="utf-8").read())
    rec["name"] = "edited by hand"
    open(path, "w", encoding="utf-8").write(json.dumps(rec))
    found = st.verify()
    assert found and "not committed" in found[0][1]


def test_backup_copies_new_blobs_and_pushes_the_history(st, machine):
    sha, _ = st.put(_file(machine, "a.glb", b"mesh"))
    st.write("library/kenney/armchair", _record(sha))
    target = str(machine / "second-disk")
    assert st.backup(target) == (1, 0)
    copy = os.path.join(target, "blobs", sha)
    assert open(copy, "rb").read() == b"mesh" and not os.access(copy, os.W_OK)
    st.put(_file(machine, "b.glb", b"more"))
    assert st.backup(target) == (1, 1)
    log = subprocess.run(
        ["git", "--git-dir", os.path.join(target, "store.git"), "log", "--all", "--format=%s"],
        stdout=subprocess.PIPE, check=True,
    ).stdout.decode()
    assert "klin: record library/kenney/armchair" in log


def test_backup_refuses_a_target_inside_the_store(st):
    with pytest.raises(store.StoreError, match="overlaps"):
        st.backup(os.path.join(st.root, "backup"))


def test_the_cli_runs_init_put_and_verify(machine):
    code, out = _run(["--repo", str(machine), "store", "--project", "fixture", "init"])
    assert code == 0 and "git init" in out
    path = _file(machine, "a.glb", b"mesh")
    code, out = _run(["--repo", str(machine), "store", "--project", "fixture", "put", path])
    assert code == 0 and "stored" in out
    sha = out.split()[0]
    code, out = _run(["--repo", str(machine), "verify", "--project", "fixture"])
    assert code == 0 and "0 record(s)" in out
    s = store.Store.from_paths({}, project="fixture")
    s.write("library/kenney/armchair", _record(sha))
    os.chmod(s.blob_path(sha), stat.S_IWRITE | stat.S_IREAD)
    code, out = _run(["--repo", str(machine), "verify", "--project", "fixture"])
    assert code == 1 and "writable" in out


def test_verify_before_init_says_so(machine):
    code, out = _run(["--repo", str(machine), "verify", "--project", "fixture"])
    assert code == 1 and "not a store" in out
