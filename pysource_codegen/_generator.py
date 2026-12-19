from __future__ import annotations

import ast
import random
from dataclasses import dataclass
from dataclasses import field
from enum import auto
from enum import Enum
from functools import cached_property
from functools import lru_cache
from typing import Any
from typing import Literal
from typing import Union

from ._blocks import BlockBudget
from ._blocks import ComprehensionState
from .ast_info import get_info
from .types import BuiltinNodeType
from .types import ConstantValue
from .types import Field
from .types import NodeType
from .types import TypeInfo
from .types import UnionNodeType

# A generated value can be either an AST node or one of the builtin leaf values
GeneratedValue = Union[ast.AST, ConstantValue]


class Invalid(Exception):
    pass


class Placement(Enum):
    CHILD = auto()
    NONE = auto()


@dataclass
class TypeParameterState:
    """Shared by the parameters of one generic function, class or type alias."""

    names: set[str] = field(default_factory=set)
    default_seen: bool = False


@dataclass
class FunctionState:
    """Facts shared by children that execute in the same function."""

    is_async: bool
    has_value_return: bool = False
    has_yield: bool = False
    has_annotation_await: bool = False
    # None while global names are pending until scope completion.
    global_names: set[str] | None = field(default_factory=set)

    @property
    def is_async_generator(self) -> bool:
        return self.has_yield and (self.is_async or self.has_annotation_await)


@dataclass
class DeferredScope:
    """Bodies to generate once this lexical scope's bindings are known."""

    bodies: list[tuple[NodeRef, Field, Context, int]] = field(default_factory=list)
    has_declarations: bool = False
    annotated_names: set[str] = field(default_factory=set)
    # Each deferred target belongs to one top-level statement of this body.
    walrus_targets: dict[ast.Name, ast.AST] = field(default_factory=dict)
    bound: frozenset[str] = frozenset()
    type_params: frozenset[str] = frozenset()
    private_prefix: str = ""

    def nested(self, definition: ast.AST) -> DeferredScope:
        prefix = self.private_prefix
        if isinstance(definition, ast.ClassDef):
            name = definition.name.lstrip("_")
            prefix = "_" + name if name else ""
        return DeferredScope(
            bound=self.bound, type_params=self.type_params, private_prefix=prefix
        )

    def mangle(self, name: str) -> str:
        """Use the nearest class's private name for symbol comparisons only."""
        if self.private_prefix and name.startswith("__") and not name.endswith("__"):
            return self.private_prefix + name
        return name


@dataclass
class Context:
    """Mutable scope-tracking context threaded through the generator.

    Children that change local flags receive a shallow copy.
    Scalar flags are private to the child. Block budgets and per-list name state
    stay shared. Each subpattern consumes its assigned capture names.
    """

    scope: DeferredScope = field(default_factory=DeferredScope)
    function: FunctionState | None = None
    blocks: BlockBudget = field(default_factory=BlockBudget)
    # The first iterable uses the enclosing comprehension, if any.
    comprehension: ComprehensionState | None = None

    # Shared by keywords of one call/class; nested calls/classes get a fresh set.
    keyword_names: set[str] = field(default_factory=set)
    # Shared by all parameter kinds of one arguments node, including *args/**kwargs.
    argument_names: set[str] = field(default_factory=set)
    type_parameters: TypeParameterState = field(default_factory=TypeParameterState)
    # Literal keys already placed in this mapping pattern; attributes stay dynamic.
    pattern_keys: set[object] = field(default_factory=set)

    # True in positions where an Await expression can be used.
    can_await: bool = False
    in_loop: bool = False
    # Nearest enclosing definition body, including lambda bodies as functions.
    scope_kind: Literal["module", "function", "class"] = "module"
    # True inside TryStar.handlers (reset at function boundary)
    in_trystar_handler: bool = False
    # True where a lazy import may be placed
    in_lazy_import: bool = True
    # Expressions in a pattern use a smaller grammar than normal expressions.
    in_pattern_expression: bool = False
    # Names this pattern still needs to assign to its children.
    pending_captures: set[str] = field(default_factory=set)
    # True while generating a match_case pattern, even when no names are planned
    in_match_case_pattern: bool = False
    # Irrefutable patterns require the last alternative/case, unless guarded.
    allow_irrefutable_pattern: bool = True
    # Whether the enclosing MatchAs still has a capture available for its name.
    match_as_has_name: bool = False
    # True inside an iteration target in the current comprehension scope.
    in_comprehension_target: bool = False
    # Walrus expressions are forbidden throughout a comprehension iterable,
    # including inside nested lambdas and comprehensions.
    in_comprehension_iter: bool = False
    # Tuple and list elements inherit the context of their unpacking target.
    expr_context: type[ast.expr_context] = ast.Load
    # True inside TypeAlias.value, bounds/defaults, generic function annotations
    # and generic class bases/keywords. Comprehensions retain this restriction
    # because a walrus binds in their enclosing non-comprehension scope.
    in_type_scope: bool = False
    # Before 3.14 local and postponed annotations are never evaluated.
    in_unevaluated_annotation: bool = False
    # The compiler omits bytecode for this annotation, skipping codegen checks.
    in_omitted_annotation: bool = False
    # Lazy or postponed annotation expressions forbid direct yield and :=.
    in_restricted_annotation: bool = False
    # Postponed annotations from a preceding future import.
    future_annotations: bool = False
    # Nesting depth of FormattedValue.format_spec in the ancestor chain
    fstring_format_depth: int = 0
    # Nesting depth of FormattedValue.value in the ancestor chain
    fstring_value_depth: int = 0

    def copy(self) -> Context:
        new = Context.__new__(Context)
        new.__dict__ = self.__dict__.copy()
        return new


