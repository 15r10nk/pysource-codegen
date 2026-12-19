from __future__ import annotations

from pysource_codegen._checker import AstChecker

__all__ = [
    "StdGenerator",
    "ast_dump",
    "unparse",
    "is_valid_ast",
    "check",
    "generate_ast",
    "generate",
]

import ast
import warnings
from typing import Callable

from ._codegen_rules import StdGenerator
from ._utils import ast_dump
from ._utils import unparse


def is_valid_ast(
    tree: ast.AST, print: Callable[..., None] = lambda *args: None
) -> bool:

    return AstChecker().check(tree, print)


def check(tree: ast.AST) -> None:
    for node in ast.walk(tree):
        if isinstance(node, ast.arguments):
            assert len(node.posonlyargs) + len(node.args) >= len(
                node.defaults
            ), ast_dump(node)
            assert len(node.kwonlyargs) == len(node.kw_defaults)


def generate_ast(
    seed: int,
    *,
    node_limit: int = 10000000,
    depth_limit: int = 8,
    root_node: str = "Module",
    generator_type: type[StdGenerator] = StdGenerator,
) -> ast.AST:
    return _generate_ast(
        seed, node_limit, depth_limit, root_node, generator_type, locations=True
    )


def _generate_ast(
    seed: int,
    node_limit: int,
    depth_limit: int,
    root_node: str,
    generator_type: type[StdGenerator],
    *,
    locations: bool = False,
) -> ast.AST:
    generator = generator_type(seed, depth_limit=depth_limit, node_limit=node_limit)

    generator.locations = locations and generator_type is StdGenerator
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        tree = generator.generate(root_node)
        if generator_type is not StdGenerator:
            # The standard generator enforces argument lengths while building
            # the tree. Custom generators can override those rules.
            check(tree)
            return ast.fix_missing_locations(tree)

    return tree


def generate(
    seed: int,
    *,
    node_limit: int = 10000000,
    depth_limit: int = 8,
    root_node: str = "Module",
) -> str:
    tree = _generate_ast(seed, node_limit, depth_limit, root_node, StdGenerator)
    return unparse(tree)
