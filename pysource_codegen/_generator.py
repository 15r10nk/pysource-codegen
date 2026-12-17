from __future__ import annotations

import ast
import random
from dataclasses import dataclass
from dataclasses import field
from enum import auto
from enum import Enum
from functools import cached_property, lru_cache
from math import log1p
from typing import Callable
from typing import Literal
from typing import Union

from .ast_info import get_info
from ._blocks import BlockBudget, ComprehensionBudget
from .types import BuiltinNodeType
from .types import Field
from .types import NodeType
from .types import UnionNodeType
from ._values import identifier_pool
from ._values import sample_constant
from ._values import Values

# A generated value can be either an AST node or one of the builtin leaf values
GeneratedValue = Union[ast.AST, str, int, float, complex, bytes, bool, None]
ExprContext = Literal["Load", "Store", "Del"]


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

    @property
    def is_async_generator(self) -> bool:
        return self.has_yield and (self.is_async or self.has_annotation_await)


@dataclass
class DeferredScope:
    """Bodies to generate once this lexical scope's bindings are known."""

    bodies: list[Callable[[], None]] = field(default_factory=list)
    has_declarations: bool = False
    annotated_names: set[str] = field(default_factory=set)
    walrus_targets: set[ast.Name] = field(default_factory=set)
    visible: frozenset[str] = frozenset()