class NodeRef:
    __slots__ = (
        "parent",
        "position",
        "parent_attr_index",
        "node",
        "target",
        "info",
        "stop",
        "lengths",
    )

    # List decisions belong to a concrete node, including its deferred fields.
    info: NodeType
    stop: bool
    lengths: dict[str, int]

    # During replay this holds the corresponding value in the input tree.
    target: GeneratedValue

    def __init__(
        self,
        parent: NodeRef | None = None,
        position: tuple[str, str] = ("", ""),
        parent_attr_index: int | None = None,
    ) -> None:
        self.parent = parent
        self.position = position
        self.parent_attr_index = parent_attr_index
        self.node: GeneratedValue = None

    def depth(self):
        n = self
        i = 0
        while n.parent is not None:
            i += 1
            n = n.parent
        return i

    def __repr__(self):
        return self._path() + f": {type(self.node).__name__}"

    def _path(self) -> str:
        if self.parent is None:
            return "root"
        result = f"{self.parent!r}.{self.position[1]}"
        if self.parent_attr_index is not None:
            result += f"[{self.parent_attr_index}]"
        return result


_child_weights = {"Expr": 30}
_terminal_preferences = (
    "Name",
    "MatchValue",
    "MatchSingleton",
    "Constant",
    "MatchAs",
    "Pass",
)


@lru_cache
def _weighted_options(
    info: UnionNodeType, allowed: frozenset[str] | None, stop: bool
) -> tuple[str, ...]:
    """Filter and weight alternatives in schema order, preferring terminals at the limit."""
    options = tuple(name for name in info.options if allowed is None or name in allowed)
    if not options:
        raise Invalid(f"No allowed alternatives for {info.name}")
    if len(options) == 1:
        return options
    if stop:
        for name in _terminal_preferences:
            if name in options:
                return (name,)
    return tuple(name for name in options for _ in range(_child_weights.get(name, 1)))


