#!/usr/bin/env python3
"""Regenerate the machine-readable part of the Source Lab pipeline reference.

`console/source_pipeline.json` mixes two things: curated prose (stage descriptions,
requests, flow steps) and structural data that can be read from the engine itself.
The old `graph` block was a hand-made snapshot of 15 stages: nothing regenerated it,
so it drifted silently and no view read it.

This tool replaces that block with `engineMap`, an AST-derived map of
`source-lab/engine/source_lab`: every module with its summary and public symbols,
and one edge per internal import. It is deterministic (sorted, no timestamps in the
digest), needs no imports of the engine and no network, and writes the same bytes
for the same tree.

Run it after changing the engine or the curated sections:

    python3 source-lab/scripts/build_reference_data.py --write
    python3 source-lab/scripts/build_reference_data.py --check   # CI: exit 1 on drift

`--check` compares only generated content; `date` and `revision` are provenance and
are refreshed by `--write`.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import subprocess
import sys

ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
REFERENCE = os.path.join(ROOT, "console", "source_pipeline.json")
PACKAGE = os.path.join(ROOT, "source-lab", "engine", "source_lab")
PACKAGE_NAME = "source_lab"
TOOL = "source-lab/scripts/build_reference_data.py"
VERSION = 1
# Curated blocks that this tool must never rewrite.
CURATED = ("stages", "requests", "signatures", "riskRules", "manifestCandidates",
           "dependencyManifests", "flowSteps")


def _summary(node: ast.AST) -> str:
    doc = ast.get_docstring(node) or ""
    line = doc.strip().splitlines()[0].strip() if doc.strip() else ""
    return line[:240]


def _module_id(path: str, package: str | None = None) -> str:
    relative = os.path.relpath(path, os.path.realpath(package or PACKAGE)).replace(os.sep, "/")
    stem = relative[:-3] if relative.endswith(".py") else relative
    if stem.endswith("/__init__"):
        stem = stem[: -len("/__init__")]
    elif stem == "__init__":
        stem = ""
    dotted = stem.replace("/", ".") if stem else ""
    return f"{PACKAGE_NAME}.{dotted}" if dotted else PACKAGE_NAME


def _public_symbols(tree: ast.Module) -> list[dict]:
    symbols = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            symbols.append({"name": node.name, "kind": "function", "line": node.lineno})
        elif isinstance(node, ast.ClassDef):
            symbols.append({"name": node.name, "kind": "class", "line": node.lineno})
    return sorted(symbols, key=lambda item: (item["line"], item["name"]))


def _internal_imports(tree: ast.Module, module_id: str) -> set[str]:
    """Absolute `source_lab…` imports and relative ones, resolved to module ids."""
    package_parts = module_id.split(".")
    edges: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == PACKAGE_NAME or alias.name.startswith(PACKAGE_NAME + "."):
                    edges.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package_parts[:-node.level] if node.level <= len(package_parts) else []
                prefix = base + ([node.module] if node.module else [])
                if node.module:
                    edges.add(".".join(prefix))
                # `from . import beta` names a module, not just the package.
                for alias in node.names:
                    if alias.name != "*":
                        edges.add(".".join(prefix + [alias.name]))
            elif node.module and (node.module == PACKAGE_NAME or node.module.startswith(PACKAGE_NAME + ".")):
                edges.add(node.module)
                # `from source_lab import alpha` imports the submodule when it exists.
                for alias in node.names:
                    if alias.name != "*":
                        edges.add(node.module + "." + alias.name)
    return {edge for edge in edges if edge != module_id}


def build_engine_map(package: str | None = None) -> dict:
    """The generated block: nodes for modules, edges for imports, and a digest."""
    package = os.path.realpath(package or PACKAGE)
    if not os.path.isdir(package):
        raise SystemExit(f"missing engine package: {package}")
    nodes: list[dict] = []
    edges: list[dict] = []
    edge_ids: set[tuple[str, str]] = set()
    for base, dirnames, filenames in os.walk(package):
        dirnames[:] = sorted(name for name in dirnames if name not in ("__pycache__", "tests"))
        for name in sorted(filenames):
            if not name.endswith(".py"):
                continue
            path = os.path.join(base, name)
            with open(path, "rb") as handle:
                source = handle.read()
            try:
                tree = ast.parse(source, filename=path)
            except SyntaxError as error:
                raise SystemExit(f"cannot parse {path}: {error}") from None
            module_id = _module_id(path, package)
            symbols = _public_symbols(tree)
            nodes.append({
                "id": module_id,
                "type": "module",
                "label": module_id.rsplit(".", 1)[-1],
                "data": {
                    "path": os.path.relpath(path, ROOT).replace(os.sep, "/"),
                    "summary": _summary(tree),
                    "lines": source.count(b"\n") + (0 if source.endswith(b"\n") else 1),
                    "symbols": symbols,
                },
            })
            for target in sorted(_internal_imports(tree, module_id)):
                if (module_id, target) in edge_ids:
                    continue
                edge_ids.add((module_id, target))
                edges.append({"id": f"{module_id}->{target}", "source": module_id,
                              "target": target, "label": "imports", "type": "import"})
    nodes.sort(key=lambda item: item["id"])
    edges.sort(key=lambda item: item["id"])
    known = {node["id"] for node in nodes}
    # An import of a submodule that is not a file of its own still points at a real prefix.
    edges = [edge for edge in edges if edge["target"] in known or any(
        node["id"].startswith(edge["target"] + ".") for node in nodes)]
    payload = {
        "kind": "source-engine-map",
        "package": PACKAGE_NAME,
        "moduleCount": len(nodes),
        "symbolCount": sum(len(node["data"]["symbols"]) for node in nodes),
        "nodes": nodes,
        "edges": edges,
    }
    payload["digest"] = "sha256:" + hashlib.sha256(
        json.dumps({"nodes": nodes, "edges": edges}, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return payload


def _revision() -> str:
    try:
        result = subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return result.stdout.strip() if result.returncode == 0 else "unknown"


def compose(document: dict, engine_map: dict, *, date: str | None = None) -> dict:
    """Return the reference with the generated block replaced; curated data is untouched."""
    data = dict(document.get("data") or {})
    for key in ("graph", "engineMap"):
        data.pop(key, None)
    data["engineMap"] = engine_map
    updated = dict(document)
    updated["data"] = data
    updated["generated"] = {
        "tool": TOOL,
        "version": VERSION,
        "digest": engine_map["digest"],
        "moduleCount": engine_map["moduleCount"],
        "symbolCount": engine_map["symbolCount"],
        "date": date or document.get("generated", {}).get("date") or "",
        "revision": _revision(),
        "curated": list(CURATED),
        "note": "engineMap, counts and digest are generated from source-lab/engine/source_lab; "
                "stages, requests, signatures, risk rules and flow steps are curated prose.",
    }
    return updated


def _read() -> dict:
    with open(REFERENCE, encoding="utf-8") as handle:
        return json.load(handle)


def _write(document: dict) -> None:
    text = json.dumps(document, indent=2, ensure_ascii=False) + "\n"
    with open(REFERENCE, "w", encoding="utf-8") as handle:
        handle.write(text)


def check() -> int:
    current = _read()
    expected = compose(current, build_engine_map(), date=current.get("generated", {}).get("date") or "")
    problems = []
    if current.get("generated", {}).get("digest") != expected["generated"]["digest"]:
        problems.append("digest differs")
    if (current.get("data") or {}).get("engineMap") != expected["data"]["engineMap"]:
        problems.append("engineMap differs")
    for key in CURATED:
        if (current.get("data") or {}).get(key) != (expected.get("data") or {}).get(key):
            problems.append(f"curated block {key} changed unexpectedly")
    if problems:
        print("source reference is stale: " + ", ".join(problems), file=sys.stderr)
        print("run: python3 source-lab/scripts/build_reference_data.py --write", file=sys.stderr)
        return 1
    print(f"source reference is current: {current['generated']['moduleCount']} modules, "
          f"{current['generated']['symbolCount']} symbols, {current['generated']['digest'][:19]}…")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true", help="regenerate the reference in place")
    group.add_argument("--check", action="store_true", help="exit 1 when the generated block is stale")
    args = parser.parse_args(argv)
    if args.check:
        return check()
    document = _read()
    import datetime
    date = datetime.date.today().isoformat()
    _write(compose(document, build_engine_map(), date=date))
    print(f"wrote {REFERENCE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
