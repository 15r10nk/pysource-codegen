"""Compiler scopes and block costs shared by generation and deterministic replay.

A region records its deepest child so a later yield or comprehension binding can
reserve cleanup frames for earlier siblings without rescanning their ASTs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .ast_info import comprehensions
from ._limits import BlockCost
from ._limits import compiler_profile as profile

if TYPE_CHECKING:
    from ._generator import Context, NodeRef

_MINIMUM_BLOCKS = {
    "With": BlockCost(1, 1),
    "AsyncWith": BlockCost(1, 1),
    "For": BlockCost(1),
    "AsyncFor": BlockCost(1, 1),
    "While": BlockCost(1),
    "Try": BlockCost(1, 1),
    "TryStar": BlockCost(2, 2),
}
_SCOPES = ("FunctionDef", "AsyncFunctionDef", "Lambda", "ClassDef")
_CLEANUP_NODES = ("Name", "Yield", "YieldFrom", "Await")

CHECK_NODES = {*_MINIMUM_BLOCKS, *_CLEANUP_NODES}
PREPARE_NODES = {*CHECK_NODES, *_SCOPES, *comprehensions, "comprehension"}
STATEMENT_NODES = {*_MINIMUM_BLOCKS, "withitem", "ExceptHandler"}


@dataclass(eq=False)
class BlockBudget:
    """One active region; its peak includes its own cost and deepest child."""

    parent: BlockBudget | None = None
    cost: BlockCost = BlockCost()
    peak: BlockCost = BlockCost()
    generator_cost: BlockCost = BlockCost()
    class_scope: bool = False

    @property
    def available(self) -> BlockCost:
        blocks = handlers = 0
        current: BlockBudget | None = self
        while current is not None:
            blocks += current.cost.blocks
            handlers += current.cost.handlers
            current = current.parent
        return BlockCost(
            profile.limit.blocks - blocks, profile.limit.handlers - handlers
        )

    @property
    def root(self) -> BlockBudget:
        current = self
        while current.parent is not None:
            current = current.parent
        return current

    def fits(self, cost: BlockCost) -> bool:
        return cost.fits(self.available)

    def require(self, extra: BlockCost) -> bool:
        if not self.fits(extra):
            return False
        current: BlockBudget | None = self
        peak = self.cost.plus(extra)
        while current is not None and not peak.fits(current.peak):
            current.peak = current.peak.maximum(peak)
            current = current.parent
            if current is not None:
                peak = peak.plus(current.cost)
        return True

    def enter(self, cost: BlockCost = BlockCost()) -> BlockBudget:
        self.require(cost)
        return BlockBudget(parent=self, cost=cost, peak=cost)


def _reserve_cleanup(
    costs: dict[BlockBudget, BlockCost], *, apply: bool = False
) -> bool:
    """Check or apply late generator/comprehension cleanup to cached peaks."""
    if not costs:
        return True
    peaks: dict[BlockBudget, BlockCost] = {}
    for budget, cost in costs.items():
        if cost.fits(budget.cost):
            continue
        peak = budget.peak.plus(budget.cost.increase_to(cost))
        current: BlockBudget | None = budget
        while current is not None:
            peak = peak.maximum(peaks.get(current, current.peak))
            peaks[current] = peak
            current = current.parent
            if current is not None:
                peak = peak.plus(current.cost.maximum(costs.get(current, BlockCost())))
    if any(
        not peak.fits(profile.limit)
        for region, peak in peaks.items()
        if region.parent is None
    ):
        return False
    if apply:
        for budget, cost in costs.items():
            budget.cost = budget.cost.maximum(cost)
        for budget, peak in peaks.items():
            budget.peak = peak
    return True


@dataclass
class ComprehensionBudget:
    outer: BlockBudget
    inner: BlockBudget
    enclosing: ComprehensionBudget | None
    inline: bool
    can_async: bool
    class_cleanup: BlockBudget | None
    loops: list[BlockBudget] = field(default_factory=list)


def _cleanup_costs(
    node: NodeRef, name: str, context: Context
) -> dict[BlockBudget, BlockCost]:
    if name in ("Yield", "YieldFrom", "Await"):
        root = context.blocks.root
        return {root: root.generator_cost}
    plan = context.block_comprehension
    if plan is None or not plan.inline:
        return {}

    costs = {}
    if plan.class_cleanup is not None:
        costs[plan.class_cleanup] = profile.class_comprehension
    if context.expr_context == "Store":
        ref = node
        while ref.parent is not None:
            signature = ref.position
            if signature == ("comprehension", "target"):
                # Older compilers save nested bindings in enclosing inlined
                # comprehensions too, including those with empty targets.
                while plan is not None and plan.inline:
                    costs[plan.inner] = costs.get(plan.inner, BlockCost()).maximum(
                        profile.inline_comprehension
                    )
                    if not profile.nested_comprehension_bindings:
                        break
                    plan = plan.enclosing
                break
            if signature not in (
                ("Tuple", "elts"),
                ("List", "elts"),
                ("Starred", "value"),
            ):
                break
            ref = ref.parent
    return costs


def allowed(node: NodeRef, name: str, context: Context) -> bool:
    minimum = _MINIMUM_BLOCKS.get(name)
    if minimum is not None and not context.blocks.fits(minimum):
        return False
    return name not in _CLEANUP_NODES or _reserve_cleanup(
        _cleanup_costs(node, name, context)
    )


def _prepare_scope(name: str, context: Context) -> None:
    if name in _SCOPES:
        cost = profile.coroutine if name == "AsyncFunctionDef" else BlockCost()
        context.block_body = BlockBudget(
            cost=cost,
            peak=cost,
            class_scope=name == "ClassDef",
            generator_cost=(
                profile.generator
                if name in ("FunctionDef", "AsyncFunctionDef")
                else BlockCost()
            ),
        )
    elif name in comprehensions:
        inline = profile.inline_comprehensions and name != "GeneratorExp"
        cost = profile.generator_expression if name == "GeneratorExp" else BlockCost()
        inner = context.blocks.enter() if inline else BlockBudget(cost=cost, peak=cost)
        enclosing = context.block_comprehension
        # An inlined comprehension shares the outer class cleanup region.
        class_cleanup = None
        if inline:
            if enclosing is not None:
                class_cleanup = enclosing.class_cleanup
            elif context.blocks.root.class_scope:
                class_cleanup = inner
        context.block_comprehension = ComprehensionBudget(
            context.blocks,
            inner,
            enclosing,
            inline,
            name == "GeneratorExp" or context.in_async_context,
            class_cleanup,
        )
        context.blocks = inner
    elif name == "comprehension" and context.block_comprehension is not None:
        plan = context.block_comprehension
        context.blocks = (plan.loops[-1] if plan.loops else plan.inner).enter()
        plan.loops.append(context.blocks)


def prepare(node: NodeRef, name: str, context: Context, attr_length) -> bool:
    minimum = _MINIMUM_BLOCKS.get(name)
    if minimum is None:
        if name in _CLEANUP_NODES:
            return _reserve_cleanup(_cleanup_costs(node, name, context), apply=True)
        _prepare_scope(name, context)
        return True

    if not context.blocks.require(minimum):
        return False
    if name in ("With", "AsyncWith"):
        length = attr_length("items")
        return context.blocks.require(BlockCost(length, length))
    if name == "TryStar" and attr_length("finalbody"):
        # Reserve the mandatory except* handler and finally together before a
        # yield in finally can add cleanup costs to the surrounding function.
        return context.blocks.require(BlockCost(3, 3))
    return True


def enter_body(ctx: Context) -> None:
    assert ctx.block_body is not None
    ctx.blocks = ctx.block_body
    ctx.block_comprehension = None


def enter_annotation(ctx: Context) -> None:
    ctx.blocks = BlockBudget()
    ctx.block_comprehension = None


def enter_iterable(ctx: Context, index: int | None) -> None:
    plan = ctx.block_comprehension
    assert plan is not None
    if index == 0:
        ctx.blocks = plan.outer
        ctx.block_comprehension = plan.enclosing
    else:
        assert ctx.blocks.parent is not None
        ctx.blocks = ctx.blocks.parent


def enter_result(ctx: Context) -> None:
    plan = ctx.block_comprehension
    assert plan is not None
    ctx.blocks = plan.loops[-1] if plan.loops else plan.inner


def _statement_cost(node: NodeRef, position: tuple[str, str]) -> BlockCost | None:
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
        return BlockCost(cost) if cost else None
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
        star = node.parent is not None and type(node.parent.node).__name__ == "TryStar"
        handler = (
            profile.named_exception_handler
            if getattr(node.node, "name")
            else profile.exception_handler
        )
        cost = max(0, (2 if star else handler.blocks) - 1)
    return BlockCost(cost, cost) if cost else None


def enter_statement(child: Context, node: NodeRef, position: tuple[str, str]) -> bool:
    cost = _statement_cost(node, position)
    if cost is not None:
        if not child.blocks.fits(cost):
            return False
        child.blocks = child.blocks.enter(cost)
    return True


def length_max(node: NodeRef, attr: str, context: Context) -> int | None:
    name = type(node.node).__name__
    with_items = attr == "items" and name in ("With", "AsyncWith")
    try_clauses = attr in ("finalbody", "handlers") and name in ("Try", "TryStar")
    if not (with_items or try_clauses):
        return None

    available = context.blocks.available
    remaining = min(available.blocks, available.handlers)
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
                profile.exception_handler.blocks,
                profile.named_exception_handler.blocks,
            )
        )
    return 0 if remaining < required else None


def handler_name_allowed(context: Context) -> bool:
    cost = profile.named_exception_handler
    return context.blocks.fits(BlockCost(cost.blocks - 1, cost.handlers - 1))


def async_loop(context: Context) -> bool:
    return _reserve_cleanup(
        {context.blocks: profile.async_comprehension}, apply=True
    ) and context.blocks.require(BlockCost(handlers=1))


def async_allowed(context: Context) -> bool:
    plan = context.block_comprehension
    cost = BlockCost(profile.async_comprehension.blocks, 1)
    return plan is not None and plan.can_async and context.blocks.fits(cost)
