"""Resolve FormalChem library modules against the installed Lean build."""

from collections.abc import Mapping
from dataclasses import dataclass
import hashlib
from pathlib import Path
from typing import Literal


NH3_ALLOWED_LOGICAL_MODULES = frozenset({
    "Foundations.Units", "Foundations.Stoichiometry",
    "Composition.PetriNet", "Composition.PlaceInvariants", "Composition.TInvariants",
    "Composition.OpenNetworks", "Composition.WiringDiagrams",
    "Kinetics.ArrheniusLaw", "Electrochemistry.ButlerVolmer", "Electrochemistry.NernstEquation",
    "SurfaceAndCatalysis.Simplex", "SurfaceAndCatalysis.FowlerGuggenheim",
    "SurfaceAndCatalysis.MarsVanKrevelen", "SurfaceAndCatalysis.TemkinIsotherm",
    "OrganicAndInorganic.KineticIsotopeEffect", "Thermodynamics.ActivityCoefficients",
})
KNOWN_LOGICAL_MODULES = NH3_ALLOWED_LOGICAL_MODULES | {
    "SurfaceAndCatalysis.LangmuirIsotherm", "ChemicalEngineering.Reactors",
}
_ROOTS = ("ChemPaperLib", "Chemlib", "ChemlibAlpha")
_MODULE_GROUPS = frozenset(module.partition(".")[0] for module in KNOWN_LOGICAL_MODULES)


@dataclass(frozen=True, slots=True)
class LeanLibraryBackend:
    backend_kind: Literal["chempaperlib_v04", "chemlib_v05"]
    root_namespace: Literal["ChemPaperLib", "Chemlib"]
    sentinel_path: Path | None = None
    alpha_namespace: str | None = None
    alpha_sentinel_path: Path | None = None
    alpha_olean_sha256: str | None = None
    module_root_overrides: tuple[tuple[str, str], ...] = ()

    def qualify_module(self, logical_module: str, *, allowed: frozenset[str] = KNOWN_LOGICAL_MODULES) -> str:
        if logical_module not in KNOWN_LOGICAL_MODULES or logical_module not in allowed:
            raise ValueError(f"unapproved Lean module: {logical_module}")
        root = dict(self.module_root_overrides).get(logical_module, self.root_namespace)
        if root == "ChemlibAlpha" and self.alpha_namespace is None:
            raise FileNotFoundError("ChemlibAlpha.olean is required")
        if root != self.root_namespace and root != "ChemlibAlpha":
            raise ValueError(f"unsupported module root: {root}")
        return f"{root}.{logical_module}"


DEFAULT_V04_BACKEND = LeanLibraryBackend("chempaperlib_v04", "ChemPaperLib")


def detect_lean_library_backend(
    formalchem_root: Path | str, *, module_root_overrides: Mapping[str, str] | None = None,
) -> LeanLibraryBackend:
    root = Path(formalchem_root)
    local_lib = root / ".lake/build/lib/lean"
    pkg_lib = root / ".lake/packages/chemlib/.lake/build/lib/lean"
    core = local_lib / "Chemlib.olean"
    libraries = (local_lib,)
    if not core.is_file():
        core = pkg_lib / "Chemlib.olean"
        libraries = (local_lib, pkg_lib)
    overrides = dict(module_root_overrides or {})
    alpha_path = next((lib / "ChemlibAlpha.olean" for lib in libraries
                       if (lib / "ChemlibAlpha.olean").is_file()), None)
    if core.is_file():
        if alpha_path:
            for module in KNOWN_LOGICAL_MODULES:
                artifact = Path(*module.split(".")).with_suffix(".olean")
                if (alpha_path.parent / "ChemlibAlpha" / artifact).is_file() and not any(
                    (lib / "Chemlib" / artifact).is_file() for lib in libraries
                ):
                    overrides.setdefault(module, "ChemlibAlpha")
        backend = LeanLibraryBackend(
            "chemlib_v05", "Chemlib", core, "ChemlibAlpha" if alpha_path else None, alpha_path,
            hashlib.sha256(alpha_path.read_bytes()).hexdigest() if alpha_path else None,
            tuple(sorted(overrides.items())),
        )
    else:
        legacy = local_lib / "ChemPaperLib.olean"
        if not legacy.is_file():
            if alpha_path:
                raise FileNotFoundError(f"missing Chemlib.olean for {alpha_path}")
            raise FileNotFoundError(f"expected Chemlib.olean in {local_lib} or {pkg_lib}, or {legacy}")
        backend = LeanLibraryBackend("chempaperlib_v04", "ChemPaperLib", legacy,
                                     module_root_overrides=tuple(sorted(overrides.items())))
    for module in overrides:
        backend.qualify_module(module)
    return backend


def import_line(logical_module: str, *, backend: LeanLibraryBackend = DEFAULT_V04_BACKEND,
                allowed: frozenset[str] = KNOWN_LOGICAL_MODULES) -> str:
    return "import " + backend.qualify_module(logical_module, allowed=allowed)


def qualify_root_namespace(logical_namespace: str, *, backend: LeanLibraryBackend = DEFAULT_V04_BACKEND) -> str:
    """Render a library namespace while leaving relative open tokens such as PetriNet alone."""
    first, _, rest = logical_namespace.partition(".")
    if first in _ROOTS and not rest:
        return backend.root_namespace
    path = rest if first in _ROOTS else logical_namespace
    if path in KNOWN_LOGICAL_MODULES:
        return backend.qualify_module(path)
    if first in _ROOTS or path.partition(".")[0] in _MODULE_GROUPS:
        return f"{backend.root_namespace}.{path}"
    return logical_namespace


def parent_namespaces(*modules: str, backend: LeanLibraryBackend) -> str:
    """Open each imported parent once, even when siblings are split across Core and Alpha."""
    parents = (backend.qualify_module(module).rsplit(".", 1)[0] for module in modules)
    return " ".join(dict.fromkeys(parents))


def extract_logical_module(import_line_text: str) -> str | None:
    """Extract one logical module from a single library import (including unknown modules)."""
    words = import_line_text.split()
    if len(words) == 2 and words[0] == "import":
        root, _, module = words[1].partition(".")
        if root in _ROOTS and module:
            return module
    return None
