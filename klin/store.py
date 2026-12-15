"""The asset store: one folder, a git repository of records, and blobs by hash.

The layout is the paths layer's (`klin paths`):

    {root}                 a git repository that tracks the records
    {library}/<source>/<id>/asset.json
    {current_project}/{assets}/<kind>/<id>/asset.json
    {blobs}/<sha256>       every mesh and picture, written once, read-only
    {cache}                anything that can be remade
    {catalogue}            an index rebuilt from the records

Four promises, each kept here and nowhere else:

- A blob is written once. Its name is the sha256 of its bytes, it is checked
  after the copy, and it is set read-only. Putting the same bytes again is a
  no-op, so an old record can always open its files.
- Every write of a record is a commit. A history a person has to remember to
  commit has holes in it.
- A verdict is appended, never edited. `append_verdict` is the only writer,
  and `undo` is a verdict too: it withdraws the one before it on that
  candidate, so the history keeps both. The queue is appended the same way,
  and so are notes: an edit or a deletion is a new revision that names the
  one it replaces, so what was written first is never lost.
- `verify` fails when a file that a record or a lock file names is missing or
  no longer has its hash.

A record names a file by an object with a `sha256` key, anywhere in it, such
as `{"name": "armchair.glb", "sha256": "..."}`. That is the whole contract
`verify` needs, so the importer and the desk can grow the record's other
fields without touching this module.

DVC was tried for the blob layer first (Overdude session 255) and not kept: it
hashes a folder as one md5, so it cannot name which file changed or trace one
mesh to its maker, and the record that does that is ours either way.
"""

import io
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
from datetime import datetime, timezone

from . import migrate, paths

RECORD = "asset.json"
SHA256 = re.compile(r"^[0-9a-f]{64}$")
VERDICTS = ("accept", "reject", "redo", "undo")
QUEUE_MARKS = ("queued", "none", "withdrawn")

#: Lists a write may only extend: what came before stays, in order.
APPEND_ONLY = ("verdicts", "queue", "notes")
PARTIAL = ".klin-partial"

#: What the store's git never tracks, when those folders sit inside the root.
IGNORED = ("blobs", "cache", "catalogue")


class StoreError(Exception):
    pass


def _now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _inside(child, parent):
    return migrate._inside(child, parent)