@dataclass
class Context:
    """Mutable scope-tracking context threaded through the generator.

    Children that change local flags receive a shallow copy.
    Scalar flags are private to the child. Block budgets and per-list name state
    stay shared to retain constraints between siblings; capture plans are immutable.
    """

    scope: DeferredScope = field(default_factory=DeferredScope)
    function: FunctionState | None = None
    body_function: FunctionState | None = None
    blocks: BlockBudget = field(default_factory=BlockBudget)
    block_body: BlockBudget | None = None
    block_comprehension: ComprehensionBudget | None = None

    # Shared by keywords of one call/class; nested calls/classes get a fresh set.
    keyword_names: set[str] = field(default_factory=set)
    # Shared by all parameter kinds of one arguments node, including *args/**kwargs.
    argument_names: set[str] = field(default_factory=set)
    type_parameters: TypeParameterState = field(default_factory=TypeParameterState)
    # Literal keys already placed in this mapping pattern; attributes stay dynamic.
    pattern_keys: set[object] = field(default_factory=set)

    # True in positions where an Await expression can be used.
    can_await: bool = False
    in_async_context: bool = False
    in_loop: bool = False
    # True inside FunctionDef/AsyncFunctionDef/Lambda body (reset at ClassDef body)
    in_function: bool = False
    # True inside any function/lambda/class body
    in_function_or_class: bool = False
    # True inside TryStar.handlers (reset at function boundary)
    in_trystar_handler: bool = False
    # True where a lazy import may be placed
    in_lazy_import: bool = True
    # True inside MatchValue.value or MatchMapping.keys
    in_pattern_value: bool = False
    # True inside MatchClass.cls
    in_match_class_cls: bool = False
    # Capture names that still need to be bound in the current pattern subtree
    match_required_names: frozenset[str] = frozenset()
    # Capture names already bound while generating the current pattern subtree
    match_used_names: frozenset[str] = frozenset()
    # True while generating a direct MatchOr alternative pattern
    in_match_or_pattern: bool = False
    # Frozen required names shared by the current MatchOr alternatives
    match_or_required_names: frozenset[str] = frozenset()
    # True while generating a match_case pattern, even when no names are planned
    in_match_case_pattern: bool = False
    # Irrefutable patterns require the last alternative/case, unless guarded.
    allow_irrefutable_pattern: bool = True
    # Capture-bearing child slots of the node currently being assembled.
    match_capture_slots: tuple[tuple[str, int | None], ...] = ()
    # Planned length of the nearest OR pattern's alternatives.
    match_or_pattern_count: int = 0
    # Whether the enclosing MatchAs still has a capture available for its name.
    match_as_has_name: bool = False
    # True inside any comprehension node (GeneratorExp/ListComp/SetComp/DictComp)
    in_comprehension: bool = False
    # The implicit comprehension scope excludes the first iterable expression.
    in_comprehension_scope: bool = False
    # True inside an iteration target in the current comprehension scope.
    in_comprehension_target: bool = False
    # Walrus expressions are forbidden throughout a comprehension iterable,
    # including inside nested lambdas and comprehensions.
    in_comprehension_iter: bool = False
    # True inside ClassDef.body but NOT inside a nested function/lambda
    in_class_not_function: bool = False
    # True inside AnnAssign.annotation
    in_ann_assign_annotation: bool = False
    # True inside TypeAlias.value when also inside ClassDef.body
    in_type_alias_in_class: bool = False
    # Tuple and list elements inherit the context of their unpacking target.
    expr_context: ExprContext = "Load"
    # True inside TypeAlias.value, bounds/defaults, generic function annotations
    # and generic class bases/keywords (type parameter scope).
    in_type_scope: bool = False
    # True inside a comprehension whose outer non-function scope is a type scope.
    # Walrus (:=) escapes comprehension scopes, so it would still target the type scope
    # (which has no enclosing function frame) → SyntaxError.
    # Cleared at function/lambda/class body boundaries (where walrus assigns locally).
    in_comprehension_in_type_scope: bool = False
    # True inside a SetComp/ListComp/DictComp that is nested inside AnnAssign.annotation
    # (without an intervening function/class/GeneratorExp boundary).
    # On py314+, the annotation becomes a separate non-async code object (PEP 649),
    # so await inside a set/list/dict comprehension inside the annotation is a SyntaxError
    # ("asynchronous comprehension outside of an asynchronous function").
    # GeneratorExp is excluded: (await x for x in y) creates an async generator
    # expression, which is valid to define in any context (it is lazy/not immediately
    # executed in the surrounding code object).
    # NOT cleared at SetComp/ListComp/DictComp boundaries (nested comprehensions stay).
    # Cleared at function/lambda/class/GeneratorExp boundaries.
    in_comprehension_in_ann_assign_annotation: bool = False
    # True inside arg.annotation, FunctionDef.returns, or AsyncFunctionDef.returns.
    # These three positions become lazily-evaluated code objects under PEP 649 (3.14+),
    # which makes := a SyntaxError there even though it is valid in ClassDef.bases etc.
    in_annotation_return_scope: bool = False
    # Postponed annotations from a preceding future import (Python 3.10+).
    future_annotations: bool = False
    # Nesting depth of FormattedValue.format_spec in the ancestor chain
    fstring_format_depth: int = 0
    # Nesting depth of FormattedValue.value in the ancestor chain
    fstring_value_depth: int = 0
    # A subscript target without an assigned value forbids starred indices
    # through nested tuples, but other expressions start their own context.
    in_ann_assign_subscript_slice: bool = False
    # Python 3.12 restricts lambdas and comprehensions in annotations of
    # generic definitions inside classes. Type parameters are generated first.
    in_typed_func_annotation_in_class: bool = False

    def copy(self) -> Context:
        new = Context.__new__(Context)
        new.__dict__ = self.__dict__.copy()
        return new


class NodeRef:
    __slots__ = ("parent", "position", "parent_attr_index", "node", "field_length", "target")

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
        # Selected length of the list field currently being generated.
        self.field_length: int | None = None

    def place(self, value: GeneratedValue) -> None:
        """Store a value at this reference before generating its children."""
        if self.parent is not None:
            owner = self.parent.node
            _, attr = self.position
            if self.parent_attr_index is None:
                setattr(owner, attr, value)
            else:
                getattr(owner, attr).append(value)
        self.node = value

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
    "Name", "MatchValue", "MatchSingleton", "Constant", "MatchAs", "Pass"
)


