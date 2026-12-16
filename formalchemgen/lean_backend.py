"""Read-only discovery of compiled chemistry libraries."""

from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import stat
import tomllib
from typing import Literal

_ROOTS = ("ChemPaperLib", "Chemlib", "ChemlibAlpha")
_IDENT = r"[A-Za-z_][A-Za-z0-9_]*"
_MODULE = re.compile(rf"{_IDENT}(?:\.{_IDENT})*")
_RESERVED = frozenset("_ by let fun forall in if then else match with do have show from return "
                      "theorem lemma def axiom opaque macro elab syntax import namespace end".split())


def _valid(name):
    return (isinstance(name, str) and _MODULE.fullmatch(name) is not None
            and _RESERVED.isdisjoint(name.split(".")))


@contextmanager
def _directory(path):
    """Open each component relative to its parent, without following links."""
    path = path.absolute()
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(path.anchor, flags)
    try:
        for part in path.parts[1:]:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


@contextmanager
def _file(path):
    with _directory(path.parent) as directory:
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError(f"expected a regular file: {path}")
            yield stream


def _present(path):
    try:
        with _file(path):
            return True
    except FileNotFoundError:
        return False


def _digest(path):
    with _file(path) as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _has_directory(path):
    try:
        with _directory(path):
            return True
    except FileNotFoundError:
        return False


@dataclass(frozen=True, slots=True)
class LeanLibraryBackend:
    backend_kind: Literal["chempaperlib_v04", "chemlib_v05"]
    root_namespace: Literal["ChemPaperLib", "Chemlib"]
    sentinel_path: Path | None = None
    alpha_namespace: str | None = None
    alpha_sentinel_path: Path | None = None
    alpha_olean_sha256: str | None = None
    discovered_modules: frozenset[str] = frozenset()
    module_roots: tuple[tuple[str, str], ...] = ()
    module_olean_paths: tuple[tuple[str, Path], ...] = ()
    library_dirs: tuple[Path, ...] = ()

    def qualify_module(self, logical_module: str, *, allowed: frozenset[str] | None = None) -> str:
        if not _valid(logical_module):
            raise ValueError(f"invalid Lean module: {logical_module!r}")
        if logical_module not in self.discovered_modules or allowed is not None and logical_module not in allowed:
            raise ValueError(f"unapproved Lean module: {logical_module}")
        root = dict(self.module_roots).get(logical_module, self.root_namespace)
        if root == "ChemlibAlpha" and self.alpha_namespace is None:
            raise FileNotFoundError("ChemlibAlpha.olean is required")
        if root not in (self.root_namespace, "ChemlibAlpha"):
            raise ValueError(f"unsupported module root: {root}")
        return f"{root}.{logical_module}"

    def module_olean_path(self, logical_module: str) -> Path:
        path = dict(self.module_olean_paths).get(logical_module)
        if path is None:
            raise FileNotFoundError(f"no compiled module: {logical_module}")
        return path

    def module_olean_sha256(self, logical_module: str) -> str:
        return _digest(self.module_olean_path(logical_module))


def _auxiliary_roots(projects):
    exact, subtrees = set(), set()
    configured = False
    for project in projects:
        path = project / "lakefile.toml"
        if _present(path):
            configured = True
            with _file(path) as stream:
                for lib in tomllib.load(stream).get("lean_lib", ()):
                    if lib["name"] not in _ROOTS:
                        exact.update(lib.get("roots", [lib["name"]]))
                        for glob in lib.get("globs", ()):
                            if glob.endswith((".*", ".+")):
                                subtrees.add(glob[:-2])
                            if not glob.endswith(".+"):
                                exact.add(glob.removesuffix(".*"))
    if not configured:
        exact.update(f"{root}.LintAll" for root in _ROOTS)
    return exact, subtrees


def _scan(directory, prefix, exact, subtrees):
    with _directory(directory) as fd, os.scandir(fd) as entries:
        for entry in entries:
            if entry.is_dir(follow_symlinks=False):
                name = prefix + entry.name
                if "." not in entry.name and _valid(entry.name) and name not in subtrees:
                    yield from _scan(directory / entry.name, name + ".", exact, subtrees)
            elif entry.name.endswith(".olean") and entry.is_file(follow_symlinks=False):
                stem = entry.name[:-6]
                if "." not in stem and _valid(stem) and prefix + stem not in exact:
                    yield prefix + stem, directory / entry.name


