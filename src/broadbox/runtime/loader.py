"""Load a sandbox's Python files by path, so two sandboxes in one process never see each other's modules.

Each file is imported under a unique module name (`broadbox_sandbox_<hash>.<stem>`). While it is imported its
folder is first on `sys.path`, so `import helpers` finds a sibling file; afterwards every module imported from
inside that folder is renamed under the same unique prefix, so another sandbox's `helpers` is a different
module. A sibling module imported lazily, inside a function at call time, is therefore not supported.
"""

from __future__ import annotations

import hashlib
import importlib.util
import sys
from pathlib import Path


def _prefix(folder: Path) -> str:
    return "broadbox_sandbox_" + hashlib.sha256(str(folder.resolve()).encode("utf-8")).hexdigest()[:12]


def load_file(path, *, label: str | None = None):
    """Import one Python file and return the module. Raises whatever the import raises."""
    path = Path(path).resolve()
    folder = path.parent
    name = f"{_prefix(folder)}.{label or path.stem}"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path.name}")
    module = importlib.util.module_from_spec(spec)
    before = set(sys.modules)
    sys.path.insert(0, str(folder))
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    finally:
        try:
            sys.path.remove(str(folder))
        except ValueError:
            pass
        _rename_siblings(folder, before)
    return module


def _rename_siblings(folder: Path, before: set) -> None:
    prefix = _prefix(folder)
    for mod_name in set(sys.modules) - before:
        if mod_name.startswith(prefix):
            continue
        module = sys.modules.get(mod_name)
        file = getattr(module, "__file__", None)
        if not file:
            continue
        try:
            inside = folder in Path(file).resolve().parents
        except OSError:
            inside = False
        if inside:
            sys.modules[f"{prefix}.{mod_name}"] = sys.modules.pop(mod_name)


def defined_functions(module, names) -> dict:
    """The functions of `names` that a module defines (a function that is not defined is not called)."""
    found = {}
    for n in names:
        fn = getattr(module, n, None)
        if callable(fn):
            found[n] = fn
    return found