class Store(object):
    """The resolved folders of one store. Creating it creates nothing."""

    def __init__(self, root, blobs, cache, catalogue):
        for name, value in (("root", root), ("blobs", blobs), ("cache", cache)):
            if not value or not os.path.isabs(value):
                raise StoreError("the store's %s is not an absolute path: %r" % (name, value))
        self.root = os.path.normpath(root)
        self.blobs = os.path.normpath(blobs)
        self.cache = os.path.normpath(cache)
        self.catalogue = os.path.normpath(catalogue) if catalogue else None

    @classmethod
    def from_paths(cls, data=None, project=None, global_layer=None):
        """The store the paths layer names. A broken path is an error here."""
        _, entries = paths.resolve(data, global_layer=global_layer, project=project)
        got = dict((e.key, e) for e in entries)
        for key in ("root", "blobs", "cache"):
            if got[key].error:
                raise StoreError("the store's %s does not resolve: %s" % (key, got[key].error))
        catalogue = got["catalogue"].value if not got["catalogue"].error else None
        return cls(got["root"].value, got["blobs"].value, got["cache"].value, catalogue)

    # -- git -----------------------------------------------------------------

    def _git(self, *args, **kwargs):
        check = kwargs.pop("check", True)
        env = dict(os.environ)
        # The store's commits are klin's, whoever runs it, and a machine with
        # no git identity must still be able to record.
        env.setdefault("GIT_AUTHOR_NAME", "klin")
        env.setdefault("GIT_AUTHOR_EMAIL", "klin@localhost")
        env.setdefault("GIT_COMMITTER_NAME", "klin")
        env.setdefault("GIT_COMMITTER_EMAIL", "klin@localhost")
        try:
            done = subprocess.run(
                ["git", "-C", self.root] + list(args),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
            )
        except OSError as exc:
            raise StoreError("git could not be run: %s" % exc)
        out = done.stdout.decode("utf-8", "replace")
        if check and done.returncode != 0:
            raise StoreError(
                "git %s failed in %s: %s"
                % (" ".join(args), self.root, done.stderr.decode("utf-8", "replace").strip())
            )
        return done.returncode, out

    def is_initialised(self):
        return os.path.isdir(os.path.join(self.root, ".git"))

    def _require(self):
        if not self.is_initialised():
            raise StoreError(
                "%s is not a store yet; run `klin store init` first" % self.root
            )

    def init(self):
        """Make the root a git repository that ignores blobs, cache and catalogue.

        Safe to run again: it only adds what is missing. Returns what it did.
        """
        did = []
        if not os.path.isdir(self.root):
            os.makedirs(self.root)
            did.append("created %s" % self.root)
        if not self.is_initialised():
            self._git("init", "-q")
            did.append("git init")
        for folder in (self.blobs, self.cache):
            if not os.path.isdir(folder):
                os.makedirs(folder)
                did.append("created %s" % folder)
        wanted = []
        for name, path in (("blobs", self.blobs), ("cache", self.cache), ("catalogue", self.catalogue)):
            if path and _inside(path, self.root) and os.path.normcase(path) != os.path.normcase(self.root):
                rel = os.path.relpath(path, self.root).replace(os.sep, "/")
                wanted.append("/" + rel + ("/" if name != "catalogue" else ""))
        wanted.append("*" + PARTIAL)
        ignore = os.path.join(self.root, ".gitignore")
        have = []
        if os.path.isfile(ignore):
            have = io.open(ignore, encoding="utf-8").read().splitlines()
        missing = [line for line in wanted if line not in have]
        if missing:
            with io.open(ignore, "a", encoding="utf-8", newline="\n") as handle:
                if have and have[-1] != "":
                    handle.write("\n")
                if not have:
                    handle.write("# The asset store's records are tracked; its blobs, cache and\n")
                    handle.write("# catalogue are not (klin store init).\n")
                for line in missing:
                    handle.write(line + "\n")
            did.append("ignored %s" % ", ".join(missing))
            self.commit([".gitignore"], "klin: store init")
        return did

    def commit(self, relpaths, message):
        """Commit these paths, if they changed. Returns the commit, or None."""
        self._git("add", "--", *relpaths)
        code, _ = self._git("diff", "--cached", "--quiet", "--", *relpaths, check=False)
        if code == 0:
            return None
        self._git("commit", "-q", "-m", message, "--", *relpaths)
        return self._git("rev-parse", "HEAD")[1].strip()

    def uncommitted(self):
        """Records changed or added outside klin: holes in the history."""
        _, out = self._git("status", "--porcelain", "--untracked-files=all")
        return [line[3:] for line in out.splitlines() if line.strip()]

    # -- blobs ---------------------------------------------------------------

    def blob_path(self, sha):
        if not SHA256.match(sha or ""):
            raise StoreError("%r is not a sha256" % sha)
        return os.path.join(self.blobs, sha)

    def has(self, sha):
        return os.path.isfile(self.blob_path(sha))

    def put(self, path):
        """Store a file's bytes under their sha256. Returns `(sha, written)`.

        The same bytes twice are one blob, so `written` is False the second
        time. A blob that exists with other bytes is corruption, never
        overwritten: `verify` reports it and a person decides.
        """
        if not os.path.isfile(path):
            raise StoreError("%s is not a file" % path)
        sha = migrate.sha256(path)
        dest = self.blob_path(sha)
        if os.path.exists(dest):
            if os.path.getsize(dest) != os.path.getsize(path):
                raise StoreError(
                    "the blob %s exists with a different size; the store is "
                    "damaged, run `klin verify`" % sha
                )
            return sha, False
        if not os.path.isdir(self.blobs):
            os.makedirs(self.blobs)
        partial = dest + PARTIAL
        if os.path.exists(partial):
            os.chmod(partial, stat.S_IWRITE | stat.S_IREAD)
            os.remove(partial)
        shutil.copyfile(path, partial)
        if migrate.sha256(partial) != sha:
            os.remove(partial)
            raise StoreError("the copy of %s did not match its source; nothing was stored" % path)
        os.chmod(partial, stat.S_IREAD)
        os.replace(partial, dest)
        return sha, True

    # -- records -------------------------------------------------------------

    def record_path(self, folder):
        """`folder` is an asset's folder, absolute or relative to the root."""
        folder = folder if os.path.isabs(folder) else os.path.join(self.root, folder)
        folder = os.path.normpath(folder)
        if not _inside(folder, self.root) or os.path.normcase(folder) == os.path.normcase(self.root):
            raise StoreError("%s is not an asset folder inside the store %s" % (folder, self.root))
        for path in (self.blobs, self.cache):
            if _inside(folder, path):
                raise StoreError("%s is inside the store's %s, which holds no records" % (folder, path))
        return os.path.join(folder, RECORD)

    def read(self, folder):
        path = self.record_path(folder)
        if not os.path.isfile(path):
            raise StoreError("no %s in %s" % (RECORD, os.path.dirname(path)))
        return _load(path)

    def write(self, folder, record, message=None):
        """Write a record and commit it. Every file it names must be stored first.

        Refuses a record that edits or drops a verdict or queue mark already
        recorded, so appending stays the only way either changes.
        """
        self._require()
        problems = check_record(record)
        if problems:
            raise StoreError("the record is not valid: %s" % "; ".join(problems))
        for ref in sorted(set(referenced(record))):
            if not self.has(ref):
                raise StoreError(
                    "the record names %s, which is not in the store's blobs; "
                    "`klin store put` the file first" % ref
                )
        path = self.record_path(folder)
        if os.path.isfile(path):
            before = _load(path)
            for key in APPEND_ONLY:
                old = before.get(key) or []
                new = record.get(key) or []
                if new[: len(old)] != old:
                    raise StoreError(
                        "the record changes or drops %s already recorded; "
                        "%s are only ever appended" % (key, key)
                    )
        if not os.path.isdir(os.path.dirname(path)):
            os.makedirs(os.path.dirname(path))
        _dump(path, record)
        rel = os.path.relpath(path, self.root).replace(os.sep, "/")
        return self.commit([rel], message or "klin: record %s" % rel[: -len(RECORD) - 1])

    def append_verdict(self, folder, candidate, verdict, note=None, when=None):
        """Append one verdict on one candidate, and commit it."""
        if verdict not in VERDICTS:
            raise StoreError("a verdict is one of %s, not %r" % (", ".join(VERDICTS), verdict))
        record = self.read(folder)
        known = [c.get("sha256") for c in record.get("candidates") or []]
        if candidate not in known:
            raise StoreError("%s is not one of this asset's candidates" % candidate)
        entry = {"verdict": verdict, "candidate": candidate, "date": when or _now()}
        record.setdefault("verdicts", []).append(entry)
        if note and note.strip():
            record.setdefault("notes", []).append(_note_entry(
                text=note, candidate=candidate, verdict=len(record["verdicts"]) - 1,
                by="desk", when=entry["date"]))
        return self.write(
            folder,
            record,
            "klin: %s %s on %s" % (verdict, candidate[:12], record.get("id", "?")),
        )

    def append_note(self, folder, text=None, candidate=None, supersedes=None,
                    delete=False, by="desk", when=None):
        """Append a note, or a revision of one, and commit it.

        A new note may name a candidate. An edit names the note it replaces
        in `supersedes` and keeps that note's candidate and verdict; a
        deletion is a revision with `deleted` and no text. Nothing written
        before is changed, so the history shows every version.
        """
        record = self.read(folder)
        current = dict((n["id"], n) for n in notes_now(record))
        old = None
        if supersedes is not None:
            old = current.get(supersedes)
            if old is None:
                raise StoreError("%s is not a note on this asset now" % supersedes)
            candidate, verdict = old.get("candidate"), old.get("verdict")
        else:
            if delete:
                raise StoreError("a deletion names the note it deletes")
            verdict = None
            if candidate is not None:
                known = [c.get("sha256") for c in record.get("candidates") or []]
                if candidate not in known:
                    raise StoreError("%s is not one of this asset's candidates" % candidate)
        if not delete and not (text or "").strip():
            raise StoreError("a note needs some text; to remove one, delete it")
        entry = _note_entry(text=None if delete else text, candidate=candidate,
                            verdict=verdict, by=by, when=when, supersedes=supersedes,
                            deleted=delete)
        record.setdefault("notes", []).append(entry)
        word = "delete note" if delete else "edit note" if supersedes else "note"
        return self.write(folder, record, "klin: %s %s on %s" % (word, entry["id"], record.get("id", "?")))

    def append_queue(self, folder, mark, candidate=None, by="desk", when=None):
        """Append one queue mark (D-264): `queued` or `withdrawn` on a candidate,
        `none` (none of these) on the asset, or `withdrawn` of a `none`."""
        if mark not in QUEUE_MARKS:
            raise StoreError("a queue mark is one of %s, not %r" % (", ".join(QUEUE_MARKS), mark))
        record = self.read(folder)
        entry = {"mark": mark, "at": when or _now(), "by": by}
        if candidate is not None:
            known = dict((c.get("sha256"), c) for c in record.get("candidates") or [])
            if candidate not in known:
                raise StoreError("%s is not one of this asset's candidates" % candidate)
            if mark == "none":
                raise StoreError("'none' is a mark on the asset, not on a candidate")
            entry["candidate"] = candidate
            if known[candidate].get("key"):
                entry["key"] = known[candidate]["key"]
        elif mark == "queued":
            raise StoreError("'queued' needs a candidate")
        record.setdefault("queue", []).append(entry)
        return self.write(
            folder,
            record,
            "klin: %s %s on %s" % (mark, (candidate or "asset")[:12], record.get("id", "?")),
        )

    def records(self):
        """Every record in the store, as (path, record or error)."""
        found = []
        skip = [os.path.join(self.root, ".git"), self.blobs, self.cache]
        for here, dirs, files in os.walk(self.root):
            dirs[:] = sorted(d for d in dirs if not any(_inside(os.path.join(here, d), s) for s in skip))
            if RECORD in files:
                path = os.path.join(here, RECORD)
                try:
                    found.append((path, _load(path)))
                except StoreError as exc:
                    found.append((path, exc))
        return found

    # -- verify --------------------------------------------------------------

    def verify(self, locks=(), quick=False):
        """Everything wrong with the store, as a list of `(where, what)`.

        Every file a record or lock names must be a blob with its hash, and
        read-only. `quick` checks size and presence and skips the rehash.
        """
        problems = []
        if not self.is_initialised():
            return [(self.root, "not a store: no git repository")]
        named = {}
        for path, record in self.records():
            rel = os.path.relpath(path, self.root)
            if isinstance(record, StoreError):
                problems.append((rel, str(record)))
                continue
            for problem in check_record(record):
                problems.append((rel, problem))
            for sha in referenced(record):
                named.setdefault(sha, rel)
        for lock in locks:
            try:
                data = _load(lock)
            except StoreError as exc:
                problems.append((lock, str(exc)))
                continue
            for sha in referenced(data):
                named.setdefault(sha, lock)
        for sha in sorted(named):
            where = named[sha]
            blob = self.blob_path(sha)
            if not os.path.isfile(blob):
                problems.append((where, "names %s, which is missing from the blobs" % sha))
                continue
            if os.access(blob, os.W_OK):
                problems.append((where, "the blob %s is writable; blobs are read-only" % sha))
            if not quick and migrate.sha256(blob) != sha:
                problems.append((where, "the blob %s no longer has its hash" % sha))
        for rel in self.uncommitted():
            problems.append((rel, "changed outside klin and not committed"))
        return problems

    # -- backup --------------------------------------------------------------

    def backup(self, target):
        """Copy new blobs and the store's history to `target`. Never deletes.

        `target/blobs/` gets every blob it lacks, each checked by hash, and
        `target/store.git` is a bare repository the store's branches are
        pushed to. Returns `(blobs_copied, blobs_already_there)`.
        """
        self._require()
        if not os.path.isabs(target):
            raise StoreError("the backup target %s is not absolute" % target)
        for path in (self.root, self.blobs):
            if _inside(target, path) or _inside(path, target):
                raise StoreError("the backup %s overlaps the store's %s" % (target, path))
        dest_blobs = os.path.join(target, "blobs")
        if not os.path.isdir(dest_blobs):
            os.makedirs(dest_blobs)
        copied = there = 0
        for name in sorted(os.listdir(self.blobs)):
            if not SHA256.match(name):
                continue
            dest = os.path.join(dest_blobs, name)
            if os.path.isfile(dest):
                there += 1
                continue
            partial = dest + PARTIAL
            shutil.copyfile(os.path.join(self.blobs, name), partial)
            if migrate.sha256(partial) != name:
                os.remove(partial)
                raise StoreError("the backup copy of %s did not match; nothing more was copied" % name)
            os.chmod(partial, stat.S_IREAD)
            os.replace(partial, dest)
            copied += 1
        bare = os.path.join(target, "store.git")
        if not os.path.isdir(bare):
            os.makedirs(bare)
            subprocess.run(["git", "init", "-q", "--bare", bare], check=True)
        self._git("push", "-q", bare, "--all")
        return copied, there


