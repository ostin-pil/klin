import io
import json
import os

import pytest

from klin import cli, migrate, paths


@pytest.fixture(autouse=True)
def machine(tmp_path, monkeypatch):
    """A machine with no global file unless a test writes one."""
    monkeypatch.setenv(paths.CONFIG_ENV, str(tmp_path / "config" / "config.yaml"))
    monkeypatch.delenv("KLIN_CACHE", raising=False)
    return tmp_path


def _global(machine, text):
    path = machine / "config" / "config.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _by_key(entries):
    return dict((e.key, e) for e in entries)


def test_every_builtin_key_resolves_from_klin_alone(machine):
    root = (machine / "store").as_posix()
    name, entries = paths.resolve({"project": "fixture"}, global_layer={"root": root})
    got = _by_key(entries)
    assert name == "fixture"
    assert got["library"].value == os.path.normpath(root + "/library")
    assert got["current_project"].value == os.path.normpath(root + "/projects/fixture")
    assert got["assets"].value == "assets" and got["assets"].fragment
    assert all(e.error is None for e in entries)


def test_the_later_layer_wins_and_says_so(machine):
    _global(machine, "paths:\n  root: %s\n  blobs: %s\n" % (
        (machine / "g").as_posix(), (machine / "gblobs").as_posix()))
    data = {"project": "fixture", "paths": {"blobs": (machine / "pblobs").as_posix()}}
    _, entries = paths.resolve(data)
    got = _by_key(entries)
    assert got["root"].layer == "global"
    assert got["blobs"].layer == "project"
    assert got["blobs"].value == os.path.normpath((machine / "pblobs").as_posix())
    assert got["library"].layer == "klin"
    assert got["library"].value == os.path.normpath((machine / "g").as_posix() + "/library")


def test_a_project_key_composes_two_others(machine):
    data = {
        "project": "fixture",
        "paths": {"props": "{current_project}/{assets}/props"},
    }
    _, entries = paths.resolve(data, global_layer={"root": (machine / "s").as_posix()})
    want = os.path.normpath((machine / "s").as_posix() + "/projects/fixture/assets/props")
    assert _by_key(entries)["props"].value == want


def test_a_cycle_is_named_not_a_recursion_error(machine):
    data = {"project": "x", "paths": {"a": "{b}/1", "b": "{a}/2"}}
    _, entries = paths.resolve(data, global_layer={"root": machine.as_posix()})
    error = _by_key(entries)["a"].error
    assert "refer to each other" in error and "a -> b -> a" in error


def test_an_unknown_placeholder_is_an_error_on_its_own_line(machine):
    data = {"project": "x", "paths": {"runs": "{nowhere}/runs"}}
    _, entries = paths.resolve(data, global_layer={"root": machine.as_posix()})
    got = _by_key(entries)
    assert "{nowhere}" in got["runs"].error
    assert got["library"].error is None


def test_a_store_folder_must_be_absolute(machine):
    _, entries = paths.resolve({"project": "x"}, global_layer={"root": "relative/store"})
    got = _by_key(entries)
    assert "not absolute" in got["root"].error
    assert got["library"].error


def test_a_project_key_may_be_a_fragment(machine):
    data = {"project": "x", "paths": {"runs_dir": "runs/{project}"}}
    _, entries = paths.resolve(data, global_layer={"root": machine.as_posix()})
    got = _by_key(entries)["runs_dir"]
    assert got.error is None and got.fragment


def test_the_project_name_never_comes_from_the_folder(machine):
    _, entries = paths.resolve({}, global_layer={"root": machine.as_posix()})
    got = _by_key(entries)
    assert "no project name" in got["current_project"].error
    assert got["library"].error is None


def test_the_product_name_stands_in_for_a_missing_project():
    assert paths.project_name({"product_name": "Overdude"}) == "overdude"


def test_a_project_name_cannot_climb_out_of_projects():
    with pytest.raises(paths.PathsError):
        paths.project_name({"project": "../elsewhere"})


def test_an_unset_variable_is_an_error_not_a_folder(machine, monkeypatch):
    monkeypatch.delenv("KLIN_TEST_NOT_SET", raising=False)
    _, entries = paths.resolve({"project": "x"}, global_layer={"root": "${KLIN_TEST_NOT_SET}/store"})
    assert "not set on this machine" in _by_key(entries)["root"].error


