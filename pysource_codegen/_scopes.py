"""Ordered traversal of expression scopes for name resolution and validation.

Lambda defaults and a comprehension's first iterable belong to the enclosing
scope. Visitors enter nested scopes only when their analysis needs them.
"""

from __future__ import annotations

import ast
import sys
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Callable, TYPE_CHECKING

from ._generator import DeferredScope, Invalid
from ._limits import compiler_profile

if TYPE_CHECKING:
    from ._generator import NodeRef
    from ._limits import CompilerProfile

COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


def defaults(args: ast.arguments) -> Iterator[ast.expr]:
    yield from args.defaults
    for value in args.kw_defaults:
        if value is not None:
            yield value


class CompilerOrderVisitor(ast.NodeVisitor):
    @classmethod
    @lru_cache
    def _handler(cls, name: str):
        """Share unbound handlers without retaining a visitor or its tree."""
        return getattr(cls, "visit_" + name, cls.generic_visit)

    def visit(self, node: ast.AST):
        return self._handler(type(node).__name__)(self, node)

    # Name resolution can change identifiers in place, but never replaces
    # expressions. Only statement lists can replace a pending nonlocal.
    def visit_Lambda(self, node: ast.Lambda):
        for value in defaults(node.args):
            self.visit(value)
        # The body belongs to a new scope. Only walrus resolution enters it.
        return node

    def visit_target(self, node: ast.expr):
        return self.visit(node)

    def visit_ListComp(self, node):
        if not node.generators:
            return node
        self.visit(node.generators[0].iter)
        return self.visit_comprehension_body(node)

    visit_SetComp = visit_ListComp
    visit_DictComp = visit_ListComp
    visit_GeneratorExp = visit_ListComp

    def visit_comprehension_body(self, node):
        for index, generator in enumerate(node.generators):
            self.visit_target(generator.target)
            if index:
                self.visit(generator.iter)
            for condition in generator.ifs:
                self.visit(condition)
        # CPython's symbol table visits a dict comprehension's value before key.
        # Unpacking comprehensions can omit the value on Python 3.15.
        for attr in ("value", "elt", "key"):
            value = getattr(node, attr, None)
            if value is not None:
                self.visit(value)
        return node


class _TargetNames(CompilerOrderVisitor):
    """Count names in iteration targets, stopping at nested scopes."""

    def __init__(self, scope: DeferredScope) -> None:
        self.scope = scope
        self.names: Counter[str] = Counter()

    def visit_Name(self, node: ast.Name) -> None:
        self.names[self.scope.mangle(node.id)] += 1

    def visit_comprehension_body(self, node) -> None:
        pass


class _WalrusBindings(CompilerOrderVisitor):
    def __init__(self, visit_binding: Callable[[ast.AST], object]):
        self.visit_binding = visit_binding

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
    remaining_target_names: Counter[str]
    inline: bool
    bindings: set[str] = field(default_factory=set)
    target_reads: set[str] = field(default_factory=set)
    completed_assignments: set[str] = field(default_factory=set)
    in_target: bool = False


# Earlier compilers looked up an assignment expression's original spelling
# against already-mangled iteration names. Later targets always use symbols.
_mangle_walrus = sys.version_info >= (3, 12, 3) or (
    (3, 11, 9) <= sys.version_info < (3, 12)
)


class _WalrusTargets(CompilerOrderVisitor):
    def __init__(
        self,
        scope: DeferredScope,
        choose: Callable[[Callable[[str], bool]], str],
        *,
        replaying: bool,
    ) -> None:
        self.scope = scope
        self.pending: set[ast.Name] = set() if replaying else set(scope.walrus_targets)
        self.choose = choose
        self.scopes: list[_ComprehensionState] = []

    def visit_Lambda(self, node: ast.Lambda):
        super().visit_Lambda(node)
        enclosing = self.scopes
        self.scopes = []
        try:
            self.visit(node.body)
            return node
        finally:
            self.scopes = enclosing

    def visit_comprehension_body(self, node):
        targets = _TargetNames(self.scope)
        for generator in node.generators:
            targets.visit(generator.target)
        state = _ComprehensionState(
            targets.names,
            inline=compiler_profile.inline_comprehensions
            and not isinstance(node, ast.GeneratorExp),
        )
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

    def visit_Name(self, node: ast.Name) -> ast.Name:
        if self.scopes and self.scopes[-1].in_target:
            state = self.scopes[-1]
            name = self.scope.mangle(node.id)
            state.remaining_target_names[name] -= 1
            # Nested comprehensions only see bindings visited so far.
            # Later targets constrain assignments in their own scope.
            if isinstance(node.ctx, ast.Store):
                state.bindings.add(name)
            elif isinstance(node.ctx, ast.Load):
                state.target_reads.add(name)
        return node

    def visit_NamedExpr(self, node: ast.NamedExpr) -> ast.NamedExpr:
        state = self.scopes[-1] if self.scopes else None
        target = node.target
        if not isinstance(target, ast.Name):
            return self.generic_visit(node)

        pending = target in self.pending
        # CPython 3.12–3.15 can lose a closure cell when an inlined
        # assignment shadows a later loop target across another scope.
        # Avoid sampling that collision. It is legal in general, so keep
        # the ordinary binding rules for replay and immediate parents.
        distant = self.scopes[:-2] if pending and state and state.inline else ()

        def allowed(name: str) -> bool:
            symbol = self.scope.mangle(name)
            if _mangle_walrus:
                name = symbol
            for outer in distant:
                if outer.remaining_target_names[name]:
                    return False
            for scope in self.scopes:
                if name in scope.bindings or (
                    name in scope.target_reads
                    and (
                        sys.version_info < (3, 12)
                        or name in scope.completed_assignments
                    )
                ):
                    return False
            # The compiler registers the walrus before visiting its value.
            # A subsequent read in this scope's iteration target conflicts.
            return state is None or state.remaining_target_names[symbol] == 0

        if pending:
            target.id = self.choose(allowed)
            self.pending.remove(target)
        elif state is not None and not allowed(target.id):
            raise Invalid("Walrus target conflicts with a comprehension target")

        self.visit(node.value)
        if state is not None:
            state.completed_assignments.add(self.scope.mangle(target.id))
        return node


def resolve_walrus_targets(
    scope: DeferredScope,
    choose: Callable[[Callable[[str], bool]], str],
    *,
    replaying: bool,
) -> None:
    visitor = _WalrusTargets(scope, choose, replaying=replaying)
    # Visit affected statements once, in body order, even with multiple targets.
    for root in dict.fromkeys(scope.walrus_targets.values()):
        visitor.visit(root)
    assert not visitor.pending, "Every pending walrus target must be resolved at scope completion"


def annotation_scope(
    node: NodeRef, position: tuple[str, str], profile: CompilerProfile
) -> bool:
    name, attr = position
    if name == "TypeAlias":
        return attr == "value"
    if name in ("TypeVar", "TypeVarTuple", "ParamSpec"):
        return attr in ("bound", "default_value")
    if profile.lazy_annotations and position in (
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