def referenced(data):
    """Every sha256 a record or lock names, under a `sha256` key at any depth."""
    if isinstance(data, dict):
        for key, value in data.items():
            if key == "sha256" and isinstance(value, str):
                yield value
            else:
                for sha in referenced(value):
                    yield sha
    elif isinstance(data, list):
        for item in data:
            for sha in referenced(item):
                yield sha


def check_record(record):
    """What is wrong with a record's shape. An empty list means nothing."""
    problems = []
    if not isinstance(record, dict):
        return ["a record is a JSON object"]
    for key in ("id", "kind"):
        if not isinstance(record.get(key), str) or not record.get(key):
            problems.append("%r is missing or empty" % key)
    for sha in referenced(record):
        if not SHA256.match(sha):
            problems.append("%r is not a sha256" % sha)
    candidates = record.get("candidates", [])
    if not isinstance(candidates, list):
        problems.append("'candidates' is not a list")
        candidates = []
    known = set()
    for candidate in candidates:
        if not isinstance(candidate, dict) or not SHA256.match(str(candidate.get("sha256"))):
            problems.append("a candidate has no sha256")
        else:
            known.add(candidate["sha256"])
    notes = record.get("notes", [])
    if not isinstance(notes, list):
        problems.append("'notes' is not a list")
    else:
        seen = set("v%d" % i for i, v in enumerate(record.get("verdicts") or [])
                   if isinstance(v, dict) and v.get("note"))
        for note in notes:
            if not isinstance(note, dict) or not note.get("id"):
                problems.append("a note has no id")
                continue
            if note.get("supersedes") is not None and note["supersedes"] not in seen:
                problems.append("note %s replaces %s, which comes nowhere before it"
                                % (note["id"], note["supersedes"]))
            seen.add(note["id"])
    queue = record.get("queue", [])
    if not isinstance(queue, list):
        problems.append("'queue' is not a list")
    verdicts = record.get("verdicts", [])
    if not isinstance(verdicts, list):
        problems.append("'verdicts' is not a list")
        verdicts = []
    for verdict in verdicts:
        if not isinstance(verdict, dict) or verdict.get("verdict") not in VERDICTS:
            problems.append("a verdict is not one of %s" % ", ".join(VERDICTS))
        elif verdict.get("candidate") not in known:
            problems.append("a verdict names %s, which is not a candidate" % verdict.get("candidate"))
    return problems


