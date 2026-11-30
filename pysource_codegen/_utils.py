from __future__ import annotations

import ast
import sys
import typing

__all__ = [
    "ast_dump",
    "ast_literal",
    "arguments",
    "walk_until",
    "walk_childs_first",
    "walk_function_nodes",
    "equal_ast",
    "interpolation_text_matches",
    "only_firstone",
    "unique_by",
    "unparse",
]
from typing import Callable, Hashable, Iterator, List, TypeVar, Union, Any

# Recursive value type used in AST comparisons: can be an AST node, a list of
# values, or a primitive leaf value. We use a forward reference for the list
# element type so the alias can be recursive.
Value = Union[ast.AST, List["Value"], str, int, float, bytes, bool, None]

# Prefer the sibling checkout used for local development.
# It provides better fidelity for round-tripping certain AST constructs than ast.unparse().
unparse: Callable[[ast.AST], str]
try:
    from ast_decompiler import decompile as unparse
except ImportError:
    unparse = ast.unparse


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
    return (
        equal_ast(parsed.value, node.value)
        and parsed.conversion == node.conversion
        and equal_ast(parsed.format_spec, node.format_spec)
    )


def ast_dump(node: ast.AST | list[ast.AST]) -> str:
    if isinstance(node, list):
        return "[" + ",\n".join(f"{i}: {ast_dump(e)}" for i, e in enumerate(node)) + "]"

    if not isinstance(node, ast.AST):
        return repr(node)

    if sys.version_info >= (3, 9):
        return ast.dump(node, indent=2)
    return ast.dump(node)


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
) -> list[ast.arg]:
    args = node.args
    lst: list[ast.arg | None] = [
        *args.args,
        args.vararg,
        *args.kwonlyargs,
        args.kwarg,
    ]

    lst += args.posonlyargs

    return [arg for arg in lst if arg is not None]


def walk_until(
    node: ast.AST | list[Any], stop: type | tuple[type, ...]
) -> Iterator[ast.AST | list[Any]]:
    if isinstance(node, stop):
        return
    yield node
    if isinstance(node, list):
        for e in node:
            yield from walk_until(e, stop)
        return
    for child in ast.iter_child_nodes(node):
        yield from walk_until(child, stop)


def walk_childs_first(node: ast.AST) -> Iterator[ast.AST]:
    for e in ast.iter_child_nodes(node):
        yield from walk_childs_first(e)
        yield e


def walk_function_nodes(node: ast.AST | list[Any]) -> Iterator[ast.AST | list[Any]]:
    if isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef, ast.Lambda)):
        for argument in arguments(node):
            if argument.annotation:
                yield from walk_function_nodes(argument.annotation)
        for default in [*node.args.kw_defaults, *node.args.defaults]:
            if default is not None:
                yield from walk_function_nodes(default)

        if isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)):
            for decorator in node.decorator_list:
                yield from walk_function_nodes(decorator)

            if node.returns is not None:
                yield from walk_function_nodes(node.returns)

        return
    yield node
    if isinstance(node, list):
        for e in node:
            yield from walk_function_nodes(e)
        return
    for child in ast.iter_child_nodes(node):
        yield from walk_function_nodes(child)


def equal_ast(
    lhs: Value,
    rhs: Value,
    print: Callable[..., None] = lambda *args: None,
    t: str = "root",
) -> bool:

    def dbg():
        print(f"{t}: {ast_dump(lhs)} != {ast_dump(rhs)}")

    if type(lhs) is not type(rhs):
        dbg()
        return False

    elif isinstance(lhs, list):
        assert isinstance(rhs, list)
        if len(lhs) != len(rhs):
            dbg()
            return False

        return all(
            equal_ast(l_item, r_item, print, t + f"[{i}]")
            for i, (l_item, r_item) in enumerate(zip(lhs, rhs))
        )

    elif isinstance(lhs, ast.AST):
        return all(
            equal_ast(getattr(lhs, field), getattr(rhs, field), print, t + f".{field}")
            for field in lhs._fields
        )
    else:
        if lhs != rhs:
            dbg()
        return lhs == rhs


T = TypeVar("T")


def only_firstone(lst: list[T], condition: Callable[[T], bool]) -> None:
    found = False
    for i, e in reversed(list(enumerate(lst))):
        if condition(e):
            if found:
                del lst[i]
            found = True


def unique_by(lst: list[T], key: Callable[[T], Hashable]) -> list[T]:
    return list({key(e): e for e in lst}.values())
    # Added return type for clarity
