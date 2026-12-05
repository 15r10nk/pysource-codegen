"""Ordered traversal of expression scopes shared by repairs and scope analysis.

Lambda defaults and a comprehension's first iterable belong to the enclosing
scope. Body hooks make that boundary explicit without duplicating traversal.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from typing import Callable, TYPE_CHECKING

if TYPE_CHECKING:
    from ._generator import NodeRef
    from ._limits import CompilerProfile

COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


def defaults(args: ast.arguments) -> list[ast.expr]:
    return [value for value in [*args.defaults, *args.kw_defaults] if value is not None]


class CompilerOrderTransformer(ast.NodeTransformer):
    def visit_defaults(self, args: ast.arguments) -> None:
        args.defaults = [self.visit(value) for value in args.defaults]
        args.kw_defaults = [
            self.visit(value) if value is not None else None
            for value in args.kw_defaults
        ]

    def visit_Lambda(self, node: ast.Lambda):
        self.visit_defaults(node.args)
        return self.visit_lambda_body(node)

    def visit_lambda_body(self, node: ast.Lambda):
        if node.body is not None:
            node.body = self.visit(node.body)
        return node

    def visit_target(self, node: ast.expr):
        return self.visit(node)

    def visit_comprehension(self, node: ast.comprehension):
        if node.target is not None:
            node.target = self.visit_target(node.target)
        if node.iter is not None:
            node.iter = self.visit(node.iter)
        node.ifs = [self.visit(condition) for condition in node.ifs]
        return node

    def visit_ListComp(self, node):
        if not node.generators:
            return node
        first = node.generators[0]
        if first.iter is not None:
            first.iter = self.visit(first.iter)
        return self.visit_comprehension_body(node)

    visit_SetComp = visit_ListComp
    visit_DictComp = visit_ListComp
    visit_GeneratorExp = visit_ListComp

    def visit_comprehension_body(self, node):
        first = node.generators[0]
        if first.target is not None:
            first.target = self.visit_target(first.target)
        first.ifs = [self.visit(condition) for condition in first.ifs]
        for generator in node.generators[1:]:
            self.visit_comprehension(generator)
        # CPython's symbol table visits a dict comprehension's value before key.
        for attr in ("value", "elt", "key"):
            value = getattr(node, attr, None)
            if value is not None:
                setattr(node, attr, self.visit(value))
        return node


class _ScopeNames(CompilerOrderTransformer):
    def __init__(self) -> None:
        self.names: list[ast.Name] = []

    def visit_Name(self, node: ast.Name):
        self.names.append(node)
        return node

    def visit_lambda_body(self, node: ast.Lambda):
        return node

    def visit_comprehension_body(self, node):
        return node


def scope_names(node: ast.AST | None) -> list[ast.Name]:
    visitor = _ScopeNames()
    if node is not None:
        visitor.visit(node)
    return visitor.names


class _WalrusBindings(CompilerOrderTransformer):
    def __init__(self, visit_binding: Callable[[ast.AST], object]):
        self.visit_binding = visit_binding

    def visit_lambda_body(self, node: ast.Lambda):
        return node

    def visit_NamedExpr(self, node: ast.NamedExpr):
        if node.target is not None:
            self.visit_binding(node.target)
        return self.generic_visit(node)


def visit_walrus_bindings(
    node: ast.AST, visit_binding: Callable[[ast.AST], object]
) -> None:
    _WalrusBindings(visit_binding).visit(node)


@dataclass
class _ComprehensionState:
    bindings: set[str]
    enabled: bool
    target_reads: set[str] = field(default_factory=set)
    assignments: set[str] = field(default_factory=set)
    completed_assignments: set[str] = field(default_factory=set)
    in_target: bool = False


class _WalrusNormalizer(CompilerOrderTransformer):
    def __init__(self, use: Callable[[bool], bool], allow_target_reads: bool):
        self.use = use
        self.allow_target_reads = allow_target_reads
        self.scopes: list[_ComprehensionState] = []
        self.next_name = 0

    def visit_lambda_body(self, node: ast.Lambda):
        enclosing = self.scopes
        self.scopes = []
        try:
            return super().visit_lambda_body(node)
        finally:
            self.scopes = enclosing

    def visit_comprehension_body(self, node):
        bindings = {
            name.id
            for generator in node.generators
            for name in scope_names(generator.target)
            if isinstance(name.ctx, ast.Store)
        }
        state = _ComprehensionState(bindings, self.use(True))
        self.scopes.append(state)
        try:
            return super().visit_comprehension_body(node)
        finally:
            self.scopes.pop()

    def visit_target(self, node: ast.expr):
        state = self.scopes[-1]
        previous = state.in_target
        state.in_target = True
        try:
            return self.visit(node)
        finally:
            state.in_target = previous

    def visit_Name(self, node: ast.Name):
        if not self.scopes or not self.scopes[-1].in_target:
            return node
        state = self.scopes[-1]
        if state.enabled and self.use(node.id in state.assignments):
            # A prior walrus makes even a read in a later target illegal.
            # Repair that read directly instead of rescanning earlier filters.
            while True:
                replacement = f"_target_{self.next_name}"
                self.next_name += 1
                if (
                    replacement not in state.assignments
                    and replacement not in state.bindings
                ):
                    break
            node.id = replacement
        state.target_reads.add(node.id)
        return node

    def visit_NamedExpr(self, node: ast.NamedExpr):
        if not isinstance(node.target, ast.Name):
            return self.generic_visit(node)
        name = node.target.id
        forbidden = any(
            scope.enabled
            and (
                name in scope.bindings
                or (
                    name in scope.target_reads
                    and (
                        not self.allow_target_reads
                        or name in scope.completed_assignments
                    )
                )
            )
            for scope in self.scopes
        )
        if self.use(forbidden):
            return self.visit(node.value) if node.value is not None else None
        state = self.scopes[-1] if self.scopes else None
        if state is not None:
            # Scope extension precedes the value; DEF_LOCAL is added afterwards.
            state.assignments.add(name)
        if node.value is not None:
            node.value = self.visit(node.value)
        if state is not None:
            state.completed_assignments.add(name)
        return node


def fix_comprehensions(
    node: ast.AST, use: Callable[[bool], bool], *, allow_target_reads: bool
) -> ast.AST:
    return _WalrusNormalizer(use, allow_target_reads).visit(node)


def annotation_scope(node: NodeRef, attr: str, profile: CompilerProfile) -> bool:
    name = type(node.node).__name__
    if name == "TypeAlias":
        return attr == "value"
    if name in ("TypeVar", "TypeVarTuple", "ParamSpec"):
        return attr in ("bound", "default_value")
    if profile.lazy_annotations and (name, attr) in (
        ("FunctionDef", "returns"),
        ("AsyncFunctionDef", "returns"),
        ("arg", "annotation"),
        ("AnnAssign", "annotation"),
    ):
        return True
    if name in ("FunctionDef", "AsyncFunctionDef", "ClassDef") and getattr(
        node.node, "type_params", False
    ):
        return attr in ("returns", "bases", "keywords") or (
            attr == "args" and not profile.generic_defaults_in_outer_scope
        )
    return False
