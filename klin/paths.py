"""Where the asset store's folders are, and which layer said so.

Every path is a template. `{root}/library` names the shared library under the
store's root, and `{current_project}/{assets}` composes two others. A value is
set in one of three layers, and the later one wins:

    klin      the defaults below, shipped with klin
    global    one file for this machine (`config_path()`)
    project   the `paths:` block of the project's klin manifest

The machine file exists for the same reason `KLIN_CACHE` does. Which disk has
room for the store is a fact about the machine, not about the project, so it
does not belong in a committed manifest. A project still overrides it when it
must, such as a project that keeps its own store.

Keys beyond the built-in ones are allowed in any layer. That is how an adapter
or a project names its own folders, such as a run directory, without klin
knowing about it. A key whose value resolves to a relative path is a fragment,
like `assets`, meant to be composed into another. The built-in folder keys must
resolve to absolute paths.

Resolving creates nothing. `klin paths` only reads.
"""

import io
import os
import re

import yaml

from . import manifest

#: The built-in keys, in the order `klin paths` prints them, with klin's own
#: defaults. `root` is platform-dependent, so it is filled in by `_defaults()`.
BUILTIN = (
    ("root", None),
    ("library", "{root}/library"),
    ("projects", "{root}/projects"),
    ("current_project", "{projects}/{project}"),
    ("assets", "assets"),
    ("blobs", "{root}/blobs"),
    ("cache", "{root}/cache"),
    ("catalogue", "{root}/catalogue.sqlite"),
)

#: Keys that are fragments by design. Every other built-in key must resolve to
#: an absolute path.
FRAGMENTS = ("assets",)

#: Names a template may use that are not paths: the project's name.
NAMES = ("project",)

CONFIG_ENV = "KLIN_CONFIG"

LAYERS = ("klin", "global", "project")

#: `${VAR}` is an environment variable, left to `os.path.expandvars`.
PLACEHOLDER = re.compile(r"(?<!\$)\{([A-Za-z_][A-Za-z0-9_]*)\}")

#: A project name is one folder name, so it can never climb out of `projects`.
PROJECT_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]*$")


class PathsError(Exception):
    pass


def _defaults():
    if os.name == "nt":
        root = "%LOCALAPPDATA%/klin/store"
    else:
        root = "~/.local/share/klin/store"
    return dict((key, root if key == "root" else value) for key, value in BUILTIN)


def config_path():
    """The machine's own file: `KLIN_CONFIG`, else the platform's config folder."""
    named = os.environ.get(CONFIG_ENV)
    if named:
        return os.path.abspath(os.path.expanduser(named))
    if os.name == "nt":
        base = os.environ.get("APPDATA") or os.path.expanduser("~/AppData/Roaming")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "klin", "config.yaml")


def _block(data, where):
    got = (data or {}).get("paths") or {}
    if not isinstance(got, dict):
        raise PathsError("%s: 'paths' is not a mapping" % where)
    for key, value in got.items():
        if not isinstance(key, str) or not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", key):
            raise PathsError("%s: %r is not a usable path key" % (where, key))
        if key in NAMES:
            raise PathsError(
                "%s: '%s' is a name, not a path; set it as the manifest's "
                "top-level 'project'" % (where, key)
            )
        if not isinstance(value, str) or not value.strip():
            raise PathsError("%s: path %r is not a non-empty string" % (where, key))
    return dict(got)


def load_global(path=None):
    """The machine layer, or an empty one when the file does not exist."""
    path = path or config_path()
    if not os.path.isfile(path):
        return {}
    try:
        data = yaml.safe_load(io.open(path, encoding="utf-8").read())
    except yaml.YAMLError as exc:
        raise PathsError("%s: not valid YAML: %s" % (path, exc))
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise PathsError("%s: not a mapping" % path)
    return _block(data, path)


