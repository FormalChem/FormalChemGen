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

_ROOTS = ("ChemPaperLib", "Chemlib", "ChemlibAlpha", "FormalChem")
_BUILD = Path(".lake/build/lib/lean")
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


def resolve_formalchem_root(formalchem_root=None, *, prefer_dual=False) -> Path:
    """Preserve standalone v2 precedence. v3 prefers the unified Lake project."""
    keys = ("CHEMLIB_ROOT", "FORMALCHEM_ROOT")
    if prefer_dual:
        keys = keys[::-1]
    if formalchem_root is None:
        formalchem_root = next((os.environ[k] for k in keys if os.environ.get(k)), None)
    if formalchem_root is not None:
        return Path(formalchem_root).expanduser().resolve()
    parent = Path(__file__).resolve().parents[2]
    core = Path(os.environ.get("FORMALCHEM_CORE_ROOT", parent / "formalchem-core")).expanduser()
    for base in (parent, core):
        if prefer_dual and (base / "FormalChem" / _BUILD / "FormalChem.olean").is_file():
            return (base / "FormalChem").resolve()
        if (base / "chemlib" / _BUILD / "Chemlib.olean").is_file():
            return (base / "chemlib").resolve()
        if (base / "FormalChem/lean-toolchain").is_file():
            return (base / "FormalChem").resolve()
    return parent / "FormalChem"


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
    qualified_module_paths: tuple[tuple[str, Path], ...] = ()
    orphan_oleans_excluded: int = 0

    @property
    def qualified_modules(self) -> frozenset[str]:
        return frozenset(name for name, _ in self.qualified_module_paths)

    def qualify_module(self, logical_module: str, *, allowed: frozenset[str] | None = None) -> str:
        if not _valid(logical_module):
            raise ValueError(f"invalid Lean module: {logical_module!r}")
        if allowed is not None and logical_module not in allowed:
            raise ValueError(f"unapproved Lean module: {logical_module}")
        if logical_module.partition(".")[0] in _ROOTS:
            if logical_module not in self.qualified_modules:
                raise ValueError(f"unapproved Lean module: {logical_module}")
            return logical_module
        if logical_module not in self.discovered_modules:
            raise ValueError(f"unapproved Lean module: {logical_module}")
        root = dict(self.module_roots).get(logical_module, self.root_namespace)
        if root == "ChemlibAlpha" and self.alpha_namespace is None:
            raise FileNotFoundError("ChemlibAlpha.olean is required")
        if root not in (self.root_namespace, "ChemlibAlpha", "FormalChem"):
            raise ValueError(f"unsupported module root: {root}")
        return f"{root}.{logical_module}"

    def module_olean_path(self, logical_module: str) -> Path:
        paths = self.qualified_module_paths if logical_module.partition(".")[0] in _ROOTS else self.module_olean_paths
        path = dict(paths).get(logical_module)
        if path is None:
            raise FileNotFoundError(f"no compiled module: {logical_module}")
        return path

    def module_olean_sha256(self, logical_module: str) -> str:
        return _digest(self.module_olean_path(logical_module))


