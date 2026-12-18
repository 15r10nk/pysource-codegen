from __future__ import annotations

import ast
import sys
import typing
from typing import Callable, Iterator, List, Union

from ast_decompiler import decompile as unparse

from .types import ConstantValue

__all__ = [
    "ast_dump",
    "ast_literal",
    "arguments",
    "equal_ast",
    "copy_interpolation_text",
    "interpolation_text_matches",
    "unparse",
]

# Recursive value type used in AST comparisons: can be an AST node, a list of
# values, or a primitive leaf value. We use a forward reference for the list
# element type so the alias can be recursive.
Value = Union[ast.AST, List["Value"], ConstantValue]


def interpolation_text_matches(node: ast.AST) -> bool:
    """Check stored expression text in its actual template-string grammar."""
    if sys.version_info < (3, 14):
        return False
    if not isinstance(node, ast.Interpolation) or not isinstance(node.str, str):
        return False
    try:
        template = ast.parse(unparse(ast.TemplateStr(values=[node])), mode="eval").body
    except (SyntaxError, TypeError, ValueError):
        return False
    if (
        not isinstance(template, ast.TemplateStr)
        or len(template.values) != 1
        or not isinstance(template.values[0], ast.Interpolation)
    ):
        return False
    parsed = template.values[0]
    copy_interpolation_text(parsed, node)
    return equal_ast(parsed, node)


def copy_interpolation_text(parsed: ast.AST, original: ast.AST) -> list[ast.AST]:
    """Align spelling only, leaving expression structure for equal_ast to check."""
    fields: list[ast.AST] = []
    if sys.version_info >= (3, 14):
        for actual, expected in zip(ast.walk(parsed), ast.walk(original)):
            if isinstance(actual, ast.Interpolation) and isinstance(expected, ast.Interpolation):
                actual.str = expected.str
                fields.append(actual)
    return fields


def ast_dump(node: object) -> str:
    if isinstance(node, list):
        return "[" + ",\n".join(f"{i}: {ast_dump(e)}" for i, e in enumerate(node)) + "]"

    if not isinstance(node, ast.AST):
        return repr(node)

    return ast.dump(node, indent=2)


_MISSING = object()


def _field_is_optional(node: ast.AST, field: str) -> bool:
    field_types = getattr(type(node), "_field_types", {})
    field_type = field_types.get(field)
    return type(None) in typing.get_args(field_type)


def ast_literal(value: object, indent: int = 0) -> str:
    prefix = "  " * indent
    next_prefix = "  " * (indent + 1)

    if isinstance(value, list):
        if not value:
            return "[]"
        items = ",\n".join(
            next_prefix + ast_literal(item, indent + 1) for item in value
        )
        return f"[\n{items}\n{prefix}]"

    if not isinstance(value, ast.AST):
        return repr(value)

    fields = []
    for field in value._fields:
        field_value = getattr(value, field, _MISSING)
        if field_value is _MISSING:
            if _field_is_optional(value, field):
                field_value = None
            else:
                continue
        fields.append((field, field_value))

    if not fields:
        return f"{type(value).__name__}()"

    rendered = ",\n".join(
        f"{next_prefix}{field}={ast_literal(field_value, indent + 1)}"
        for field, field_value in fields
    )
    return f"{type(value).__name__}(\n{rendered}\n{prefix})"


def arguments(
    node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda,
) -> Iterator[ast.arg]:
    args = node.args
    yield from args.args
    if args.vararg is not None:
        yield args.vararg
    yield from args.kwonlyargs
    if args.kwarg is not None:
        yield args.kwarg
    yield from args.posonlyargs


def equal_ast(
    lhs: Value,
    rhs: Value,
    print: Callable[..., None] = lambda *args: None,
    t: str = "root",
) -> bool:
    difference = _ast_difference(lhs, rhs)
    if difference is None:
        return True
    print(t + difference)
    return False


def _ast_difference(lhs: Value, rhs: Value) -> str | None:
    """Build the path on the way back from the first mismatch."""
    if type(lhs) is type(rhs):
        if isinstance(lhs, ast.AST):
            for field in lhs._fields:
                diff = _ast_difference(getattr(lhs, field), getattr(rhs, field))
                if diff is not None:
                    return f".{field}{diff}"
            return None
        if isinstance(lhs, list):
            assert isinstance(rhs, list)
            if len(lhs) == len(rhs):
                for i, (left, right) in enumerate(zip(lhs, rhs)):
                    diff = _ast_difference(left, right)
                    if diff is not None:
                        return f"[{i}]{diff}"
                return None
        elif lhs == rhs:
            return None
    return f": {ast_dump(lhs)} != {ast_dump(rhs)}"
