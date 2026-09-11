#!/usr/bin/env python3
"""Enforce the clean-architecture dependency rule by static import analysis.

Rules (see docs/architecture.md):

1. Layers point inward. A module in an outer layer may import inner or same-layer
   modules, never an outer one. Order, innermost first:
       domain < application < adapters < infrastructure < ui
2. `domain` and `application` never import a GUI or BLE framework.

Pure stdlib, so it runs anywhere the project does. Exits non-zero on any breach.
"""

import ast
import sys
from pathlib import Path

PACKAGE = "ble_diag_console"
SRC = Path(__file__).resolve().parent.parent / "src" / PACKAGE

LAYERS = ["domain", "application", "adapters", "infrastructure", "ui"]
RANK = {name: index for index, name in enumerate(LAYERS)}

FRAMEWORK_FORBIDDEN = {"bleak", "PySide6", "qasync", "pyqtgraph"}
FRAMEWORK_FREE_LAYERS = {"domain", "application"}


def module_name(path: Path) -> str:
    parts = path.relative_to(SRC.parent).with_suffix("").parts
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def layer_of(dotted: str) -> str | None:
    parts = dotted.split(".")
    if len(parts) >= 2 and parts[0] == PACKAGE and parts[1] in RANK:
        return parts[1]
    return None


def resolve(node: ast.ImportFrom, pkg: str) -> str:
    if node.level == 0:
        return node.module or ""
    base = pkg.split(".")
    base = base[: len(base) - (node.level - 1)]
    return ".".join([*base, node.module]) if node.module else ".".join(base)


def imported_targets(tree: ast.AST, pkg: str):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name, node.lineno
        elif isinstance(node, ast.ImportFrom):
            yield resolve(node, pkg), node.lineno


def main() -> int:
    violations: list[str] = []

    for path in sorted(SRC.rglob("*.py")):
        dotted = module_name(path)
        pkg = dotted.rsplit(".", 1)[0] if "." in dotted else dotted
        this_layer = layer_of(dotted)
        if this_layer is None:
            continue

        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for target, lineno in imported_targets(tree, pkg):
            top = target.split(".")[0]
            if top in FRAMEWORK_FORBIDDEN and this_layer in FRAMEWORK_FREE_LAYERS:
                violations.append(
                    f"{dotted}:{lineno}: {this_layer} must stay framework-free, imports {target!r}"
                )
            other = layer_of(target)
            if other is not None and RANK[other] > RANK[this_layer]:
                violations.append(
                    f"{dotted}:{lineno}: {this_layer} may not import "
                    f"outer layer {other} ({target!r})"
                )

    if violations:
        print("Architecture boundary violations:")
        for line in violations:
            print(f"  {line}")
        return 1

    print(f"Architecture boundaries OK ({len(LAYERS)} layers checked under {PACKAGE}/).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
