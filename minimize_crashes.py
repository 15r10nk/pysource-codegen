"""Replay saved compiler crashes and minimize one input per observed failure."""

from __future__ import annotations

import argparse
import ast
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

from pysource_minimize import CouldNotMinimize, minimize
from pysource_minimize._minimize import minimize_ast

from tests._compiler import (
    AST_PREFIX,
    AST_SUFFIX,
    Failure,
    ast_reproducer,
    compile_failure,
    crash_directory,
    save_crash,
)


def _decode(node: ast.expr) -> Any:
    """Read the subset of ast.dump used by ast_reproducer without executing it."""
    if isinstance(node, ast.List):
        return [_decode(item) for item in node.elts]
    if isinstance(node, ast.Name) and node.id in ("inf", "nan", "Ellipsis"):
        return {"inf": math.inf, "nan": math.nan, "Ellipsis": ...}[node.id]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -_decode(node.operand)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        cls = getattr(ast, node.func.id, None)
        if isinstance(cls, type) and issubclass(cls, ast.AST) and not node.args:
            # ast.dump omits optional fields. CPython 3.15 deepcopy needs
            # them explicitly when a required field follows (AnnAssign.simple).
            fields: dict[str, Any] = {
                name: None for name in cls._fields if getattr(cls, name, ...) is None
            }
            for kw in node.keywords:
                if kw.arg is None or kw.arg not in cls._fields + cls._attributes:
                    raise ValueError(f"Unknown field {kw.arg} on {cls.__name__}")
                fields[kw.arg] = _decode(kw.value)
            return cls(**fields)
    return ast.literal_eval(node)


def read_tree(source: str) -> ast.Module:
    expr = source[len(AST_PREFIX) : -len(AST_SUFFIX)]
    tree = _decode(ast.parse(expr, mode="eval").body)
    if not isinstance(tree, ast.Module):
        raise ValueError("Expected an AST module")
    return tree


def signature(failure: Failure | None) -> Failure | None:
    if failure is None or not failure.crash:
        return failure
    # PyPy includes object addresses. CPython prints the symbol table
    # unit's address as a signed decimal before its symbol dump.
    error = re.sub(r"object at 0x[0-9a-f]+", "object", failure.error)
    error = re.sub(r" \(-?\d+\); symbols:", "; symbols:", error)
    return Failure(failure.phase, error, True, failure.diagnostics)


def replay(source: str) -> Failure | None:
    if source.startswith(AST_PREFIX) and source.endswith(AST_SUFFIX):
        return signature(compile_failure("", read_tree(source)))
    return signature(
        compile_failure(source, parse_only=True) or compile_failure(source)
    )


def shrink(source: str, failure: Failure) -> str:
    if failure.phase == "ast":
        tree = minimize_ast(
            read_tree(source),
            lambda t: isinstance(t, ast.Module)
            and signature(compile_failure("", t)) == failure,
        )
        assert isinstance(tree, ast.Module)
        return ast_reproducer(tree)
    if failure.phase == "parse":
        # Parsing in the minimizer itself would crash. Delete chunks of text
        # and test each candidate exclusively in the isolated worker.
        size = len(source) // 2
        while size:
            start = 0
            while start < len(source):
                candidate = source[:start] + source[start + size :]
                if signature(compile_failure(candidate, parse_only=True)) == failure:
                    source = candidate
                else:
                    start += size
            size //= 2
        return source
    return minimize(source, lambda s: replay(s) == failure, compilable=False)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", nargs="?", type=Path, default=crash_directory())
    directory: Path = parser.parse_args().directory
    files = sorted(directory.glob("*.py"), key=lambda p: (p.stat().st_size, p.name))
    if not files:
        print(f"No crashes in {directory}")
        return
    output = directory / "minimized" / crash_directory().name
    output.mkdir(parents=True, exist_ok=True)
    groups: dict[Failure, list[Path]] = {}
    skipped = {}
    for path in files:
        try:
            failure = replay(path.read_text(encoding="utf-8"))
        except (ValueError, SyntaxError, TypeError) as error:
            skipped[path.name] = str(error)
            continue
        if failure is None or not failure.crash:
            skipped[path.name] = failure.error if failure else "no crash"
        else:
            groups.setdefault(failure, []).append(path)

    results = []
    for failure, paths in groups.items():
        # A shared signal is not proof of a shared cause. Keep every original.
        original = paths[0].read_text(encoding="utf-8")
        try:
            sample = shrink(original, failure)
        except (CouldNotMinimize, TypeError, ValueError, RecursionError) as error:
            print(f"{paths[0].name}: {error}")
            sample = original
        if len(sample) > len(original) or replay(sample) != failure:
            sample = original
            if replay(sample) != failure:
                skipped.update((p.name, "unstable failure") for p in paths)
                continue
        path = save_crash(sample, output)
        print(f"{len(paths)} x {failure.phase} {failure.error} -> {path.name}")
        results.append(
            {
                "phase": failure.phase,
                "error": failure.error,
                "sample": path.name,
                "originals": [p.name for p in paths],
                "first_input_stderr": failure.diagnostics,
            }
        )

    report = dict(python=sys.version, groups=results, skipped=skipped)
    index = output / "index.json"
    index.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(
        f"{len(files)} inputs, {len(results)} groups, {len(skipped)} skipped. {index}"
    )


if __name__ == "__main__":
    main()