def _auxiliary_roots(projects):
    exact = {f"{root}.LintAll" for root in _ROOTS}
    subtrees = {f"{root}.{part}" for root in _ROOTS
                for part in ("Tools", "tools", "Lint", "lint", "ChemlibLint")}
    for project in projects:
        path = project / "lakefile.toml"
        if _present(path):
            with _file(path) as stream:
                for lib in tomllib.load(stream).get("lean_lib", ()):
                    if lib["name"] not in _ROOTS:
                        exact.update(lib.get("roots", [lib["name"]]))
                        for glob in lib.get("globs", ()):
                            if glob.endswith((".*", ".+")):
                                subtrees.add(glob[:-2])
                            if not glob.endswith(".+"):
                                exact.add(glob.removesuffix(".*"))
    return exact | subtrees, subtrees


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
    formalchem_root: Path | str | None = None, *, module_root_overrides: Mapping[str, str] | None = None,
) -> LeanLibraryBackend:
    raw_root = resolve_formalchem_root() if formalchem_root is None else Path(formalchem_root).expanduser()
    if raw_root.is_symlink():
        raise ValueError(f"symlink library root rejected: {raw_root}")
    project = raw_root.resolve()
    package = project / ".lake/packages/chemlib"
    local = project / _BUILD
    layouts = ((project, "Chemlib"), (package, "Chemlib"), (project, "ChemPaperLib"))
    for source, root in layouts:
        sentinel = source / _BUILD / (root + ".olean")
        if _present(sentinel) and _present(source / (root + ".lean")):
            break
    else:
        raise FileNotFoundError("no compiled Chemlib or ChemPaperLib library")

    modern = root == "Chemlib"
    projects = (project, package) if modern else (project,)
    sources = {p / _BUILD: p for p in projects if _has_directory(p / _BUILD)}
    libraries = tuple(sources)
    exact, subtrees = _auxiliary_roots(projects)
    alpha = next((d / "ChemlibAlpha.olean" for d in libraries
                  if modern and _present(d / "ChemlibAlpha.olean")
                  and _present(sources[d] / "ChemlibAlpha.lean")), None)
    namespaces = [root]
    if alpha:
        namespaces.append("ChemlibAlpha")
    if modern and _present(local / "FormalChem.olean") and _present(project / "FormalChem.lean"):
        namespaces.append("FormalChem")
    artifacts = {}
    selected = {}
    ambiguous = set()
    orphans = set()
    for namespace in namespaces:
        for lib in libraries:
            if namespace == "FormalChem" and lib != local:
                continue
            if not _has_directory(lib / namespace) or namespace in subtrees:
                continue
            for name, path in _scan(lib / namespace, namespace + ".", exact, subtrees):
                if not _present(sources[lib] / path.relative_to(lib).with_suffix(".lean")):
                    orphans.add((lib, name))
                    continue
                logical = name.partition(".")[2]
                # Lean resolves imports in LEAN_PATH order. A stale local file
                # must not shadow an otherwise valid dependency with this name.
                if lib != local and (local, name) in orphans:
                    raise ValueError(f"orphan shadows compiled module: {name}")
                previous = artifacts.setdefault((namespace, logical), path)
                if previous != path and _digest(previous) != _digest(path):
                    raise ValueError(f"conflicting compiled modules: {name}")
                if selected.setdefault(logical, namespace) != namespace and namespace == "FormalChem":
                    ambiguous.add(logical)
    for logical in ambiguous:
        del selected[logical]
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
        tuple(sorted((f"{ns}.{m}", p) for (ns, m), p in artifacts.items())), len(orphans),
    )


def import_line(logical_module: str, *, backend: LeanLibraryBackend, allowed=None) -> str:
    return "import " + backend.qualify_module(logical_module, allowed=allowed)


def qualify_root_namespace(logical_namespace: str, *, backend: LeanLibraryBackend) -> str:
    """Render module-qualified declarations and namespace opens, including Alpha."""
    if not _valid(logical_namespace):
        raise ValueError(f"invalid Lean namespace: {logical_namespace!r}")
    first, _, rest = logical_namespace.partition(".")
    if first == "FormalChem" or any(n.startswith("FormalChem.") for n in backend.qualified_modules):
        # A declaration need not live under its importing module. Never rewrite
        # an explicit physical namespace or guess between two libraries.
        if first in _ROOTS:
            if any(n.startswith(first + ".") for n in backend.qualified_modules):
                return logical_namespace
            raise ValueError(f"unavailable Lean namespace: {first}")
        roots = set()
        for name in backend.qualified_modules:
            root, _, module = name.partition(".")
            if (module == logical_namespace or module.startswith(logical_namespace + ".")
                    or logical_namespace.startswith(module + ".")):
                roots.add(root)
        if len(roots) > 1:
            raise ValueError(f"ambiguous Lean namespace: {logical_namespace}")
        if roots:
            return roots.pop() + "." + logical_namespace
        return logical_namespace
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
