"""Compiler scopes and block costs shared by generation and deterministic replay.

A region records its deepest child so a later yield or comprehension binding can
reserve cleanup frames for earlier siblings without rescanning their ASTs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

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
_COMPREHENSIONS = ("ListComp", "SetComp", "DictComp", "GeneratorExp")
_CLEANUP_NODES = ("Name", "Yield", "YieldFrom", "Await")


@dataclass(eq=False)
class BlockBudget:
    """One active region; its peak includes its own cost and deepest child."""

    parent: BlockBudget | None = None
    cost: BlockCost = BlockCost()
    peak: BlockCost = BlockCost()
    generator_cost: BlockCost = BlockCost()
    class_scope: bool = False
    class_cleanup: bool = False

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
    loops: list[BlockBudget] = field(default_factory=list)


def _cleanup_costs(
    node: NodeRef, name: str, context: Context
) -> dict[BlockBudget, BlockCost]:
    if name in ("Yield", "YieldFrom", "Await"):
        root = context.blocks.root
        return {root: root.generator_cost}
    if name != "Name":
        return {}

    costs = {}
    current: BlockBudget | None = context.blocks
    while current is not None:
        if current.class_cleanup:
            costs[current] = profile.class_comprehension
        current = current.parent
    plan = context.block_comprehension
    if plan is not None and plan.inline:
        ref = node
        while ref.parent is not None:
            signature = ref.parent_signature()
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
    elif name in _COMPREHENSIONS:
        inline = profile.inline_comprehensions and name != "GeneratorExp"
        cost = profile.generator_expression if name == "GeneratorExp" else BlockCost()
        inner = context.blocks.enter() if inline else BlockBudget(cost=cost, peak=cost)
        inner.class_cleanup = (
            inline
            and context.blocks.root.class_scope
            and context.block_comprehension is None
        )
        context.block_comprehension = ComprehensionBudget(
            context.blocks,
            inner,
            context.block_comprehension,
            inline,
            name == "GeneratorExp" or context.in_async_context,
        )
        context.blocks = inner
    elif name == "comprehension" and context.block_comprehension is not None:
        plan = context.block_comprehension
        context.blocks = (plan.loops[-1] if plan.loops else plan.inner).enter()
        plan.loops.append(context.blocks)


def prepare(node: NodeRef, context: Context, attr_length, stop: bool) -> bool:
    name = type(node.node).__name__
    minimum = _MINIMUM_BLOCKS.get(name)
    if minimum is not None and not context.blocks.require(minimum):
        return False
    if name in _CLEANUP_NODES and not _reserve_cleanup(
        _cleanup_costs(node, name, context), apply=True
    ):
        return False
    _prepare_scope(name, context)
    if name in ("With", "AsyncWith"):
        length = attr_length("items", stop)
        return context.blocks.require(BlockCost(length, length))
    return True


def _annotation_scope(node: NodeRef, attr: str) -> bool:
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


def _child_scope(context: Context, child: Context, node: NodeRef, attr: str) -> None:
    """Select a child's compiler scope before charging its statement frames."""
    name = type(node.node).__name__
    if name in _SCOPES and attr == "body":
        assert context.block_body is not None
        child.blocks = context.block_body
        child.block_comprehension = None
    elif _annotation_scope(node, attr):
        child.blocks = BlockBudget()
        child.block_comprehension = None
    elif name == "comprehension" and attr == "iter":
        assert context.block_comprehension is not None
        plan = context.block_comprehension
        if node.parent_attr_index == 0:
            child.blocks = plan.outer
            child.block_comprehension = plan.enclosing
        else:
            assert context.blocks.parent is not None
            child.blocks = context.blocks.parent
    elif name in _COMPREHENSIONS and attr != "generators":
        assert context.block_comprehension is not None
        plan = context.block_comprehension
        child.blocks = plan.loops[-1] if plan.loops else plan.inner


def _statement_cost(node: NodeRef, attr: str) -> BlockCost:
    name = type(node.node).__name__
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
        return BlockCost(cost)
    elif name in ("Try", "TryStar"):
        final = bool(getattr(node.node, "finalbody", ()))
        if attr == "finalbody":
            cost = 1
        elif attr == "body":
            handlers = bool(getattr(node.node, "handlers"))
            # An otherwise empty Try receives a finally block in fix().
            cost = int(final or not handlers) + handlers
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
    return BlockCost(cost, cost)


def before(
    context: Context, child: Context, node: NodeRef, attr: str, index: int | None
) -> bool:
    _child_scope(context, child, node, attr)
    cost = _statement_cost(node, attr)
    if cost != BlockCost():
        if not child.blocks.fits(cost):
            return False
        child.blocks = child.blocks.enter(cost)
    return True


def length_max(node: NodeRef, attr: str, context: Context) -> int | None:
    name = type(node.node).__name__
    available = context.blocks.available
    remaining = min(available.blocks, available.handlers)
    if name in ("With", "AsyncWith") and attr == "items":
        return remaining
    if name in ("Try", "TryStar"):
        if attr == "orelse" and not getattr(node.node, "handlers", ()):
            return 0
        if attr == "finalbody" and remaining < (3 if name == "TryStar" else 1):
            return 0
        if attr == "handlers":
            final = bool(getattr(node.node, "finalbody", ()))
            required = (
                2
                if name == "TryStar"
                else min(
                    profile.exception_handler.blocks,
                    profile.named_exception_handler.blocks,
                )
            )
            if remaining < final + required:
                return 0
    return None


def handler_name_allowed(context: Context) -> bool:
    cost = profile.named_exception_handler
    return context.blocks.fits(BlockCost(cost.blocks - 1, cost.handlers - 1))


def async_loop(context: Context) -> bool:
    return _reserve_cleanup(
        {context.blocks: profile.async_comprehension}, apply=True
    ) and context.blocks.require(BlockCost(handlers=1))


def async_choices(context: Context) -> tuple[int, ...]:
    plan = context.block_comprehension
    cost = BlockCost(profile.async_comprehension.blocks, 1)
    return (
        (0, 1)
        if plan is not None and plan.can_async and context.blocks.fits(cost)
        else (0,)
    )
