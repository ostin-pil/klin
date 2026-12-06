"""Copy an existing folder into the store, after showing the plan.

`klin migrate <source> <target>` plans first and changes nothing. With
`--apply` it copies every file, checks each copy's sha256 against its source,
and still deletes nothing: the source stays where it was until a person
removes it, once no script names it any more. A move that never deletes is a
copy, so that is what this does, and it says so.

It never overwrites. A file already at the target with the same bytes is
counted as already there, which makes a second run after a partial one safe.
A file there with different bytes is a conflict, and any conflict stops the
whole apply before anything is written.
"""

import hashlib
import os
import shutil


class MigrateError(Exception):
    pass


CHUNK = 1 << 20


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            block = handle.read(CHUNK)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def _inside(child, parent):
    child = os.path.normcase(os.path.abspath(child))
    parent = os.path.normcase(os.path.abspath(parent))
    return child == parent or child.startswith(parent.rstrip(os.sep) + os.sep)


class Step(object):
    """One file: where it comes from, where it goes, and what will happen."""

    COPY = "copy"
    THERE = "already there"
    CONFLICT = "conflict"

    def __init__(self, relative, source, target, size, action):
        self.relative = relative
        self.source = source
        self.target = target
        self.size = size
        self.action = action


def plan(source, target):
    """Every file under `source`, and what an apply would do with it."""
    if not os.path.isdir(source):
        raise MigrateError("%s is not a folder" % source)
    if not os.path.isabs(target):
        raise MigrateError("the target %s is not absolute" % target)
    if _inside(target, source) or _inside(source, target):
        raise MigrateError(
            "%s and %s overlap; a folder cannot be copied into itself or its "
            "parent" % (source, target)
        )
    if os.path.exists(target) and not os.path.isdir(target):
        raise MigrateError("the target %s exists and is not a folder" % target)
    steps = []
    for here, dirs, files in os.walk(source):
        dirs.sort()
        for name in sorted(files):
            path = os.path.join(here, name)
            if os.path.islink(path):
                raise MigrateError(
                    "%s is a link; klin copies bytes, and a link's target may "
                    "be outside the folder" % path
                )
            relative = os.path.relpath(path, source)
            dest = os.path.join(target, relative)
            size = os.path.getsize(path)
            action = Step.COPY
            if os.path.exists(dest):
                if os.path.isdir(dest):
                    action = Step.CONFLICT
                elif os.path.getsize(dest) == size and sha256(dest) == sha256(path):
                    action = Step.THERE
                else:
                    action = Step.CONFLICT
            steps.append(Step(relative, path, dest, size, action))
    return steps


def apply(steps):
    """Copy every `copy` step and verify it. Refuses if any step conflicts."""
    conflicts = [s for s in steps if s.action == Step.CONFLICT]
    if conflicts:
        raise MigrateError(
            "%d file(s) at the target differ from the source, so nothing was "
            "copied; the first is %s" % (len(conflicts), conflicts[0].target)
        )
    copied = 0
    for step in steps:
        if step.action != Step.COPY:
            continue
        parent = os.path.dirname(step.target)
        if not os.path.isdir(parent):
            os.makedirs(parent)
        partial = step.target + ".klin-partial"
        shutil.copy2(step.source, partial)
        if sha256(partial) != sha256(step.source):
            os.remove(partial)
            raise MigrateError(
                "the copy of %s did not match its source; it was removed and "
                "the source is untouched" % step.source
            )
        os.replace(partial, step.target)
        copied += 1
    return copied