@lru_cache
def _weighted_options(options: tuple[str, ...], stop: bool) -> tuple[str, ...]:
    """Prefer a terminal at the growth limit, otherwise apply sampling weights."""
    if len(options) == 1:
        return options
    if stop:
        for name in _terminal_preferences:
            if name in options:
                return (name,)
    return tuple(
        name for name in options for _ in range(_child_weights.get(name, 1))
    )


class AstGenerator:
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

    def check_child(
        self, node: NodeRef, child_name: str, context: Context
    ) -> None:
        """Raise Invalid if this alternative violates a contextual rule."""
        raise NotImplementedError

    def min_attr_length(self, type_name: str, attr_name: str) -> int:
        return 0

    def attr_length_bounds(
        self, node: NodeRef, attr_name: str, context: Context | None
    ) -> tuple[int, int | None]:
        if isinstance(node.node, ast.arguments) and attr_name == "defaults":
            return 0, len(node.node.posonlyargs) + len(node.node.args)
        return self.min_attr_length(type(node.node).__name__, attr_name), None

    def use(self, condition: bool = True) -> bool:
        """Apply a restriction unless the valid-source search disables it.

        Restrictions include child types, placements and builtin values.
        The probe generator returns False for exactly one reachable decision
        per run, then tests whether the resulting source is valid Python but
        rejected by the checker. False conditions consume no probe slot.
        """
        return condition

    def context_before(
        self, context: Context, child: NodeRef, field: Field
    ) -> Context:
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
        attr_length: Callable[[str], int],
    ) -> bool:
        """Return True if the field will be completed later."""
        return False

    def choose_list_length(
        self,
        node: NodeRef,
        attrs: tuple[str, ...],
        context: Context,
        stop: bool,
        minimum: int,
        maximum: int | None,
    ) -> int:
        attr = attrs[0]
        if isinstance(node.node, ast.arguments) and attr == "defaults":
            # Keep every number of trailing positional defaults equally likely.
            assert maximum is not None
            return self.rand.randint(minimum, maximum)
        if stop or maximum == minimum:
            return minimum

        if isinstance(node.node, ast.Module) and attr == "body":
            # The module still has 20 statements on average.
            stop_probability = 1 / 21
        else:
            stop_probability = min(0.30 + 0.03 * node.depth(), 0.60)
        # Draw the number of additions before the first stop.
        extra = int(log1p(-self.rand.random()) / log1p(-stop_probability))
        length = minimum + extra
        return length if maximum is None else min(length, maximum)

    def prepare_node(
        self,
        node: NodeRef,
        context: Context,
        attr_length: Callable[[str], int],
    ) -> None:
        """Plan child constraints for nodes with fields."""

    def allowed_placements(
        self, child: NodeRef, context: Context
    ) -> tuple[Placement, ...]:
        """Return the allowed placements for an optional field."""
        return (Placement.NONE, Placement.CHILD)

    def choose_placement(self, child: NodeRef, context: Context) -> Placement:
        placements = self.allowed_placements(child, context)
        if len(placements) == 1:
            return placements[0]
        return self.rand.choice(placements)

    def prepare_optional_child(self, child: NodeRef, context: Context) -> bool:
        """Return whether to generate the child, recording the choice first."""
        return self.choose_placement(child, context) is Placement.CHILD

    def generate_NodeType(
        self,
        node: NodeRef,
        info: NodeType,
        depth: int,
        stop: bool,
        context: Context,
    ) -> None:
        node.place(info.ast_type.__new__(info.ast_type))
        if not info.fields:
            return

        lengths: dict[str, int] | None = None

        def attr_length(attr: str) -> int:
            nonlocal lengths
            if lengths is None:
                lengths = {}

            # Linked fields share one decision, regardless of traversal order.
            attrs = info.linked_fields if attr in info.linked_fields else (attr,)
            attr = attrs[0]
            if attr not in lengths:
                minimum, maximum = self.attr_length_bounds(node, attr, context)
                if maximum is not None and maximum < minimum:
                    raise Invalid("No allowed list length")
                length = self.choose_list_length(
                    node, attrs, context, stop, minimum, maximum
                )
                if length < minimum or (maximum is not None and length > maximum):
                    raise Invalid(f"Invalid list length for {info.ast_type.__name__}.{attr}")
                lengths[attr] = length
            return lengths[attr]

        self.prepare_node(node, context, attr_length)

        for field in info.fields:
            if not self.defer_field(node, field, context, depth, attr_length):
                self.generate_field(node, field, context, depth, attr_length)

    def generate_field(
        self,
        node: NodeRef,
        field: Field,
        context: Context,
        depth: int,
        attr_length: Callable[[str], int],
    ) -> None:
        _, attr_name = field.position
        indices: range | tuple[None]
        if field.repeated:
            setattr(node.node, attr_name, [])
            length = attr_length(attr_name)
            node.field_length = length
            indices = range(length)
        else:
            node.field_length = None
            indices = (None,)

        for index in indices:
            child = NodeRef(node, field.position, index)
            child_context = self.context_before(context, child, field)
            if not field.optional or self.prepare_optional_child(child, child_context):
                self.generate_impl(child, field.info, depth, child_context)
            else:
                child.place(None)
            self.context_after(context, child_context, child)

    def allowed_child_types(
        self, node: NodeRef, ast_type_name: str, context: Context
    ) -> frozenset[str] | None:
        """Return the static constraints on a union, or None for no restriction."""
        return None

    def child_allowed(
        self, node: NodeRef, ast_type_name: str, child_name: str, context: Context
    ) -> bool:
        allowed = self.allowed_child_types(node, ast_type_name, context)
        if allowed is not None and child_name not in allowed:
            return False
        try:
            self.check_child(node, child_name, context)
        except Invalid:
            return False
        return True

    def _draw_child_type(self, options: tuple[str, ...], stop: bool) -> str:
        choices = _weighted_options(options, stop)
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
        options = info.candidates(allowed)
        while options:
            name = self._draw_child_type(options, stop)
            try:
                self.check_child(child, name, context)
                return name
            except Invalid:
                options = tuple(other for other in options if other != name)

        raise Invalid(f"No allowed alternatives for {info.name}")

    def builtin_values(
        self, child: NodeRef, context: Context
    ) -> Values[GeneratedValue] | None:
        """Value generation and validation for a constrained leaf field."""
        return None

    def generate_BuiltinNodeType(
        self,
        child: NodeRef,
        info: BuiltinNodeType,
        context: Context,
    ) -> None:
        values = self.builtin_values(child, context)
        if values is not None and self.use():
            value = values.generate(self.rand)
            assert values.accepts(value), "Value generator violated its own constraints"
            child.place(value)
            return

        result: str | int | float | bytes | bool | None
        if info.kind == "identifier":
            result = self.rand.choice(identifier_pool())
        elif info.kind == "int":
            result = self.rand.randint(0, 5)
        elif info.kind == "string":
            result = self.rand.choice(["some text", ""])
        elif info.kind == "constant":
            result = sample_constant(self.rand)

        else:
            assert False, "unknown kind: " + info.kind

        child.place(result)

    def generate_impl(
        self,
        child: NodeRef,
        info: NodeType | UnionNodeType | BuiltinNodeType,
        depth: int,
        context: Context,
    ) -> None:
        self.nodes += 1
        if isinstance(info, BuiltinNodeType):
            self.generate_BuiltinNodeType(child, info, context)
            return

        depth += 1
        stop = depth > self.depth_limit or self.nodes > self.node_limit
        if isinstance(info, UnionNodeType):
            name = self.choose_child_type(child, info, stop, context)
            info = info.options[name]
            # Both the union and its concrete member consume a growth step.
            self.nodes += 1
            depth += 1
            stop = depth > self.depth_limit or self.nodes > self.node_limit

        self.generate_NodeType(child, info, depth, stop, context)