def detect_lean_library_backend(
    formalchem_root: Path | str, *, module_root_overrides: Mapping[str, str] | None = None,
) -> LeanLibraryBackend:
    raw_root = Path(formalchem_root)
    if raw_root.is_symlink():
        raise ValueError(f"symlink library root rejected: {raw_root}")
    project = raw_root.resolve()
    package = project / ".lake/packages/chemlib"
    build = Path(".lake/build/lib/lean")
    local, packaged = project / build, package / build
    layouts = ((local, "Chemlib"), (packaged, "Chemlib"), (local, "ChemPaperLib"))
    for directory, root in layouts:
        sentinel = directory / (root + ".olean")
        if _present(sentinel):
            break
    else:
        raise FileNotFoundError("no compiled Chemlib or ChemPaperLib library")

    modern = root == "Chemlib"
    projects = (project, package) if modern else (project,)
    libraries = tuple(p / build for p in projects if _has_directory(p / build))
    exact, subtrees = _auxiliary_roots(projects)
    alpha = next((d / "ChemlibAlpha.olean" for d in libraries
                  if modern and _present(d / "ChemlibAlpha.olean")), None)
    artifacts = {}
    selected = {}
    for namespace in (root, "ChemlibAlpha") if alpha else (root,):
        for lib in libraries:
            if not _has_directory(lib / namespace) or namespace in subtrees:
                continue
            for name, path in _scan(lib / namespace, namespace + ".", exact, subtrees):
                logical = name.partition(".")[2]
                previous = artifacts.setdefault((namespace, logical), path)
                if previous != path and _digest(previous) != _digest(path):
                    raise ValueError(f"conflicting compiled modules: {name}")
                selected.setdefault(logical, namespace)
    for logical, namespace in (module_root_overrides or {}).items():
        if namespace == "ChemlibAlpha" and not alpha:
            raise FileNotFoundError("ChemlibAlpha.olean is required")
        if (namespace, logical) not in artifacts:
            raise ValueError(f"missing module for root override: {namespace}.{logical}")
        selected[logical] = namespace
    roots = tuple(sorted(selected.items()))
    return LeanLibraryBackend(
        "chemlib_v05" if modern else "chempaperlib_v04", root, sentinel,
        "ChemlibAlpha" if alpha else None, alpha, _digest(alpha) if alpha else None,
        frozenset(selected), roots, tuple((m, artifacts[ns, m]) for m, ns in roots), libraries,
    )


def import_line(logical_module: str, *, backend: LeanLibraryBackend, allowed=None) -> str:
    return "import " + backend.qualify_module(logical_module, allowed=allowed)


def qualify_root_namespace(logical_namespace: str, *, backend: LeanLibraryBackend) -> str:
    """Render module-qualified declarations and namespace opens, including Alpha."""
    if not _valid(logical_namespace):
        raise ValueError(f"invalid Lean namespace: {logical_namespace!r}")
    first, _, rest = logical_namespace.partition(".")
    logical = rest if first in _ROOTS else logical_namespace
    if not logical:
        return backend.root_namespace
    prefix = logical
    while prefix:
        if prefix in backend.discovered_modules:
            return backend.qualify_module(prefix) + logical[len(prefix):]
        prefix = prefix.rpartition(".")[0]
    descendants = sorted(m for m in backend.discovered_modules if m.startswith(logical + "."))
    if descendants:
        roots = {backend.qualify_module(m).partition(".")[0] for m in descendants}
        if len(roots) == 1:
            return roots.pop() + "." + logical
    if first in _ROOTS or descendants:
        return backend.root_namespace + "." + logical
    return logical


def parent_namespaces(*modules: str, backend: LeanLibraryBackend) -> str:
    parents = (backend.qualify_module(module).rsplit(".", 1)[0] for module in modules)
    return " ".join(dict.fromkeys(parents))


def extract_logical_module(import_line_text: str) -> str | None:
    words = import_line_text.split()
    if len(words) == 2 and words[0] == "import":
        root, _, module = words[1].partition(".")
        if root in _ROOTS and _valid(module):
            return module
    return None