def project_name(data):
    """The project's name, from the manifest's `project`, else its product name.

    Never from the folder name. A session's worktree is called
    `session-15-paths`, and a store folder named after it would be a new
    project every session.
    """
    data = data or {}
    name = data.get("project")
    if name is None and data.get("product_name"):
        name = str(data["product_name"]).strip().lower().replace(" ", "-")
    if name is None:
        return None
    name = str(name)
    if not PROJECT_NAME.match(name):
        raise PathsError(
            "project name %r must be one lowercase folder name (a-z, 0-9, '.', "
            "'_', '-')" % name
        )
    return name


class Resolved(object):
    """One key: its template, the layer that set it, and its value or error."""

    def __init__(self, key, template, layer):
        self.key = key
        self.template = template
        self.layer = layer
        self.value = None
        self.error = None
        self.fragment = False

    def as_dict(self):
        return {
            "key": self.key,
            "template": self.template,
            "layer": self.layer,
            "value": self.value,
            "fragment": self.fragment,
            "error": self.error,
        }


def resolve(data=None, global_layer=None, project=None):
    """Resolve every key. Returns `(project_name, [Resolved, ...])`.

    A key that cannot resolve carries its error and the rest still resolve, so
    `klin paths` can show the whole table with the broken line marked.
    """
    layers = {
        "klin": _defaults(),
        "global": global_layer if global_layer is not None else load_global(),
        "project": _block(data, "the manifest"),
    }
    name = project if project is not None else project_name(data)
    if name is not None and not PROJECT_NAME.match(name):
        raise PathsError("project name %r is not one lowercase folder name" % name)

    order = [key for key, _ in BUILTIN]
    for layer in LAYERS:
        for key in sorted(layers[layer]):
            if key not in order:
                order.append(key)

    table = {}
    for key in order:
        for layer in reversed(LAYERS):
            if key in layers[layer]:
                table[key] = Resolved(key, layers[layer][key], layer)
                break

    done = {}

    def value_of(key, stack):
        if key in done:
            return done[key]
        if key in stack:
            cycle = " -> ".join(stack[stack.index(key):] + [key])
            raise PathsError("the templates refer to each other: %s" % cycle)
        if key == "project":
            if name is None:
                raise PathsError(
                    "no project name: add 'project: <name>' to the klin manifest, "
                    "or pass --project"
                )
            return name
        if key not in table:
            raise PathsError("{%s} is not a path klin knows" % key)
        entry = table[key]

        def fill(match):
            return value_of(match.group(1), stack + [key])

        text = PLACEHOLDER.sub(fill, entry.template)
        text = os.path.expanduser(os.path.expandvars(text))
        if manifest.UNEXPANDED.search(text):
            raise PathsError(
                "%r after expansion, so a variable in it is not set on this "
                "machine" % text
            )
        if os.path.isabs(text):
            text = os.path.normpath(text)
        else:
            text = os.path.normpath(text) if text not in (".", "") else text
            if key not in FRAGMENTS and key in dict(BUILTIN):
                raise PathsError(
                    "resolved to %r, which is not absolute; the store's folders "
                    "live outside every checkout" % text
                )
        done[key] = text
        return text

    for key in order:
        entry = table[key]
        try:
            entry.value = value_of(key, [])
            entry.fragment = not os.path.isabs(entry.value)
        except PathsError as exc:
            entry.error = str(exc)
    return name, [table[key] for key in order]


def expand(template, data=None, global_layer=None, project=None):
    """Resolve one template against the layers, as `klin migrate` names a target."""
    name, entries = resolve(data, global_layer, project)
    values = dict((e.key, e) for e in entries)

    def fill(match):
        key = match.group(1)
        if key == "project":
            if name is None:
                raise PathsError("no project name for {project}")
            return name
        if key not in values:
            raise PathsError("{%s} is not a path klin knows" % key)
        if values[key].error:
            raise PathsError("{%s} does not resolve: %s" % (key, values[key].error))
        return values[key].value

    text = PLACEHOLDER.sub(fill, template)
    text = os.path.expanduser(os.path.expandvars(text))
    if manifest.UNEXPANDED.search(text):
        raise PathsError("%r after expansion: a variable in it is not set" % text)
    if not os.path.isabs(text):
        raise PathsError("%r is not absolute" % text)
    return os.path.normpath(text)
