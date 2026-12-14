from __future__ import annotations

import ast
import sys
from collections.abc import Callable, Sequence

from ._generator import Invalid
from ._scopes import CompilerOrderTransformer, defaults, visit_walrus_bindings
from ._utils import arguments


class ScopeDeclarations(CompilerOrderTransformer):
    """Resolve declarations in the compiler order of one lexical scope."""

    def __init__(
        self,
        *,
        parameters: set[str],
        visible: frozenset[str],
        type_parameters: frozenset[str],
        annotated_names: set[str],
        is_module_scope: bool,
        future_annotations: bool,
        choose_names: Callable[[Sequence[str]], list[str]],
    ) -> None:
        self.locals = set(parameters)
        self.used_names = set(parameters)
        self.used_nonlocals: set[str] = set()
        self.used_globals: set[str] = set()
        self.visible = visible
        self.type_parameters = type_parameters
        self.annotated_names = annotated_names
        self.is_module_scope = is_module_scope
        self.future_annotations = future_annotations
        self.choose_names = choose_names

    def name_assigned(self, name: str) -> None:
        self.locals.add(name)
        self.used_names.add(name)

    def visit_Name(self, node: ast.Name) -> ast.AST | list[ast.AST] | None:
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.name_assigned(node.id)
        else:
            self.used_names.add(node.id)
        return node

    if sys.version_info >= (3, 10):

        def visit_MatchAs(
            self, node: ast.MatchAs
        ) -> ast.AST | list[ast.AST] | None:
            if node.pattern:
                self.visit(node.pattern)
            if node.name is not None:
                self.name_assigned(node.name)
            return node

    def search_walrus(self, node: ast.AST) -> None:
        # Comprehension walruses mark module names global, without
        # preventing a subsequent global declaration there.
        if self.is_module_scope:
            return
        visit_walrus_bindings(node, self.visit)

    def visit_comprehension_body(self, node):
        self.search_walrus(node)
        return node

    def visit_lambda_body(self, node: ast.Lambda):
        return node

    def visit_Nonlocal(self, node: ast.Nonlocal) -> ast.stmt:
        allowed = self.visible.difference(
            self.used_names, self.used_globals, self.type_parameters
        )
        if not hasattr(node, "names"):
            allowed -= self.annotated_names
            if not allowed:
                # The statement is still pending. Complete the slot as Pass.
                return ast.Pass()
            node.names = self.choose_names(sorted(allowed))
        if not node.names or any(name not in allowed for name in node.names):
            raise Invalid("Invalid nonlocal binding")
        self.used_nonlocals.update(node.names)
        return node

    def visit_Global(self, node: ast.Global) -> ast.stmt:
        forbidden = self.used_names | self.used_nonlocals
        if not hasattr(node, "names"):
            forbidden |= self.annotated_names
            candidates = [f"name_{i}" for i in range(len(forbidden) + 6)]
            node.names = self.choose_names(
                [name for name in candidates if name not in forbidden]
            )
        if not node.names or any(name in forbidden for name in node.names):
            raise Invalid("Invalid global declaration")
        self.used_globals.update(node.names)
        return node

    def visit_Import(self, node: ast.Import | ast.ImportFrom) -> ast.stmt:
        for alias in node.names:
            if alias.name != "*":
                self.name_assigned(alias.asname or alias.name.split(".", 1)[0])
        return node

    visit_ImportFrom = visit_Import

    def visit_AnnAssign(
        self, node: ast.AnnAssign
    ) -> ast.AST | list[ast.AST] | None:
        if (
            not self.is_module_scope
            and node.simple
            and isinstance(node.target, ast.Name)
            and (
                node.target.id in self.used_globals
                or node.target.id in self.used_nonlocals
            )
        ):
            raise Invalid("Cannot annotate a global or nonlocal binding")
        # A parenthesized name with no value is not a binding.
        if node.simple or node.value is not None or not isinstance(node.target, ast.Name):
            self.visit(node.target)
        if sys.version_info >= (3, 14) or self.future_annotations:
            # Lazy annotations can still contribute escaping walrus bindings.
            self.search_walrus(node.annotation)
        else:
            self.visit(node.annotation)
        if node.value is not None:
            self.visit(node.value)
        return node

    def visit_FunctionDef(
        self, node: ast.FunctionDef | ast.AsyncFunctionDef
    ) -> ast.AST | list[ast.AST] | None:
        if node.name is not None:
            self.name_assigned(node.name)

        all_nodes: list[ast.expr | None] = [
            *defaults(node.args),
            *node.decorator_list,
        ]
        annotations = [
            node.returns,
            *[arg.annotation for arg in arguments(node)],
        ]
        if sys.version_info >= (3, 14) or self.future_annotations:
            # Ignore lazy annotation reads, but mirror CPython's
            # escaping comprehension-walrus bindings.
            for annotation in annotations:
                if annotation is not None:
                    self.search_walrus(annotation)
        else:
            all_nodes.extend(annotations)

        for default in all_nodes:
            if default is not None:
                self.visit(default)

        return node

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(
        self, node: ast.ClassDef
    ) -> ast.AST | list[ast.AST] | None:
        for expr in [
            *[k.value for k in node.keywords],
            *node.bases,
            *node.decorator_list,
        ]:
            if expr is not None:
                self.visit(expr)

        self.name_assigned(node.name)

        return node

    if sys.version_info >= (3, 12):

        def visit_TypeAlias(  # type: ignore[name-defined]
            self, node: ast.TypeAlias
        ) -> ast.AST | list[ast.AST] | None:
            self.visit(node.name)
            return node

    # pattern matching
    if sys.version_info >= (3, 10):

        def visit_MatchMapping(
            self, node: ast.MatchMapping
        ) -> ast.AST | list[ast.AST] | None:
            if node.rest is not None:
                self.name_assigned(node.rest)
            return self.generic_visit(node)

    if sys.version_info >= (3, 10):

        def visit_MatchStar(self, node: ast.MatchStar):
            if node.name:
                self.name_assigned(node.name)
            return self.generic_visit(node)

    def visit_ExceptHandler(
        self, handler: ast.ExceptHandler
    ) -> ast.AST | list[ast.AST] | None:
        if handler.name:
            self.name_assigned(handler.name)
        return self.generic_visit(handler)

    if sys.version_info < (3, 13):

        try_attrs = ("body", "orelse", "handlers", "finalbody")

        def visit_Try(self, node: ast.Try) -> ast.AST | list[ast.AST] | None:
            # work around for https://github.com/python/cpython/issues/111123
            self.visit_try_fields(node)
            return node

        def visit_try_fields(self, node: ast.AST) -> None:
            for attr in self.try_attrs:
                statements = getattr(node, attr)
                statements[:] = [self.visit(stmt) for stmt in statements]

        if sys.version_info >= (3, 11):

            def visit_TryStar(
                self, node: ast.TryStar
            ) -> ast.AST | list[ast.AST] | None:
                self.visit_try_fields(node)
                return node
