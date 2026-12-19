"""Compiler scopes and block costs shared by generation and deterministic replay.

A region records its deepest child so a later yield or comprehension binding can
reserve cleanup frames for earlier siblings without rescanning their ASTs.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ._limits import compiler_profile as profile
from .ast_info import comprehensions

if TYPE_CHECKING:
    from ._generator import Context, NodeRef

_MINIMUM_BLOCKS = {
    "With": 1,
    "AsyncWith": 1,
    "For": 1,
    "AsyncFor": 1,
    "While": 1,
    "Try": 1,
    "TryStar": 2,
}
_CLEANUP_NODES = ("Name", "NamedExpr", "Yield", "YieldFrom", "Await")

CHECK_NODES = {*_MINIMUM_BLOCKS, *_CLEANUP_NODES}
PREPARE_NODES = {*CHECK_NODES, *comprehensions, "comprehension"}
STATEMENT_NODES = {*_MINIMUM_BLOCKS, "withitem", "ExceptHandler"}


@dataclass(eq=False)
class BlockBudget:
    """One active region; its peak includes its own cost and deepest child."""

    parent: BlockBudget | None = None
    cost: int = 0
    peak: int = 0
    generator_cost: int = 0
    class_scope: bool = False

    @property
    def available(self) -> int:
        blocks = 0
        current: BlockBudget | None = self
        while current is not None:
            blocks += current.cost
            current = current.parent
        return profile.limit - blocks

    @property
    def root(self) -> BlockBudget:
        current = self
        while current.parent is not None:
            current = current.parent
        return current

    def fits(self, cost: int) -> bool:
        return cost <= self.available

    def require(self, extra: int) -> bool:
        if not self.fits(extra):
            return False
        current: BlockBudget | None = self
        peak = self.cost + extra
        while current is not None and peak > current.peak:
            current.peak = peak
            current = current.parent
            if current is not None:
                peak += current.cost
        return True


def _reserve_cleanup(
    current: BlockBudget, costs: dict[BlockBudget, int], *, apply: bool = False
) -> bool:
    """Check all pending costs on the active path before changing any region."""
    if not costs or all(cost <= region.cost for region, cost in costs.items()):
        return True

    updates = []
    peak = 0
    while True:
        cost = current.cost
        local = current.peak
        if current in costs:
            cost = max(cost, costs[current])
            local += cost - current.cost
        # A new cleanup frame also covers previously completed siblings.
        peak = max(local, cost + peak)
        if apply:
            updates.append((current, cost, peak))
        if current.parent is None:
            break
        current = current.parent

    if peak > profile.limit:
        return False
    for budget, cost, peak in updates:
        budget.cost = cost
        budget.peak = peak
    return True


@dataclass
class ComprehensionState:
    outer: BlockBudget
    inner: BlockBudget
    enclosing: ComprehensionState | None
    inline: bool
    class_cleanup: BlockBudget | None
    # Earlier loops are reachable through the block parent chain.
    last_loop: BlockBudget | None = None
    # Before Python 3.11 only a direct await or async for makes this scope async.
    is_async: bool = False
    needs_async: bool = False


def _cleanup(name: str, context: Context, *, apply: bool) -> bool:
    if name not in ("Name", "NamedExpr"):
        if context.function is None:
            return True
        root = context.blocks.root
        return _reserve_cleanup(root, {root: root.generator_cost}, apply=apply)

    if name == "NamedExpr":
        # A global walrus saves a binding in each inlined comprehension.
        # With pending global declarations, reserve room before choosing
        # the expression. Replay can wait for the actual target name.
        if context.scope_kind != "module" and (
            context.function is None or context.function.global_names is not None
        ):
            return True
        return binding_cleanup(context, apply=apply)
    return binding_cleanup(
        context,
        binding=context.in_comprehension_target and context.expr_context is ast.Store,
        apply=apply,
    )


def binding_cleanup(context: Context, *, binding: bool = True, apply: bool) -> bool:
    plan = context.comprehension
    if plan is None or not plan.inline or context.in_omitted_annotation:
        return True

    costs = {}
    if plan.class_cleanup is not None:
        costs[plan.class_cleanup] = profile.class_comprehension
    if binding:
        # Older compilers save nested bindings in enclosing inlined
        # comprehensions too, including those with empty targets.
        while plan is not None and plan.inline:
            cost = profile.inline_comprehension
            if plan.inner in costs:
                # The outermost comprehension can also own the class cleanup.
                cost = max(cost, costs[plan.inner])
            costs[plan.inner] = cost
            if not profile.nested_comprehension_bindings:
                break
            plan = plan.enclosing
    return _reserve_cleanup(context.blocks, costs, apply=apply)


def allowed(name: str, context: Context) -> bool:
    if name in _CLEANUP_NODES:
        return _cleanup(name, context, apply=False)
    return context.blocks.fits(_MINIMUM_BLOCKS[name])


def _prepare_scope(name: str, context: Context) -> None:
    if name in comprehensions:
        inline = profile.inline_comprehensions and name != "GeneratorExp"
        cost = profile.generator_expression if name == "GeneratorExp" else 0
        inner = BlockBudget(
            parent=context.blocks if inline else None, cost=cost, peak=cost
        )
        enclosing = context.comprehension
        # An inlined comprehension shares the outer class cleanup region.
        class_cleanup = None
        if inline:
            if enclosing is not None:
                class_cleanup = enclosing.class_cleanup
            elif context.blocks.root.class_scope:
                class_cleanup = inner
        context.comprehension = ComprehensionState(
            context.blocks,
            inner,
            enclosing,
            inline,
            class_cleanup,
        )
        context.blocks = inner
    elif name == "comprehension" and context.comprehension is not None:
        plan = context.comprehension
        context.blocks = BlockBudget(parent=plan.last_loop or plan.inner)
        plan.last_loop = context.blocks


def prepare(node: NodeRef, name: str, context: Context, attr_length) -> bool:
    if name in _CLEANUP_NODES:
        return _cleanup(name, context, apply=True)

    cost = _MINIMUM_BLOCKS.get(name)
    if cost is None:
        _prepare_scope(name, context)
        return True

    if name in ("With", "AsyncWith"):
        cost = attr_length(node, "items", context)
    elif name == "TryStar" and attr_length(node, "finalbody", context):
        # Reserve the mandatory except* handler and finally together before a
        # yield in finally can add cleanup costs to the surrounding function.
        cost = 3
    return context.blocks.require(cost)


def enter_body(ctx: Context) -> None:
    function = ctx.function
    cost = profile.coroutine if function and function.is_async else 0
    ctx.blocks = BlockBudget(
        cost=cost,
        peak=cost,
        class_scope=ctx.scope_kind == "class",
        generator_cost=profile.generator if function else 0,
    )
    ctx.comprehension = None


def enter_annotation(ctx: Context) -> None:
    ctx.blocks = BlockBudget()
    ctx.comprehension = None


def enter_iterable(ctx: Context, index: int | None) -> None:
    plan = ctx.comprehension
    assert plan is not None
    if index == 0:
        ctx.blocks = plan.outer
        ctx.comprehension = plan.enclosing
    else:
        assert ctx.blocks.parent is not None
        ctx.blocks = ctx.blocks.parent


def enter_result(ctx: Context) -> None:
    plan = ctx.comprehension
    assert plan is not None
    ctx.blocks = plan.last_loop or plan.inner


def _statement_cost(node: NodeRef, position: tuple[str, str]) -> int | None:
    name, attr = position
    cost = 0
    if name in ("With", "AsyncWith") and attr == "body":
        cost = len(getattr(node.node, "items"))
    elif name == "withitem":
        assert node.parent_attr_index is not None
        cost = node.parent_attr_index + (attr == "optional_vars")
    elif name in ("For", "While", "AsyncFor"):
        cost = int(
            attr in ("body", "target")
            or (name == "For" and attr == "iter")
            or (name == "While" and attr == "test")
        )
    elif name in ("Try", "TryStar"):
        final = bool(getattr(node.node, "finalbody", ()))
        if attr == "finalbody":
            cost = 1
        elif attr == "body":
            handlers = bool(getattr(node.node, "handlers"))
            cost = int(final) + handlers
        elif attr in ("handlers", "orelse"):
            cost = int(final) + (attr == "handlers")
    elif name == "ExceptHandler" and attr == "body":
        star = node.parent is not None and node.parent.info.name == "TryStar"
        handler = (
            profile.named_exception_handler
            if getattr(node.node, "name")
            else profile.exception_handler
        )
        cost = max(0, (2 if star else handler) - 1)
    return cost or None


def enter_statement(child: Context, node: NodeRef, position: tuple[str, str]) -> bool:
    cost = _statement_cost(node, position)
    if cost is not None:
        if not child.blocks.require(cost):
            return False
        child.blocks = BlockBudget(parent=child.blocks, cost=cost, peak=cost)
    return True


def length_max(node: NodeRef, attr: str, context: Context) -> int | None:
    name = node.info.name
    with_items = attr == "items" and name in ("With", "AsyncWith")
    try_clauses = attr in ("finalbody", "handlers") and name in ("Try", "TryStar")
    if not (with_items or try_clauses):
        return None

    remaining = context.blocks.available
    if with_items:
        return remaining
    if attr == "finalbody":
        required = 3 if name == "TryStar" else 1
    else:
        final = bool(getattr(node.node, "finalbody", ()))
        required = final + (
            2
            if name == "TryStar"
            else min(
                profile.exception_handler,
                profile.named_exception_handler,
            )
        )
    return 0 if remaining < required else None


def handler_name_allowed(context: Context) -> bool:
    return context.blocks.fits(profile.named_exception_handler - 1)


def async_loop(context: Context, *, apply: bool) -> bool:
    if context.in_omitted_annotation:
        # A local annotation can make its function a coroutine even though
        # the compiler emits neither the loop nor its binding cleanup.
        return _cleanup("Await", context, apply=apply)
    if not apply:
        return context.blocks.fits(profile.async_comprehension)
    return _reserve_cleanup(
        context.blocks, {context.blocks: profile.async_comprehension}, apply=True
    )