class AstGenerator:
    locations = False

    def __init__(
        self,
        seed: int | float | str | bytes | bytearray | None = None,
        node_limit: int = 10000000,
        depth_limit: int = 8,
    ) -> None:
        self._seed = bytes(seed) if isinstance(seed, bytearray) else seed
        self.nodes = 0
        self.node_limit = node_limit
        self.depth_limit = depth_limit

    @cached_property
    def rand(self) -> random.Random:
        return random.Random(self._seed)

    def check_child(self, node: NodeRef, child_name: str, context: Context) -> None:
        """Raise Invalid if this alternative violates a contextual rule."""
        raise NotImplementedError

    def attr_length_bounds(
        self, node: NodeRef, attr_name: str, context: Context
    ) -> tuple[int, int | None]:
        return 0, None

    def use(self, condition: bool = True) -> bool:
        """Apply a restriction unless the valid-source search disables it.

        Restrictions include child types, placements and builtin values.
        The probe generator returns False for exactly one reachable decision
        per run, then tests whether the resulting source is valid Python but
        rejected by the checker. False conditions consume no probe slot.
        """
        return condition

    def context_before(self, context: Context, child: NodeRef, field: Field) -> Context:
        return context

    def context_after(
        self, context: Context, child_context: Context, child: NodeRef
    ) -> None:
        return None

    def generate(
        self, ast_type_name: str, depth: int = 0, *, target: ast.AST | None = None
    ) -> ast.AST:
        root = NodeRef()
        root.target = target
        context = Context()
        self.generate_impl(root, get_info(ast_type_name), depth, context)
        result = root.node
        assert isinstance(result, ast.AST)
        return self.finish_generation(result, context)

    def finish_generation(self, result: ast.AST, context: Context) -> ast.AST:
        return result

    def defer_field(
        self,
        node: NodeRef,
        field: Field,
        context: Context,
        depth: int,
    ) -> bool:
        """For a deferrable field, return True if it will be completed later."""
        return False

    def choose_list_length(
        self,
        node: NodeRef,
        attrs: tuple[str, ...],
        minimum: int,
        maximum: int | None,
    ) -> int:
        """Select a length within the shared list bounds."""
        raise NotImplementedError

    def prepare_node(
        self,
        node: NodeRef,
        context: Context,
    ) -> None:
        """Plan child constraints for nodes with fields."""

    def allowed_placements(
        self, child: NodeRef, context: Context
    ) -> tuple[Placement, ...]:
        """Return the allowed placements for an optional field."""
        raise NotImplementedError

    def choose_placement(self, child: NodeRef, context: Context) -> Placement:
        placements = self.allowed_placements(child, context)
        if len(placements) == 1:
            return placements[0]
        return self.rand.choice(placements)

    def prepare_optional_child(self, child: NodeRef, context: Context) -> bool:
        """Return whether to generate the child, recording the choice first."""
        return self.choose_placement(child, context) is Placement.CHILD

    def attr_length(self, node: NodeRef, attr: str, context: Context) -> int:
        info = node.info
        lengths = node.lengths
        # Linked fields share one decision, regardless of traversal order.
        attrs = info.linked_fields if attr in info.linked_fields else (attr,)
        attr = attrs[0]
        if attr not in lengths:
            minimum, maximum = self.attr_length_bounds(node, attr, context)
            if maximum is not None and maximum < minimum:
                raise Invalid("No allowed list length")
            length = self.choose_list_length(node, attrs, minimum, maximum)
            if length < minimum or (maximum is not None and length > maximum):
                raise Invalid(f"Invalid list length for {info.name}.{attr}")
            lengths[attr] = length
        return lengths[attr]

    def generate_field(
        self,
        node: NodeRef,
        field: Field,
        context: Context,
        depth: int,
    ) -> None:
        _, attr_name = field.position
        if attr_name == "ctx":
            # The expression position uniquely determines this union and its
            # member. Charge both steps to the same budget as other unions.
            self.nodes += 2
            setattr(node.node, attr_name, context.expr_context())
            return
        indices: range | tuple[None]
        values: list[GeneratedValue] | None = None
        if field.repeated:
            values = []
            setattr(node.node, attr_name, values)
            indices = range(self.attr_length(node, attr_name, context))
        else:
            indices = (None,)

        for index in indices:
            child = NodeRef(node, field.position, index)
            child_context = self.context_before(context, child, field)
            if not field.optional or self.prepare_optional_child(child, child_context):
                self.generate_impl(child, field.info, depth, child_context)
            # Rules see earlier siblings while choosing the child. A skipped
            # optional field keeps the initial None from NodeRef.
            if values is None:
                setattr(node.node, attr_name, child.node)
            else:
                values.append(child.node)
            self.context_after(context, child_context, child)

    def allowed_child_types(
        self, node: NodeRef, ast_type_name: str, context: Context
    ) -> frozenset[str] | None:
        """Return the static constraints on a union, or None for no restriction."""
        return None

    def child_allowed(
        self,
        node: NodeRef,
        allowed: frozenset[str] | None,
        child_name: str,
        context: Context,
    ) -> bool:
        if allowed is not None and child_name not in allowed:
            return False
        try:
            self.check_child(node, child_name, context)
        except Invalid:
            return False
        return True

    def _draw_child_type(
        self, info: UnionNodeType, allowed: frozenset[str] | None, stop: bool
    ) -> str:
        choices = _weighted_options(info, allowed, stop)
        return choices[0] if len(choices) == 1 else self.rand.choice(choices)

    def choose_child_type(
        self,
        child: NodeRef,
        info: UnionNodeType,
        stop: bool,
        context: Context,
    ) -> str:
        """Draw without replacement until a candidate passes the rules."""
        allowed = self.allowed_child_types(child, info.name, context)
        while True:
            name = self._draw_child_type(info, allowed, stop)
            try:
                self.check_child(child, name, context)
                return name
            except Invalid:
                if allowed is None:
                    allowed = frozenset(info.options)
                allowed = allowed - {name}

    def choose_builtin(
        self, child: NodeRef, info: BuiltinNodeType, context: Context
    ) -> GeneratedValue:
        """Select or replay a leaf value."""
        raise NotImplementedError

    def generate_impl(
        self,
        node: NodeRef,
        info: TypeInfo,
        depth: int,
        context: Context,
    ) -> None:
        self.nodes += 1
        if isinstance(info, BuiltinNodeType):
            node.node = self.choose_builtin(node, info, context)
            return

        depth += 1
        stop = depth > self.depth_limit or self.nodes > self.node_limit
        if isinstance(info, UnionNodeType):
            name = self.choose_child_type(node, info, stop, context)
            info = info.options[name]
            # Both the union and its concrete member consume a growth step.
            self.nodes += 1
            depth += 1
            stop = depth > self.depth_limit or self.nodes > self.node_limit

        value: Any = info.ast_type.__new__(info.ast_type)
        if self.locations and "lineno" in info.ast_type._attributes:
            # Fresh nodes all inherit the same synthetic source position.
            value.lineno = value.end_lineno = 1
            value.col_offset = value.end_col_offset = 0
        node.node = value
        if not info.fields:
            return

        node.info = info
        node.stop = stop
        node.lengths = {}
        self.prepare_node(node, context)
        for field in info.fields:
            if not field.deferrable or not self.defer_field(
                node, field, context, depth
            ):
                self.generate_field(node, field, context, depth)