def standing(record):
    """Each candidate's verdict now, after undos: {candidate sha256: verdict entry}."""
    stacks = {}
    for entry in record.get("verdicts") or []:
        stack = stacks.setdefault(entry.get("candidate"), [])
        if entry.get("verdict") == "undo":
            if stack:
                stack.pop()
        else:
            stack.append(entry)
    return dict((k, v[-1]) for k, v in stacks.items() if v)


def _note_entry(text=None, candidate=None, verdict=None, by="desk", when=None,
                supersedes=None, deleted=False):
    entry = {"id": secrets.token_hex(6), "at": when or _now(), "by": by}
    if text is not None:
        entry["text"] = text
    if candidate is not None:
        entry["candidate"] = candidate
    if verdict is not None:
        entry["verdict"] = verdict
    if supersedes is not None:
        entry["supersedes"] = supersedes
    if deleted:
        entry["deleted"] = True
    return entry


def notes_now(record):
    """The notes as they read now, oldest first, each its latest revision.

    A verdict written before notes had their own list carries its note in
    the verdict; it reads here as note `v<index>`, so it can be edited the
    same way. Each note says when it was first written (`created`), how
    many revisions it has, and the id a further edit must name.
    """
    chains = {}
    order = []
    for i, verdict in enumerate(record.get("verdicts") or []):
        if isinstance(verdict, dict) and verdict.get("note"):
            root = "v%d" % i
            chains[root] = {"id": root, "root": root, "text": verdict["note"],
                            "candidate": verdict.get("candidate"), "verdict": i,
                            "at": verdict.get("date"), "created": verdict.get("date"),
                            "by": verdict.get("by", "desk"), "revisions": 1}
            order.append(root)
    root_of = dict((k, k) for k in chains)
    for note in record.get("notes") or []:
        if not isinstance(note, dict) or not note.get("id"):
            continue
        old = note.get("supersedes")
        root = root_of.get(old) if old is not None else note["id"]
        if root is None:
            continue
        root_of[note["id"]] = root
        if old is None:
            chains[root] = {"id": note["id"], "root": root, "text": note.get("text", ""),
                            "candidate": note.get("candidate"), "verdict": note.get("verdict"),
                            "at": note.get("at"), "created": note.get("at"),
                            "by": note.get("by"), "revisions": 1}
            order.append(root)
            continue
        chain = chains.get(root)
        if chain is None:
            continue
        chain.update({"id": note["id"], "at": note.get("at"), "by": note.get("by"),
                      "revisions": chain["revisions"] + 1})
        if note.get("deleted"):
            chain["deleted"] = True
        else:
            chain["text"] = note.get("text", "")
    return [chains[r] for r in order if not chains[r].get("deleted")]


def _load(path):
    try:
        return json.loads(io.open(path, encoding="utf-8").read())
    except (OSError, ValueError) as exc:
        raise StoreError("%s: not readable JSON: %s" % (path, exc))


def _dump(path, data):
    partial = path + PARTIAL
    with io.open(partial, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True))
        handle.write("\n")
    os.replace(partial, path)
