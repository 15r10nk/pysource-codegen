from __future__ import annotations

import ast
import sys
from collections.abc import Callable, Sequence

from ._generator import DeferredScope, Invalid
from ._scopes import CompilerOrderVisitor, defaults, mangle_walrus
from ._utils import arguments
from ._values import available_identifiers


class ScopeDeclarations(CompilerOrderVisitor, ast.NodeTransformer):
    """Resolve declarations in the compiler order of one lexical scope."""

    def __init__(
        self,
        *,
        parameters: set[str],
        scope: DeferredScope,
        type_parameters: frozenset[str],
        is_module_scope: bool,
        separate_annotations: bool,
        choose_names: Callable[[Sequence[str]], list[str]],
    ) -> None:
        self.locals = set(parameters)
        self.used_names = set(parameters)
        self.used_nonlocals: set[str] = set()
        self.used_globals: set[str] = set()
        self.scope = scope
        self.type_parameters = type_parameters
        self.annotated_names = set() if is_module_scope else scope.annotated_names
        self.is_module_scope = is_module_scope
        self.separate_annotations = separate_annotations
        self.choose_names = choose_names

    def name_assigned(self, name: str) -> None:
        name = self.scope.mangle(name)
        self.locals.add(name)
        self.used_names.add(name)

    def visit_Name(self, node: ast.Name) -> ast.AST | list[ast.AST] | None:
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.name_assigned(node.id)
        elif node.id != "__debug__":
            # Python folds __debug__ loads before collecting symbol uses.
            self.used_names.add(self.scope.mangle(node.id))
        return node

    def search_walrus(self, node: ast.AST) -> None:
        # Comprehension walruses mark module names global, without
        # preventing a subsequent global declaration there.
        if self.is_module_scope:
            return
        _WalrusBindings(self).visit(node)

    def visit_comprehension_body(self, node):
        self.search_walrus(node)
        return node

    def visit_Nonlocal(self, node: ast.Nonlocal) -> ast.stmt:
        forbidden = self.used_names, self.used_globals, self.type_parameters
        if not hasattr(node, "names"):
            allowed = self.scope.visible.difference(*forbidden, self.annotated_names)
            if not allowed:
                # The statement is still pending. Complete the slot as Pass.
                return ast.Pass()
            node.names = self.choose_names(sorted(allowed))
        symbols = {self.scope.mangle(name) for name in node.names}
        if (
            not symbols
            or not self.scope.visible.issuperset(symbols)
            or any(not names.isdisjoint(symbols) for names in forbidden)
        ):
            raise Invalid("Invalid nonlocal binding")
        self.used_nonlocals.update(symbols)
        return node

    def visit_Global(self, node: ast.Global) -> ast.stmt:
        forbidden = self.used_names, self.used_nonlocals
        if not hasattr(node, "names"):
            excluded = self.annotated_names.union(*forbidden)
            node.names = self.choose_names(available_identifiers(excluded))
        symbols = {self.scope.mangle(name) for name in node.names}
        if not symbols or any(not names.isdisjoint(symbols) for names in forbidden):
            raise Invalid("Invalid global declaration")
        self.used_globals.update(symbols)
        return node

    def visit_Import(self, node: ast.Import | ast.ImportFrom) -> ast.stmt:
        for alias in node.names:
            if alias.name != "*":
                # DEF_IMPORT provides a binding for nested functions, but does
                # not count as a prior use or assignment for global/nonlocal.
                name = alias.asname or alias.name.split(".", 1)[0]
                self.locals.add(self.scope.mangle(name))
        return node

    visit_ImportFrom = visit_Import

    def visit_annotation(self, annotation: ast.expr | None) -> None:
        if annotation is None:
            return
        if self.separate_annotations:
            # Lazy annotations can still contribute escaping walrus bindings.
            self.search_walrus(annotation)
        else:
            self.visit(annotation)

    def visit_AnnAssign(
        self, node: ast.AnnAssign
    ) -> ast.AST | list[ast.AST] | None:
        if (
            not self.is_module_scope
            and node.simple
            and isinstance(node.target, ast.Name)
        ):
            name = self.scope.mangle(node.target.id)
            if name in self.used_globals or name in self.used_nonlocals:
                raise Invalid("Cannot annotate a global or nonlocal binding")
        # A parenthesized name with no value is not a binding.
        if node.simple or node.value is not None or not isinstance(node.target, ast.Name):
            self.visit(node.target)
        self.visit_annotation(node.annotation)
        if node.value is not None:
            self.visit(node.value)
        return node

    def visit_FunctionDef(
        self, node: ast.FunctionDef | ast.AsyncFunctionDef
    ) -> ast.AST | list[ast.AST] | None:
        self.name_assigned(node.name)
        for value in defaults(node.args):
            self.visit(value)
        for decorator in node.decorator_list:
            self.visit(decorator)
        # Generic signatures use their type parameter scope for annotations.
        # Defaults and decorators still use names in the enclosing scope.
        if not getattr(node, "type_params", ()):
            self.visit_annotation(node.returns)
            for arg in arguments(node):
                self.visit_annotation(arg.annotation)
        return node

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(
        self, node: ast.ClassDef
    ) -> ast.AST | list[ast.AST] | None:
        if not getattr(node, "type_params", ()):
            for keyword in node.keywords:
                self.visit(keyword.value)
            for base in node.bases:
                self.visit(base)
        for decorator in node.decorator_list:
            self.visit(decorator)
        self.name_assigned(node.name)
        return node

    if sys.version_info >= (3, 12):

        def visit_TypeAlias(  # type: ignore[name-defined]
            self, node: ast.TypeAlias
        ) -> ast.AST | list[ast.AST] | None:
            self.visit(node.name)
            return node

    if sys.version_info >= (3, 10):

        def visit_MatchAs(self, node: ast.MatchAs | ast.MatchStar) -> ast.AST:
            if isinstance(node, ast.MatchAs) and node.pattern is not None:
                self.visit(node.pattern)
            if node.name is not None:
                self.name_assigned(node.name)
            return node

        visit_MatchStar = visit_MatchAs

        def visit_MatchMapping(
            self, node: ast.MatchMapping
        ) -> ast.AST | list[ast.AST] | None:
            if node.rest is not None:
                self.name_assigned(node.rest)
            return self.generic_visit(node)

    def visit_ExceptHandler(
        self, handler: ast.ExceptHandler
    ) -> ast.AST | list[ast.AST] | None:
        if handler.name:
            self.name_assigned(handler.name)
        return self.generic_visit(handler)

    if sys.version_info < (3, 13):

        def visit_Try(self, node: ast.AST) -> ast.AST:
            # CPython visited else before handlers until 3.13 (gh-111123).
            for attr in ("body", "orelse", "handlers", "finalbody"):
                statements = getattr(node, attr)
                for index, statement in enumerate(statements):
                    statements[index] = self.visit(statement)
            return node

        visit_TryStar = visit_Try


