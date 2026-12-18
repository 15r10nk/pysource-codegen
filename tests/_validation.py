from __future__ import annotations

import ast
import sys
import warnings
from typing import Callable, TypeVar

from pysource_codegen._utils import equal_ast
from pysource_codegen._utils import unparse

from ._compiler import _compile_python, parse_source, ParserCrash


_Node = TypeVar("_Node", bound=ast.AST)


def _copy_tree(node: _Node) -> _Node:
    """Copy AST fields and lists, sharing immutable leaves and source locations."""
    # Bypass constructors. Some 3.15 releases cannot reconstruct a
    # keyword with an implicit arg=None via deepcopy or pickle.
    result = type(node).__new__(type(node))
    vars(result).update(vars(node))
    for field, value in ast.iter_fields(node):
        if isinstance(value, ast.AST):
            value = _copy_tree(value)
        elif isinstance(value, list):
            value = [_copy_tree(x) if isinstance(x, ast.AST) else x for x in value]
        setattr(result, field, value)
    return result


def _normalize_roundtrip(tree: ast.Module) -> None:
    """Normalize type ignores and template text in place."""
    tree.type_ignores = []
    if sys.version_info >= (3, 14):
        _normalize_template_text(tree)


def _normalize_template_text(node: ast.AST) -> None:
    # Render nested expressions only after canonicalizing their own text.
    for child in ast.iter_child_nodes(node):
        _normalize_template_text(child)
    if sys.version_info >= (3, 14) and isinstance(node, ast.Interpolation):
        field = ast.Interpolation(
            value=node.value,
            # None requests fresh expression text, despite the str-only stub.
            str=None,  # type: ignore[arg-type]
            conversion=-1,
            format_spec=None,
        )
        # Early 3.14 parsers trim trailing interpolation whitespace.
        # Derive canonical text using this interpreter's template parser.
        source = unparse(ast.TemplateStr(values=[field]))
        template = ast.parse(source, mode="eval").body
        assert isinstance(template, ast.TemplateStr)
        interpolation = template.values[0]
        assert isinstance(interpolation, ast.Interpolation)
        node.str = interpolation.str


def _roundtrips(
    tree: ast.Module, source: str, add_detail: Callable[..., None]
) -> bool:
    # Parse the original source first so stale template text cannot hide
    # a changed expression, conversion or format specifier.
    parsed = parse_source(source)
    needs_normalization = bool(tree.type_ignores) or (
        sys.version_info >= (3, 14)
        and any(isinstance(node, ast.Interpolation) for node in ast.walk(tree))
    )
    if not needs_normalization:
        return equal_ast(parsed, tree, add_detail)

    normalized = _copy_tree(tree)
    _normalize_roundtrip(normalized)
    _normalize_roundtrip(parsed)
    if not equal_ast(parsed, normalized, add_detail):
        return False
    # Check the canonical text too. Some parsers corrupt Interpolation.str.
    return equal_ast(ast.parse(unparse(normalized)), normalized, add_detail)


def _valid_nodes(tree: ast.Module, add_detail: Callable[..., None]) -> bool | None:
    pending: list[ast.AST] = [tree]
    while pending:
        node = pending.pop()
        if isinstance(node, ast.BoolOp) and len(node.values) < 2:
            return False
        if (
            sys.version_info >= (3, 14)
            and isinstance(node, ast.AnnAssign)
            and not node.simple
        ):
            # CPython can omit validation of an unevaluated annotation.
            # Check the same annotation in an evaluated position too.
            annotation = ast.Module(
                body=[
                    ast.AnnAssign(
                        target=ast.Name(id="a", ctx=ast.Store()),
                        annotation=_copy_tree(node.annotation),
                        value=ast.Constant(value=None),
                        simple=1,
                    )
                ],
                type_ignores=[],
            )
            valid = is_valid_python(annotation, add_detail)
            if valid is None:
                return None
            if not valid:
                add_detail("cannot compile annotation", node.annotation)
                return False
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FormattedValue) and not isinstance(
                node, ast.JoinedStr
            ):
                return False
            pending.append(child)
    return True


def is_valid_python(
    tree: ast.Module,
    add_detail: Callable[..., None] = lambda *items: None,
) -> bool | None:
    """Compile AST and source, and require a normalized AST round-trip.

    This predicate is shared by both sample kinds and both fuzzing paths.
    None means a compiler crash was saved and the sample must be skipped.
    """
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            # Parse before compiling raw ASTs: malformed trees can crash older
            # CPython compilers instead of raising a Python exception.
            source = unparse(tree)
            if not _roundtrips(tree, source, add_detail):
                return False
    except ParserCrash as error:
        add_detail("Parser crash:", error)
        return None
    except Exception as error:
        add_detail(type(error).__name__ + ":", error)
        return False

    valid = _valid_nodes(tree, add_detail)
    if not valid:
        return valid
    return _compile_python(source, tree, add_detail)