def test_a_name_is_not_a_path_key(machine):
    with pytest.raises(paths.PathsError):
        paths.resolve({"paths": {"project": "x"}}, global_layer={})


def test_the_global_file_is_found_through_the_variable(machine):
    path = _global(machine, "paths:\n  root: %s\n" % (machine / "g").as_posix())
    assert paths.config_path() == os.path.abspath(str(path))
    assert paths.load_global() == {"root": (machine / "g").as_posix()}


def _run(repo, argv):
    stream = io.StringIO()
    code = cli.main(["--repo", str(repo)] + argv, stream=stream)
    return code, stream.getvalue()


def test_klin_paths_needs_no_manifest(machine):
    _global(machine, "paths:\n  root: %s\n" % (machine / "g").as_posix())
    code, out = _run(machine, ["paths", "--project", "fixture"])
    assert code == 0, out
    assert "global" in out and "(no manifest)" in out
    assert os.path.normpath((machine / "g").as_posix() + "/projects/fixture") in out


def test_klin_paths_fails_when_a_path_does_not_resolve(machine):
    _global(machine, "paths:\n  root: %s\n" % (machine / "g").as_posix())
    code, out = _run(machine, ["paths"])
    assert code == 1
    assert "UNRESOLVED" in out and "no project name" in out


def test_klin_paths_json_names_each_layer(machine):
    _global(machine, "paths:\n  root: %s\n" % (machine / "g").as_posix())
    code, out = _run(machine, ["paths", "--json", "--project", "fixture"])
    report = json.loads(out)
    assert code == 0
    layers = dict((p["key"], p["layer"]) for p in report["paths"])
    assert layers["root"] == "global" and layers["library"] == "klin"


def _tree(root, files):
    for relative, text in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text)


def test_migrate_plans_and_changes_nothing(machine):
    source = machine / "old"
    _tree(source, {"a.txt": b"one", "deep/b.bin": b"two"})
    target = machine / "store" / "runs"
    code, out = _run(machine, ["migrate", str(source), str(target)])
    assert code == 0, out
    assert "plan only" in out and "nothing changed" in out
    assert not target.exists()


def test_migrate_apply_copies_checks_and_keeps_the_source(machine):
    source = machine / "old"
    _tree(source, {"a.txt": b"one", "deep/b.bin": b"two"})
    target = machine / "store" / "runs"
    code, out = _run(machine, ["migrate", str(source), str(target), "--apply"])
    assert code == 0, out
    assert (target / "deep" / "b.bin").read_bytes() == b"two"
    assert (source / "deep" / "b.bin").read_bytes() == b"two"
    assert not list(target.rglob("*.klin-partial"))
    assert "source is untouched" in out


def test_a_second_run_finds_everything_already_there(machine):
    source = machine / "old"
    _tree(source, {"a.txt": b"one"})
    target = machine / "store" / "runs"
    _run(machine, ["migrate", str(source), str(target), "--apply"])
    steps = migrate.plan(str(source), str(target))
    assert [s.action for s in steps] == [migrate.Step.THERE]


def test_one_conflict_stops_the_whole_apply(machine):
    source = machine / "old"
    _tree(source, {"a.txt": b"one", "b.txt": b"two"})
    target = machine / "store" / "runs"
    _tree(target, {"b.txt": b"different"})
    code, out = _run(machine, ["migrate", str(source), str(target), "--apply"])
    assert code == 1
    assert "conflict: b.txt" in out
    assert not (target / "a.txt").exists()
    assert (target / "b.txt").read_bytes() == b"different"


def test_migrate_refuses_a_target_inside_its_source(machine):
    source = machine / "old"
    _tree(source, {"a.txt": b"one"})
    code, out = _run(machine, ["migrate", str(source), str(source / "inner")])
    assert code == 2 and "overlap" in out


def test_migrate_resolves_a_template_target(machine):
    _global(machine, "paths:\n  root: %s\n" % (machine / "g").as_posix())
    source = machine / "old"
    _tree(source, {"a.txt": b"one"})
    code, out = _run(
        machine,
        ["migrate", str(source), "{current_project}/runs/old", "--project", "fixture", "--apply"],
    )
    assert code == 0, out
    assert (machine / "g" / "projects" / "fixture" / "runs" / "old" / "a.txt").exists()