class _WalrusBindings(CompilerOrderVisitor):
    """Visit assignments escaping comprehensions into the enclosing scope."""

    def __init__(self, declarations: ScopeDeclarations) -> None:
        self.declarations = declarations
        self.loops: list[list[ast.comprehension]] = []

    def visit_comprehension_body(self, node):
        self.loops.append(node.generators)
        super().visit_comprehension_body(node)
        self.loops.pop()

    def visit_NamedExpr(self, node: ast.NamedExpr):
        target = node.target
        if not mangle_walrus and isinstance(target, ast.Name):
            # A missed global lookup requests a nonlocal binding. An outer
            # comprehension can supply it, even in a later for-clause.
            symbol = self.declarations.scope.mangle(target.id)
            if (
                symbol != target.id
                and symbol in self.declarations.used_globals
                and not any(
                    self._binds(loop.target, symbol)
                    for loops in self.loops[:-1]
                    for loop in loops
                )
            ):
                raise Invalid("No nonlocal binding for private global walrus")
        if target is not None:
            self.declarations.visit(target)
        return self.generic_visit(node)

    def _binds(self, target: ast.expr, symbol: str) -> bool:
        if isinstance(target, ast.Name):
            return self.declarations.scope.mangle(target.id) == symbol
        if isinstance(target, ast.Starred):
            return self._binds(target.value, symbol)
        if isinstance(target, (ast.List, ast.Tuple)):
            return any(self._binds(item, symbol) for item in target.elts)
        return False
