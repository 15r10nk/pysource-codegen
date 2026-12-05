from __future__ import annotations

import __future__
import ast
import math
import sys
from collections.abc import Iterable
from typing import Callable
from typing import ClassVar

from . import _blocks
from ._limits import f_string_expr_limit
from ._limits import f_string_format_limit
from ._limits import template_not_equal_parser_bug
from ._utils import arguments
from ._utils import interpolation_text_matches
from ._utils import only_firstone
from ._utils import unique_by
from ._utils import unparse
from ._utils import walk_childs_first
from ._utils import walk_function_nodes
from ._utils import walk_until
from pysource_codegen._generator import AstGenerator
from pysource_codegen._generator import Context
from pysource_codegen._generator import GeneratedValue
from pysource_codegen._generator import Invalid
from pysource_codegen._generator import NodeRef
from pysource_codegen._generator import Placement

py310plus = (3, 10) <= sys.version_info
py311plus = (3, 11) <= sys.version_info
py312plus = (3, 12) <= sys.version_info
py313plus = (3, 13) <= sys.version_info
py314plus = (3, 14) <= sys.version_info
py315plus = (3, 15) <= sys.version_info

comprehensions = ("GeneratorExp", "ListComp", "SetComp", "DictComp")


def _is_future_import(node: ast.AST) -> bool:
    # Before 3.13 CPython also treats relative __future__ imports as directives.
    return (
        isinstance(node, ast.ImportFrom)
        and node.module == "__future__"
        and (not py313plus or node.level == 0)
    )


# The expression grammar inside value patterns and mapping keys is deliberately
# small. Constant values are checked separately by the shared predicate below.
_pattern_children = {
    ("MatchValue", "value"): {"Attribute", "Constant", "UnaryOp", "BinOp"},
    ("MatchMapping", "keys"): {"Attribute", "Constant", "UnaryOp", "BinOp"},
    ("Attribute", "value"): {"Attribute", "Name"},
    ("UnaryOp", "op"): {"USub", "UAdd"} if py315plus else {"USub"},
    ("UnaryOp", "operand"): {"Constant"},
    ("BinOp", "left"): {"Constant", "UnaryOp"},
    ("BinOp", "op"): {"Add", "Sub"},
    ("BinOp", "right"): {"Constant"},
}


def _pattern_constant_allowed(value: object, node: NodeRef) -> bool:
    position = node.parent_signature()
    if position == ("UnaryOp", "operand"):
        assert node.parent is not None
        position = node.parent.parent_signature()
        numeric = True
    else:
        numeric = position[0] == "BinOp"
    real = (
        isinstance(value, (int, float))
        and type(value) in (int, float)
        and value >= 0
        and (value != 0 or math.copysign(1, value) > 0)
    )
    imaginary = (
        isinstance(value, complex)
        and type(value) is complex
        and value.real == 0
        and value.imag >= 0
        and math.copysign(1, value.real) > 0
        and math.copysign(1, value.imag) > 0
    )
    if position == ("BinOp", "left"):
        return real
    if position == ("BinOp", "right"):
        return imaginary
    if numeric:
        return real or imaginary
    return real or imaginary or type(value) in (str, bytes, bool, type(None))


InterpolationOrFormattedValue = (ast.FormattedValue,)
if sys.version_info >= (3, 14):
    InterpolationOrFormattedValue += (ast.Interpolation,)  # type: ignore


if sys.version_info >= (3, 14):
    JoinedStrOrTemplateStr: tuple[type[ast.JoinedStr] | type[ast.TemplateStr], ...] = (
        ast.JoinedStr,
        ast.TemplateStr,
    )
else:
    JoinedStrOrTemplateStr = (ast.JoinedStr,)


def all_args(args: ast.arguments) -> tuple[list[ast.arg], ...]:
    return (args.posonlyargs, args.args, args.kwonlyargs)


if sys.version_info >= (3, 10):

    def match_wildcard(node: ast.AST) -> bool:
        if isinstance(node, ast.MatchAs):
            return (
                node.pattern is None
                or match_wildcard(node.pattern)
                or node.name is None
            )
        if isinstance(node, ast.MatchOr):
            return any(match_wildcard(p) for p in node.patterns)

        # default: not a wildcard
        return False


class StdGenerator(AstGenerator):
    _child_dispatch: ClassVar[
        dict[
            str,
            Callable[
                [
                    StdGenerator,
                    NodeRef,
                    NodeRef,
                    NodeRef | None,
                    str,
                    str,
                    tuple[str, str],
                    Context,
                ],
                float | None,
            ],
        ]
    ]

    def use(self, condition: bool = True) -> bool:
        """
        Guards a post-generation fix-up step inside ``fix()``.

        Accepts an optional ``condition`` argument.  In normal generation this
        returns ``condition`` directly, so ``use(False)`` short-circuits a
        fix-up whose guard is already ``False`` without consuming a probe slot.

        During valid-source search (``tests.find_valid_source``) it is overridden so that it
        returns ``False`` exactly **once** per generation run *and only when
        ``condition`` is ``True``*, systematically skipping each reachable
        fix-up in turn.  The resulting AST is then:

        1. Passed to ``compile()`` — if it raises ``SyntaxError`` the skipped
           fix-up is load-bearing and the variant is discarded.
        2. If it compiles, ``is_valid_ast()`` (the ``AstChecker``) is run on it.
           If the checker returns ``False`` on a tree that *does* compile, a bug
           has been found: the checker wrongly rejects valid Python.  The source
           is saved as a new ``tests/valid_source_samples/`` entry.

        In other words, ``use(condition)`` turns every fix-up branch into a
        probe: skipping it once explores the space of "unfixed but still valid"
        ASTs that the normal generator would never produce, hunting for checker
        blind spots.  The ``condition`` argument prevents wasting probe slots on
        branches whose guard is already ``False``.
        """
        return condition

    def _planned_match_case_names(self, node: NodeRef) -> frozenset[str]:
        names = [f"name_{i}" for i in range(6)]
        self.rand.shuffle(names)
        return frozenset(names[: self.rand.randint(0, len(names))])

    def _pattern_bound_names(self, node: ast.AST | None) -> frozenset[str]:
        """Return captures, rejecting duplicate bindings and inconsistent ORs."""
        if sys.version_info < (3, 10) or node is None:
            return frozenset()

        if isinstance(node, ast.MatchOr):
            if len(node.patterns) < 2:
                raise Invalid("OR patterns require at least two alternatives")
            names = self._pattern_bound_names(node.patterns[0])
            if any(self._pattern_bound_names(p) != names for p in node.patterns[1:]):
                raise Invalid("OR alternatives bind different names")
            return names

        patterns: list[ast.AST] = []
        binding = None
        if isinstance(node, ast.MatchAs):
            patterns = [] if node.pattern is None else [node.pattern]
            binding = node.name
        elif isinstance(node, ast.MatchStar):
            binding = node.name
        elif isinstance(node, ast.MatchMapping):
            patterns = list(node.patterns)
            binding = node.rest
        elif isinstance(node, ast.MatchClass):
            patterns = [*node.patterns, *node.kwd_patterns]
        elif isinstance(node, ast.MatchSequence):
            patterns = list(node.patterns)

        used: set[str] = set()
        for pattern in patterns:
            captures = self._pattern_bound_names(pattern)
            if used & captures:
                raise Invalid("A pattern binds the same name more than once")
            used.update(captures)
        if binding is not None:
            if binding in used:
                raise Invalid("A pattern binds the same name more than once")
            used.add(binding)
        return frozenset(used)

    def _remaining_pattern_names(self, context: Context) -> frozenset[str]:
        return context.match_required_names - context.match_used_names

    def _add_match_used_names(self, context: Context, names: Iterable[str]) -> None:
        context.match_used_names = context.match_used_names | frozenset(names)

    def _is_match_binding_identifier(self, node: NodeRef) -> bool:
        return sys.version_info >= (3, 10) and (
            (node.parent_attr == "name" and isinstance(node.parent.node, ast.MatchAs))  # type: ignore[union-attr]
            or (
                node.parent_attr == "name"
                and isinstance(node.parent.node, ast.MatchStar)  # type: ignore[union-attr]
            )
            or (
                node.parent_attr == "rest"
                and isinstance(node.parent.node, ast.MatchMapping)  # type: ignore[union-attr]
            )
        )

    def _is_direct_match_or_alternative(self, node: NodeRef) -> bool:
        return (
            sys.version_info >= (3, 10)
            and node.parent is not None
            and node.parent_attr == "patterns"
            and isinstance(node.parent.node, ast.MatchOr)
        )

    def _match_or_slot_has_later_alternatives(
        self,
        node: NodeRef,
        context: Context,
    ) -> bool:
        return (
            self._is_direct_match_or_alternative(node)
            and node.parent_attr_index is not None
            and node.parent_attr_index < context.match_or_pattern_count - 1
        )

    def prepare_node(
        self,
        node: NodeRef,
        context: Context,
        attr_length: Callable[[str, bool], int],
        stop: bool,
    ) -> None:
        if not _blocks.prepare(node, context, attr_length, stop):
            raise Invalid("Compiler block limit exceeded")
        if sys.version_info < (3, 10):
            return
        value = node.node
        slots: list[tuple[str, int | None]] = []
        if isinstance(value, ast.MatchOr):
            context.match_or_pattern_count = attr_length("patterns", stop)
            context.match_or_required_names = self._remaining_pattern_names(context)
        elif isinstance(value, ast.MatchAs):
            slots = [("pattern", None), ("name", None)]
        elif isinstance(value, ast.MatchStar):
            slots = [("name", None)]
        elif isinstance(value, (ast.MatchSequence, ast.MatchMapping, ast.MatchClass)):
            attrs = (
                ("patterns", "kwd_patterns")
                if isinstance(value, ast.MatchClass)
                else ("patterns",)
            )
            for attr in attrs:
                slots.extend((attr, i) for i in range(attr_length(attr, stop)))
            if isinstance(value, ast.MatchMapping):
                slots.append(("rest", None))
        context.match_capture_slots = tuple(slots)

    def _choose_match_names(
        self,
        node: NodeRef,
        attr: str,
        index: int | None,
        remaining: frozenset[str],
        minimum: int,
        maximum: int,
    ) -> frozenset[str]:
        """Choose a capture subset; the caller validates it for both engines."""
        count = minimum if minimum == maximum else self.rand.randint(minimum, maximum)
        if count == len(remaining):
            return remaining
        if count == 0:
            return frozenset()
        return frozenset(self.rand.sample(sorted(remaining), count))

    def _split_required_match_names(
        self, context: Context, node: NodeRef, attr: str, index: int | None
    ) -> frozenset[str]:
        """Allocate captures without leaving later children unable to finish."""
        slot = (attr, index)
        if slot not in context.match_capture_slots:
            return frozenset()
        remaining = self._remaining_pattern_names(context)
        following = context.match_capture_slots[
            context.match_capture_slots.index(slot) + 1 :
        ]
        capacity = sum(
            1 if name in ("name", "rest") else len(remaining) for name, _ in following
        )
        minimum = max(0, len(remaining) - capacity)
        maximum = min(1, len(remaining)) if attr in ("name", "rest") else len(remaining)
        # A nonempty MatchAs.pattern requires its own target name as well.
        if attr == "pattern":
            maximum = max(0, len(remaining) - 1)
        if minimum > maximum:
            raise Invalid("Too many captures for the remaining fields")
        names = self._choose_match_names(node, attr, index, remaining, minimum, maximum)
        if not names <= remaining or not minimum <= len(names) <= maximum:
            raise Invalid("Capture allocation cannot satisfy the remaining fields")
        return names

    def allowed_placements(
        self,
        child: NodeRef,
        quantity: str,
        context: Context | None = None,
    ) -> tuple[Placement, ...]:
        placements = super().allowed_placements(child, quantity, context)
        if "?" not in quantity or context is None:
            return placements
        if (
            child.parent is not None
            and isinstance(child.parent.node, ast.ExceptHandler)
            and child.parent_attr == "name"
            and not _blocks.handler_name_allowed(context)
        ):
            return (Placement.NONE,)
        remaining = self._remaining_pattern_names(context)
        if self._is_match_binding_identifier(child):
            if remaining:
                return (Placement.CHILD,)
            if Placement.NONE not in placements:
                raise Invalid("A capture name is required after a nested pattern")
            return (Placement.NONE,)
        if (
            sys.version_info >= (3, 10)
            and child.parent is not None
            and isinstance(child.parent.node, ast.MatchAs)
            and child.parent_attr == "pattern"
        ):
            if remaining or self._match_or_slot_has_later_alternatives(
                child.parent, context
            ):
                return (Placement.CHILD,)
            # Without an enclosing capture name only a wildcard is possible.
            if not context.match_as_has_name:
                return (Placement.NONE,)
        return placements

    def generate_BuiltinNodeType(
        self,
        place,
        parent_node,
        info,
        ast_type_name: str,
        depth: int,
        stop: bool,
        context: Context,
    ) -> None:
        if (
            info.kind == "string"
            and parent_node.parent_signature() == ("Constant", "kind")
        ):
            place("u")
            return
        if (
            info.kind == "int"
            and parent_node is not None
            and parent_node.parent_signature() == ("comprehension", "is_async")
        ):
            place(self.rand.choice(_blocks.async_choices(context)))
            return
        if (
            info.kind == "identifier"
            and parent_node is not None
            and self._is_match_binding_identifier(parent_node)
        ):
            remaining = self._remaining_pattern_names(context)
            if remaining:
                place(sorted(remaining)[0])
                return
            raise Invalid
        if info.kind == "constant" and context.in_pattern_value:
            assert parent_node is not None and parent_node.parent is not None
            candidates = [
                None,
                True,
                False,
                "some const text",
                b"some bytes",
                self.rand.randint(0, 20),
                self.rand.uniform(0, 20),
                self.rand.randint(0, 20) * 1j,
            ]
            place(
                self.rand.choice(
                    [
                        value
                        for value in candidates
                        if _pattern_constant_allowed(value, parent_node.parent)
                    ]
                )
            )
            return
        super().generate_BuiltinNodeType(
            place, parent_node, info, ast_type_name, depth, stop, context
        )

    def probability_try(
        self, node: NodeRef, child_name: str, context: Context
    ) -> float:
        par = node.parent
        assert par is not None
        gpar = par.parent
        p_type = type(par.node).__name__
        p_attr = node.parent_attr
        p_info = (p_type, p_attr)

        if not _blocks.allowed(node, child_name, context):
            raise Invalid("Compiler block limit exceeded")

        if child_name in ("Store", "Del", "Load"):
            return 1

        child_method = self._child_dispatch.get(child_name)
        if child_method is not None:
            result = child_method(
                self, node, par, gpar, p_type, p_attr, p_info, context
            )
            if result is not None:
                return result

        # f-string structural exclusions
        if p_info == ("JoinedStr", "values") and child_name not in (
            "Constant",
            "FormattedValue",
        ):
            raise Invalid

        if 0:
            if (
                not py312plus
                and p_info == ("FormattedValue", "value")
                and child_name != "Constant"
            ):
                # TODO: WHY?
                raise Invalid

        if p_info == ("FormattedValue", "format_spec") and child_name != "JoinedStr":
            raise Invalid

        if context.in_delete_target and child_name not in (
            "Name",
            "Attribute",
            "Subscript",
            "List",
            "Tuple",
        ):
            raise Invalid

        assign_target = ("Subscript", "Attribute", "Name", "Starred", "List", "Tuple")

        if context.in_store_target and child_name not in assign_target:
            raise Invalid

        if p_info == ("AnnAssign", "target"):
            if child_name not in ("Name", "Attribute", "Subscript"):
                raise Invalid

        if p_info == ("NamedExpr", "target") and child_name != "Name":
            raise Invalid

        if context.in_pattern_value and child_name not in _pattern_children.get(
            p_info, ()
        ):
            raise Invalid

        if context.in_match_class_cls:
            if child_name not in ("Name", "Attribute"):
                raise Invalid

        # type alias
        if py312plus:
            if p_info == ("TypeAlias", "name") and child_name != "Name":
                raise Invalid

        if sys.version_info >= (3, 14):
            if p_info == ("TemplateStr", "values") and child_name not in (
                "Interpolation",
                "Constant",
            ):
                raise Invalid

            if p_info == ("Interpolation", "format_spec") and child_name != "JoinedStr":
                raise Invalid

        return 1

    def probability_try_AsyncFor(
        self,
        node: NodeRef,
        par: NodeRef,
        gpar: NodeRef | None,
        p_type: str,
        p_attr: str,
        p_info: tuple[str, str],
        context: Context,
    ) -> float | None:
        if not context.can_await:
            raise Invalid
        return None

    def probability_try_AsyncWith(
        self,
        node: NodeRef,
        par: NodeRef,
        gpar: NodeRef | None,
        p_type: str,
        p_attr: str,
        p_info: tuple[str, str],
        context: Context,
    ) -> float | None:
        if not context.can_await:
            raise Invalid
        return None

    def probability_try_Await(
        self,
        node: NodeRef,
        par: NodeRef,
        gpar: NodeRef | None,
        p_type: str,
        p_attr: str,
        p_info: tuple[str, str],
        context: Context,
    ) -> float | None:
        if not context.can_await:
            raise Invalid
        if context.future_annotations and (
            context.in_annotation_return_scope or context.in_ann_assign_annotation
        ):
            raise Invalid
        return None

    def probability_try_Break(
        self,
        node: NodeRef,
        par: NodeRef,
        gpar: NodeRef | None,
        p_type: str,
        p_attr: str,
        p_info: tuple[str, str],
        context: Context,
    ) -> float | None:
        if not context.in_loop:
            raise Invalid
        return None

    def probability_try_Continue(
        self,
        node: NodeRef,
        par: NodeRef,
        gpar: NodeRef | None,
        p_type: str,
        p_attr: str,
        p_info: tuple[str, str],
        context: Context,
    ) -> float | None:
        if not context.in_loop:
            raise Invalid
        return None

    def probability_try_DictComp(
        self,
        node: NodeRef,
        par: NodeRef,
        gpar: NodeRef | None,
        p_type: str,
        p_attr: str,
        p_info: tuple[str, str],
        context: Context,
    ) -> float | None:
        if (
            py312plus
            and sys.version_info < (3, 13)
            and (
                context.in_typed_func_annotation_in_class
                or (context.in_type_scope and context.in_class_not_function)
            )
        ):
            # SyntaxError('Cannot use comprehension in annotation scope within class scope')
            raise Invalid
        return None

    def probability_try_Expr(
        self,
        node: NodeRef,
        par: NodeRef,
        gpar: NodeRef | None,
        p_type: str,
        p_attr: str,
        p_info: tuple[str, str],
        context: Context,
    ) -> float | None:
        return 30

    def probability_try_ExtSlice(
        self,
        node: NodeRef,
        par: NodeRef,
        gpar: NodeRef | None,
        p_type: str,
        p_attr: str,
        p_info: tuple[str, str],
        context: Context,
    ) -> float | None:
        if p_info == ("ExtSlice", "dims"):
            # SystemError('extended slice invalid in nested slice')
            raise Invalid
        return None

    def probability_try_FormattedValue(
        self,
        node: NodeRef,
        par: NodeRef,
        gpar: NodeRef | None,
        p_type: str,
        p_attr: str,
        p_info: tuple[str, str],
        context: Context,
    ) -> float | None:
        if p_type != "JoinedStr":
            # TODO: doc says this should be valid, maybe a bug in the python doc
            # see https://github.com/python/cpython/issues/111257
            raise Invalid
        return None

    def probability_try_GeneratorExp(
        self,
        node: NodeRef,
        par: NodeRef,
        gpar: NodeRef | None,
        p_type: str,
        p_attr: str,
        p_info: tuple[str, str],
        context: Context,
    ) -> float | None:
        if (
            py312plus
            and sys.version_info < (3, 13)
            and (
                context.in_typed_func_annotation_in_class
                or (context.in_type_scope and context.in_class_not_function)
            )
        ):
            # SyntaxError('Cannot use comprehension in annotation scope within class scope')
            raise Invalid
        return None

    def probability_try_Interpolation(
        self,
        node: NodeRef,
        par: NodeRef,
        gpar: NodeRef | None,
        p_type: str,
        p_attr: str,
        p_info: tuple[str, str],
        context: Context,
    ) -> float | None:
        if sys.version_info >= (3, 14) and p_type != "TemplateStr":
            raise Invalid
        return None

    def probability_try_JoinedStr(
        self,
        node: NodeRef,
        par: NodeRef,
        gpar: NodeRef | None,
        p_type: str,
        p_attr: str,
        p_info: tuple[str, str],
        context: Context,
    ) -> float | None:
        if (
            context.fstring_format_depth > f_string_format_limit
            or context.fstring_value_depth > f_string_expr_limit
        ):
            raise Invalid
        return None

    def probability_try_Lambda(
        self,
        node: NodeRef,
        par: NodeRef,
        gpar: NodeRef | None,
        p_type: str,
        p_attr: str,
        p_info: tuple[str, str],
        context: Context,
    ) -> float | None:
        if (
            py312plus
            and sys.version_info < (3, 13)
            and (
                context.in_type_alias_in_class
                or context.in_typed_func_annotation_in_class
                or (context.in_type_scope and context.in_class_not_function)
            )
        ):
            # SyntaxError('Cannot use lambda in annotation scope within class scope')
            raise Invalid
        return None

    def probability_try_List(
        self,
        node: NodeRef,
        par: NodeRef,
        gpar: NodeRef | None,
        p_type: str,
        p_attr: str,
        p_info: tuple[str, str],
        context: Context,
    ) -> float | None:
        if p_info in (("AugAssign", "target"), ("AnnAssign", "target")):
            raise Invalid
        return None

    def probability_try_ListComp(
        self,
        node: NodeRef,
        par: NodeRef,
        gpar: NodeRef | None,
        p_type: str,
        p_attr: str,
        p_info: tuple[str, str],
        context: Context,
    ) -> float | None:
        if (
            py312plus
            and sys.version_info < (3, 13)
            and (
                context.in_typed_func_annotation_in_class
                or (context.in_type_scope and context.in_class_not_function)
            )
        ):
            # SyntaxError('Cannot use comprehension in annotation scope within class scope')
            raise Invalid
        return None

    def probability_try_MatchStar(
        self,
        node: NodeRef,
        par: NodeRef,
        gpar: NodeRef | None,
        p_type: str,
        p_attr: str,
        p_info: tuple[str, str],
        context: Context,
    ) -> float | None:
        if sys.version_info < (3, 10):
            raise Invalid
        if not isinstance(par.node, ast.MatchSequence):
            raise Invalid
        # Removing another star later could discard its assigned captures.
        if any(isinstance(pattern, ast.MatchStar) for pattern in par.node.patterns):
            raise Invalid
        if len(self._remaining_pattern_names(context)) > 1:
            raise Invalid
        return None

    def probability_try_MatchSingleton(
        self,
        node: NodeRef,
        par: NodeRef,
        gpar: NodeRef | None,
        p_type: str,
        p_attr: str,
        p_info: tuple[str, str],
        context: Context,
    ) -> float | None:
        if self._remaining_pattern_names(context):
            raise Invalid
        return None

    def probability_try_MatchValue(
        self,
        node: NodeRef,
        par: NodeRef,
        gpar: NodeRef | None,
        p_type: str,
        p_attr: str,
        p_info: tuple[str, str],
        context: Context,
    ) -> float | None:
        if self._remaining_pattern_names(context):
            raise Invalid
        return None

    def probability_try_MatchOr(
        self,
        node: NodeRef,
        par: NodeRef,
        gpar: NodeRef | None,
        p_type: str,
        p_attr: str,
        p_info: tuple[str, str],
        context: Context,
    ) -> float | None:
        return None

    def probability_try_MatchAs(
        self,
        node: NodeRef,
        par: NodeRef,
        gpar: NodeRef | None,
        p_type: str,
        p_attr: str,
        p_info: tuple[str, str],
        context: Context,
    ) -> float | None:
        if (
            context.in_match_or_pattern
            and not self._remaining_pattern_names(context)
            and self._match_or_slot_has_later_alternatives(node, context)
        ):
            raise Invalid
        return None

    def probability_try_NamedExpr(
        self,
        node: NodeRef,
        par: NodeRef,
        gpar: NodeRef | None,
        p_type: str,
        p_attr: str,
        p_info: tuple[str, str],
        context: Context,
    ) -> float | None:
        if context.in_comprehension_iter:
            raise Invalid
        if context.in_comprehension and context.in_class_not_function:
            # SyntaxError: assignment expression within a comprehension cannot be used in a class body
            raise Invalid
        if py312plus and (
            context.in_type_scope or context.in_comprehension_in_type_scope
        ):
            # SyntaxError in type scopes (TypeAlias.value, TypeVar.bound, type-param
            # default_value): the lazy evaluation context has no enclosing function
            # frame to assign the walrus target into.
            # Also forbidden when the walrus is inside a comprehension that is itself
            # nested in a type scope: walrus escapes the comprehension boundary, so it
            # would still target the type scope (which has no function frame).
            raise Invalid
        if (py314plus or context.future_annotations) and (
            context.in_annotation_return_scope or context.in_ann_assign_annotation
        ):
            # Lazy (3.14+) and postponed annotations forbid := directly in
            # arg.annotation / returns / AnnAssign.annotation.
            # ClassDef.bases/keywords are still eager, so walrus is allowed there.
            raise Invalid
        return None

    def probability_try_NonLocal(
        self,
        node: NodeRef,
        par: NodeRef,
        gpar: NodeRef | None,
        p_type: str,
        p_attr: str,
        p_info: tuple[str, str],
        context: Context,
    ) -> float | None:
        if p_info == ("Module", "body"):
            raise Invalid
        return None

    def probability_try_Nonlocal(
        self,
        node: NodeRef,
        par: NodeRef,
        gpar: NodeRef | None,
        p_type: str,
        p_attr: str,
        p_info: tuple[str, str],
        context: Context,
    ) -> float | None:
        # function statements
        if not context.in_function_or_class:
            raise Invalid
        return None

    def probability_try_Return(
        self,
        node: NodeRef,
        par: NodeRef,
        gpar: NodeRef | None,
        p_type: str,
        p_attr: str,
        p_info: tuple[str, str],
        context: Context,
    ) -> float | None:
        if not context.in_function:
            raise Invalid
        if context.in_trystar_handler:
            # SyntaxError: 'break', 'continue' and 'return' cannot appear in an except* block
            raise Invalid
        return None

    def probability_try_SetComp(
        self,
        node: NodeRef,
        par: NodeRef,
        gpar: NodeRef | None,
        p_type: str,
        p_attr: str,
        p_info: tuple[str, str],
        context: Context,
    ) -> float | None:
        if (
            py312plus
            and sys.version_info < (3, 13)
            and (
                context.in_typed_func_annotation_in_class
                or (context.in_type_scope and context.in_class_not_function)
            )
        ):
            # SyntaxError('Cannot use comprehension in annotation scope within class scope')
            raise Invalid
        return None

    def probability_try_Slice(
        self,
        node: NodeRef,
        par: NodeRef,
        gpar: NodeRef | None,
        p_type: str,
        p_attr: str,
        p_info: tuple[str, str],
        context: Context,
    ) -> float | None:
        if not (
            p_info == ("Subscript", "slice")
            or (
                p_info == ("Tuple", "elts")
                and gpar is not None
                and (type(gpar.node).__name__, par.parent_attr) == ("Subscript", "slice")  # type: ignore[union-attr]
            )
            or p_info == ("ExtSlice", "dims")
            # On 3.8, ExtSlice.dims may contain Slice: e.g. a[:, :] parses as
            # ExtSlice(dims=[Slice(), Slice()]).
        ):
            raise Invalid
        return None

    def probability_try_Starred(
        self,
        node: NodeRef,
        par: NodeRef,
        gpar: NodeRef | None,
        p_type: str,
        p_attr: str,
        p_info: tuple[str, str],
        context: Context,
    ) -> float | None:
        # py311+: *args can have a TypeVarTuple annotation: def f(*x: *Ts)
        if (
            py311plus
            and p_info == ("arg", "annotation")
            and par.parent_attr == "vararg"
        ):
            return None
        # py3.13+: TypeVarTuple default_value is a Starred expression: def f[*Ts = *int]()
        if py313plus and p_info == ("TypeVarTuple", "default_value"):
            return None
        # py3.15+: starred expressions are allowed as comprehension elements
        # (e.g. {*x for x in y}, [*x for x in y], (*x for x in y)) — but NOT
        # in DictComp.key or DictComp.value.
        if py315plus and p_info in (
            ("SetComp", "elt"),
            ("ListComp", "elt"),
            ("GeneratorExp", "elt"),
        ):
            return None
        if p_info not in (
            ("Tuple", "elts"),
            ("Call", "args"),
            ("List", "elts"),
            ("Set", "elts"),
            ("ClassDef", "bases"),
        ):
            raise Invalid
        if (
            not py311plus
            and p_info == ("Tuple", "elts")
            and gpar is not None
            and (type(gpar.node).__name__, par.parent_attr) == ("Subscript", "slice")
        ):
            # Unpacking directly in a subscript requires Python 3.11.
            # A nested tuple, as in a[(*items,)], is still allowed.
            raise Invalid
        if context.in_ann_assign_target:
            # TODO this might be a cpython bug
            raise Invalid
        if py311plus and context.in_ann_assign_subscript_slice:
            # SyntaxError: can't use starred expression here
            # On py311+ `a[*x,] = y` is valid but `a[*x,]: T` is not.
            raise Invalid
        return None

    def probability_try_Tuple(
        self,
        node: NodeRef,
        par: NodeRef,
        gpar: NodeRef | None,
        p_type: str,
        p_attr: str,
        p_info: tuple[str, str],
        context: Context,
    ) -> float | None:
        if p_info in (("AugAssign", "target"), ("AnnAssign", "target")):
            raise Invalid
        return None

    def probability_try_Yield(
        self,
        node: NodeRef,
        par: NodeRef,
        gpar: NodeRef | None,
        p_type: str,
        p_attr: str,
        p_info: tuple[str, str],
        context: Context,
    ) -> float | None:
        if not context.in_function:
            raise Invalid
        if context.in_comprehension_scope:
            # SyntaxError: 'yield' inside list comprehension
            raise Invalid
        if py312plus and context.in_type_scope:
            # SyntaxError in type scopes (TypeAlias.value, TypeVar.bound, type-param
            # default_value): no generator function frame exists to yield from.
            raise Invalid
        if (py314plus or context.future_annotations) and (
            context.in_annotation_return_scope or context.in_ann_assign_annotation
        ):
            # Lazy (3.14+) and postponed annotations forbid yield directly in
            # arg.annotation / returns / AnnAssign.annotation.
            # ClassDef.bases/keywords are still eagerly evaluated, so yield is allowed.
            raise Invalid
        return None

    def probability_try_YieldFrom(
        self,
        node: NodeRef,
        par: NodeRef,
        gpar: NodeRef | None,
        p_type: str,
        p_attr: str,
        p_info: tuple[str, str],
        context: Context,
    ) -> float | None:
        if not context.in_function:
            raise Invalid
        if context.can_await:
            # yield from is a SyntaxError in async functions, EXCEPT inside
            # AnnAssign.annotation on <3.14 where annotations are evaluated in
            # the function's own scope.  (arg.annotation / returns are evaluated
            # in the enclosing scope, so yield from is invalid there even when
            # the enclosing scope is async — handled by in_annotation_return_scope
            # which prevents in_function from being True for those positions.)
            if not (not py314plus and context.in_ann_assign_annotation):
                raise Invalid
        if context.in_comprehension_scope:
            # SyntaxError: 'yield' inside list comprehension
            raise Invalid
        if py312plus and context.in_type_scope:
            # SyntaxError in type scopes (TypeAlias.value, TypeVar.bound, type-param
            # default_value): no generator function frame exists for yield from.
            raise Invalid
        if (py314plus or context.future_annotations) and (
            context.in_annotation_return_scope or context.in_ann_assign_annotation
        ):
            # Lazy (3.14+) and postponed annotations forbid yield from directly
            # in arg.annotation / returns / AnnAssign.annotation.
            # ClassDef.bases/keywords are still eagerly evaluated, so yield from is allowed.
            raise Invalid
        return None

    def context_before(
        self, context: Context, node: NodeRef, attr: str, index: int | None
    ) -> Context:
        node_type = type(node.node).__name__
        is_function_def = node_type in ("FunctionDef", "AsyncFunctionDef", "Lambda")
        ctx = context.copy()
        if (node_type, attr) == ("comprehension", "iter"):
            ctx.in_comprehension_iter = True
        if node_type == "MatchAs":
            ctx.match_as_has_name = bool(self._remaining_pattern_names(context))

        if py310plus and (node_type, attr) == ("match_case", "pattern"):
            names = self._planned_match_case_names(node)
            ctx.match_required_names = names
            ctx.match_used_names = frozenset()
            ctx.in_match_or_pattern = False
            ctx.match_or_required_names = frozenset()
            ctx.in_match_case_pattern = True
        elif context.in_match_case_pattern:
            if node_type == "MatchOr" and attr == "patterns":
                ctx.match_required_names = context.match_or_required_names
                ctx.match_used_names = frozenset()
                ctx.in_match_or_pattern = True
                ctx.match_or_required_names = frozenset()
                ctx.in_match_case_pattern = True
            elif (node_type, attr) == ("MatchClass", "cls"):
                ctx.match_required_names = frozenset()
                ctx.match_used_names = frozenset()
                ctx.in_match_or_pattern = context.in_match_or_pattern
                ctx.match_or_required_names = frozenset()
                ctx.in_match_case_pattern = True
            elif node_type in (
                "MatchAs",
                "MatchStar",
                "MatchMapping",
                "MatchSequence",
                "MatchClass",
            ):
                ctx.match_required_names = self._split_required_match_names(
                    context, node, attr, index
                )
                ctx.match_used_names = frozenset()
                ctx.in_match_or_pattern = context.in_match_or_pattern
                ctx.match_or_required_names = frozenset()
                ctx.in_match_case_pattern = True

        # --- can_await ---
        # True exactly in child positions where an Await expression can be used.
        # Besides async function bodies, GeneratorExp has two implicit async-capable
        # scopes: its elt and the inner comprehension scope (ifs and non-first iter).
        is_generator_exp_inner_scope = (
            node_type == "comprehension"
            and node.parent is not None
            and type(node.parent.node).__name__ == "GeneratorExp"
            and (
                attr == "ifs"
                or (
                    attr == "iter"
                    and node.parent_attr_index is not None
                    and node.parent_attr_index > 0
                )
            )
        )
        is_function_annassign_annotation = (
            not py314plus
            and context.in_function
            and (node_type, attr) == ("AnnAssign", "annotation")
        )
        if (
            (node_type, attr)
            in (
                ("AsyncFunctionDef", "body"),
                ("GeneratorExp", "elt"),
            )
            or is_generator_exp_inner_scope
            or is_function_annassign_annotation
        ):
            ctx.can_await = True
        elif (
            (attr == "body" and node_type in ("FunctionDef", "Lambda", "ClassDef"))
            or (node_type, attr)
            in (
                ("TypeAlias", "value"),
                ("TypeVar", "bound"),
                ("TypeVar", "default_value"),
                ("TypeVarTuple", "default_value"),
                ("ParamSpec", "default_value"),
            )
            or (
                py314plus
                and (node_type, attr)
                in (
                    ("FunctionDef", "returns"),
                    ("AsyncFunctionDef", "returns"),
                    ("arg", "annotation"),
                    ("AnnAssign", "annotation"),
                )
            )
            # DictComp/SetComp/ListComp each create their own implicit function scope.
            # If can_await came from GeneratorExp.elt (not from an async function or
            # a pre-3.14 function AnnAssign.annotation), it must not flow into these
            # nested scopes on Python <3.11.
            or (
                ctx.can_await
                and not context.in_async_context
                and not context.in_ann_assign_annotation
                and not context.in_comprehension_in_ann_assign_annotation
                and not py311plus
                and node_type in ("DictComp", "SetComp", "ListComp")
            )
        ):
            ctx.can_await = False

        # --- in_async_context (stricter: only AsyncFunctionDef.body activates) ---
        if node_type == "AsyncFunctionDef" and attr == "body":
            ctx.in_async_context = True
        elif node_type in ("FunctionDef", "Lambda", "ClassDef", "TypeAlias"):
            ctx.in_async_context = False
        elif (node_type, attr) in (
            ("AsyncFunctionDef", "returns"),
            ("arg", "annotation"),
            ("TypeVar", "bound"),
            ("TypeVar", "default_value"),
            ("TypeVarTuple", "default_value"),
            ("ParamSpec", "default_value"),
        ):
            ctx.in_async_context = False
        elif py314plus and (node_type, attr) == ("AnnAssign", "annotation"):
            # PEP 649 (3.14+): AnnAssign.annotation is a lazy code object,
            # not evaluated in the surrounding async scope.
            ctx.in_async_context = False
        elif not py311plus and node_type in comprehensions:
            ctx.in_async_context = False

        # Loop jumps cannot cross an except* boundary. Loops inside the handler
        # establish their own valid break/continue targets.
        if attr == "body" and node_type in ("For", "While", "AsyncFor"):
            ctx.in_loop = True
        elif (node_type, attr) == ("TryStar", "handlers"):
            ctx.in_loop = False
        elif attr == "body" and node_type in (
            "FunctionDef",
            "Lambda",
            "AsyncFunctionDef",
            "ClassDef",
        ):
            ctx.in_loop = False

        # --- in_function: inside FunctionDef/AsyncFunctionDef/Lambda body, reset at ClassDef.body ---
        if attr == "body" and is_function_def:
            ctx.in_function = True
        elif attr == "body" and node_type == "ClassDef":
            ctx.in_function = False

        # --- in_function_or_class: inside any function/lambda/class body ---
        if attr == "body" and node_type in (
            "FunctionDef",
            "AsyncFunctionDef",
            "Lambda",
            "ClassDef",
        ):
            ctx.in_function_or_class = True

        # --- in_finally: inside Try.finalbody / TryStar.finalbody, reset at function boundary ---
        if attr == "finalbody" and node_type in ("Try", "TryStar"):
            ctx.in_finally = True
        elif attr == "body" and is_function_def:
            ctx.in_finally = False

        # --- in_trystar_handler: inside TryStar.handlers, reset at function boundary ---
        if attr == "handlers" and node_type == "TryStar":
            ctx.in_trystar_handler = True
        elif attr == "body" and is_function_def:
            ctx.in_trystar_handler = False

        # Pattern expressions contain only attributes and numeric literals.
        if (node_type, attr) in (("MatchValue", "value"), ("MatchMapping", "keys")):
            ctx.in_pattern_value = True

        # --- in_match_class_cls: inside MatchClass.cls (propagates through Attribute.value chain) ---
        ctx.in_match_class_cls = (node_type == "MatchClass" and attr == "cls") or (
            ctx.in_match_class_cls and node_type == "Attribute" and attr == "value"
        )

        # --- in_comprehension: inside any comprehension node ---
        if node_type in comprehensions:
            ctx.in_comprehension = True
        elif attr == "body" and (is_function_def or node_type == "ClassDef"):
            # Defaults and annotations are evaluated in the enclosing context.
            ctx.in_comprehension = False

        if node_type in comprehensions and attr != "generators":
            ctx.in_comprehension_scope = True
        elif node_type == "comprehension" and not (
            attr == "iter" and node.parent_attr_index == 0
        ):
            ctx.in_comprehension_scope = True
        elif attr == "body" and (is_function_def or node_type == "ClassDef"):
            ctx.in_comprehension_scope = False

        # --- in_class_not_function: inside ClassDef.body but not nested function/lambda ---
        # Note: only clear on .body entry, not on decorator_list/args/returns which are
        # evaluated in the outer (class) scope, not the function scope.
        if attr == "body" and node_type == "ClassDef":
            ctx.in_class_not_function = True
        elif attr == "body" and is_function_def:
            ctx.in_class_not_function = False

        # --- in_annotation_scope: broad set of annotation-like positions —
        #     ClassDef.bases/keywords, returns, arg.annotation, TypeAlias.value,
        #     TypeVar.bound, and type-param default_value (3.13+).
        #     This is a superset of in_annotation_return_scope and in_type_scope.
        #     Rules should prefer the narrower flags rather than this broad flag. ---
        if (node_type, attr) in (
            ("ClassDef", "bases"),
            ("ClassDef", "keywords"),
            ("FunctionDef", "returns"),
            ("AsyncFunctionDef", "returns"),
            ("arg", "annotation"),
            ("TypeAlias", "value"),
            ("TypeVar", "bound"),
            # py3.13+: type param defaults also forbid walrus/yield/await
            ("TypeVar", "default_value"),
            ("TypeVarTuple", "default_value"),
            ("ParamSpec", "default_value"),
        ):
            ctx.in_annotation_scope = True
        elif (node_type, attr) in (
            ("GeneratorExp", "elt"),
            ("ListComp", "elt"),
            ("SetComp", "elt"),
            ("DictComp", "key"),
            ("DictComp", "value"),
        ) or (
            attr == "body"
            and node_type
            in (
                "FunctionDef",
                "AsyncFunctionDef",
                "Lambda",
                "ClassDef",
            )
        ):
            # All comprehensions create their own implicit function scope, so
            # annotation-scope restrictions from the surrounding code do not apply
            # inside their body (elt/key/value).
            ctx.in_annotation_scope = False

        # --- in_ann_assign_annotation: inside AnnAssign.annotation ---
        if node_type == "AnnAssign" and attr == "annotation":
            ctx.in_ann_assign_annotation = True
        elif (node_type, attr) in (
            ("GeneratorExp", "elt"),
            ("ListComp", "elt"),
            ("SetComp", "elt"),
            ("DictComp", "key"),
            ("DictComp", "value"),
        ) or (
            attr == "body"
            and node_type
            in (
                "FunctionDef",
                "AsyncFunctionDef",
                "Lambda",
            )
        ):
            ctx.in_ann_assign_annotation = False

        # --- in_type_alias_in_class: inside TypeAlias.value when also inside ClassDef.body ---
        if node_type == "TypeAlias" and attr == "value" and ctx.in_class_not_function:
            ctx.in_type_alias_in_class = True
        elif is_function_def:
            ctx.in_type_alias_in_class = False

        # --- in_typed_func_annotation_in_class: inside the annotation scope (returns /
        #     arg.annotation, bases, keywords) of a type-parameterized function or class
        #     inside a ClassDef.  Covers:
        #       - FunctionDef/AsyncFunctionDef.returns when the function has type_params
        #       - arg.annotation when the enclosing function has type_params
        #       - ClassDef.bases / ClassDef.keywords when the class has type_params
        #     Requires attr_order to generate type_params first so node.node.type_params
        #     is already populated when we visit those attrs.
        #     On 3.12 (not 3.13+), comprehensions and lambdas in these positions raise
        #     SyntaxError ("Cannot use comprehension/lambda in annotation scope within
        #     class scope").  See also: in_type_scope + in_class_not_function (covers
        #     TypeAlias.value and TypeVar.bound/default_value in class scope).
        #     Cleared at function/lambda/class body and comprehension elt/key/value
        #     boundaries (same clearing points as in_annotation_return_scope). ---
        if (
            (node_type, attr)
            in (
                ("FunctionDef", "returns"),
                ("AsyncFunctionDef", "returns"),
            )
            and ctx.in_class_not_function
            and getattr(node.node, "type_params", [])
        ):
            ctx.in_typed_func_annotation_in_class = True
        elif (
            (node_type, attr)
            in (
                ("ClassDef", "bases"),
                ("ClassDef", "keywords"),
            )
            and ctx.in_class_not_function
            and getattr(node.node, "type_params", [])
        ):
            ctx.in_typed_func_annotation_in_class = True
        elif (node_type, attr) == ("arg", "annotation") and ctx.in_class_not_function:
            # node.parent = arguments NodeRef, node.parent.parent = FunctionDef NodeRef.
            # attr_order guarantees type_params is generated before args, so
            # node.parent.parent.node.type_params is already populated here.
            parent = node.parent
            func_node = (
                parent.parent.node
                if parent is not None and parent.parent is not None
                else None
            )
            ctx.in_typed_func_annotation_in_class = bool(
                func_node is not None and getattr(func_node, "type_params", [])
            )
        elif (node_type, attr) in (
            ("GeneratorExp", "elt"),
            ("ListComp", "elt"),
            ("SetComp", "elt"),
            ("DictComp", "key"),
            ("DictComp", "value"),
        ) or (
            attr == "body"
            and node_type in ("FunctionDef", "AsyncFunctionDef", "Lambda", "ClassDef")
        ):
            ctx.in_typed_func_annotation_in_class = False

        ctx.in_ann_assign_target = node_type == "AnnAssign" and attr == "target"
        # Since attr_order generates AnnAssign.value before AnnAssign.target,
        # node.node.value is already set at this point.  Capture it so the
        # subscript-slice check below can allow Starred when value is present.
        if node_type == "AnnAssign" and attr == "target":
            ctx.ann_assign_has_value = getattr(node.node, "value", None) is not None

        # --- in_ann_assign_subscript_slice: inside the slice of a Subscript that is
        #     the AnnAssign.target.  Starred in a subscript slice is a SyntaxError on
        #     py311+ ONLY when the AnnAssign has no value (e.g. `a[*x,]: T` is invalid
        #     but `a[*x,]: T = v` compiles fine).  The flag is transparent through
        #     Tuple.elts / List.elts within the slice, but is cleared when a nested
        #     Subscript is encountered (that nested subscript is in Load context and its
        #     slice can freely contain Starred). ---
        if (node_type, attr) == ("Subscript", "slice") and context.in_ann_assign_target:
            # Restrict Starred only when the AnnAssign has no value.
            ctx.in_ann_assign_subscript_slice = not context.ann_assign_has_value
        elif (
            context.in_ann_assign_subscript_slice
            and node_type in ("Tuple", "List")
            and attr == "elts"
        ):
            pass  # transparent through Tuple/List elts within the slice
        else:
            ctx.in_ann_assign_subscript_slice = False

        # --- in_delete_target: inside Delete.targets, cleared once inside sub-expression ---
        if node_type == "Delete" and attr == "targets":
            ctx.in_delete_target = True
        elif ctx.in_delete_target and not (
            node_type in ("Tuple", "List") and attr == "elts"
        ):
            ctx.in_delete_target = False

        if node_type in ("Try", "TryStar") or (
            attr == "body"
            and node_type in ("FunctionDef", "AsyncFunctionDef", "ClassDef")
        ):
            ctx.in_lazy_import = False

        # --- in_type_scope: inside TypeAlias.value or TypeVar.bound or type_param default_value ---
        if (node_type, attr) in (
            ("TypeAlias", "value"),
            ("TypeVar", "bound"),
            # py3.13+: default_value has the same walrus/yield/await restrictions
            ("TypeVar", "default_value"),
            ("TypeVarTuple", "default_value"),
            ("ParamSpec", "default_value"),
        ):
            ctx.in_type_scope = True
        elif (node_type, attr) == ("GeneratorExp", "elt") or (
            attr == "body"
            and node_type
            in (
                "FunctionDef",
                "AsyncFunctionDef",
                "Lambda",
                "ClassDef",
            )
        ):
            ctx.in_type_scope = False

        # --- in_comprehension_in_type_scope: inside a comprehension that is nested inside a
        #     type scope (without an intervening function/class boundary).
        #     Walrus (:=) escapes comprehension scopes to the nearest enclosing non-comprehension
        #     scope; if that scope is a type scope (no function frame), it is a SyntaxError.
        #     Unlike in_type_scope, this flag is NOT cleared when entering GeneratorExp.elt,
        #     because walrus would still try to escape to the outer type scope.
        #     It IS cleared at function/lambda/class body boundaries. ---
        if node_type in comprehensions and (
            context.in_type_scope or context.in_comprehension_in_type_scope
        ):
            ctx.in_comprehension_in_type_scope = True
        elif attr == "body" and (is_function_def or node_type == "ClassDef"):
            # Defaults are evaluated in the surrounding comprehension/type scope.
            ctx.in_comprehension_in_type_scope = False

        # --- in_comprehension_in_ann_assign_annotation: inside a SetComp/ListComp/DictComp
        #     nested inside AnnAssign.annotation (without an intervening function/class/
        #     GeneratorExp boundary).  On py314+ the annotation is a non-async code object,
        #     so await inside a set/list/dict comprehension there raises "asynchronous
        #     comprehension outside of an asynchronous function".
        #     GeneratorExp is excluded: (await x for x in y) is an async generator
        #     expression, valid to create in any context (it is lazy). ---
        if node_type in ("SetComp", "ListComp", "DictComp") and (
            context.in_ann_assign_annotation
            or context.in_comprehension_in_ann_assign_annotation
        ):
            ctx.in_comprehension_in_ann_assign_annotation = True
        elif is_function_def or node_type in ("ClassDef", "GeneratorExp"):
            ctx.in_comprehension_in_ann_assign_annotation = False

        # --- in_comprehension_in_annotation_return_scope: inside a SetComp/ListComp/DictComp
        #     nested inside an annotation-return-scope position (arg.annotation,
        #     FunctionDef.returns, AsyncFunctionDef.returns) without an intervening
        #     function/class/GeneratorExp boundary.  Same reasoning as
        #     in_comprehension_in_ann_assign_annotation. ---
        if node_type in ("SetComp", "ListComp", "DictComp") and (
            context.in_annotation_return_scope
            or context.in_comprehension_in_annotation_return_scope
        ):
            ctx.in_comprehension_in_annotation_return_scope = True
        elif is_function_def or node_type in ("ClassDef", "GeneratorExp"):
            ctx.in_comprehension_in_annotation_return_scope = False

        # --- in_annotation_return_scope: subset of in_annotation_scope covering only the three positions
        #     that PEP 649 (3.14+) makes lazily-evaluated code objects: arg.annotation,
        #     FunctionDef.returns, AsyncFunctionDef.returns.  The walrus operator := becomes a
        #     SyntaxError specifically in these positions in 3.14+, while it is still valid in
        #     ClassDef.bases/keywords (eagerly evaluated) even though those are also annotation scopes. ---
        if (node_type, attr) in (
            ("arg", "annotation"),
            ("FunctionDef", "returns"),
            ("AsyncFunctionDef", "returns"),
        ):
            ctx.in_annotation_return_scope = True
        elif (node_type, attr) in (
            ("GeneratorExp", "elt"),
            ("ListComp", "elt"),
            ("SetComp", "elt"),
            ("DictComp", "key"),
            ("DictComp", "value"),
        ) or (
            attr == "body"
            and node_type
            in (
                "FunctionDef",
                "AsyncFunctionDef",
                "Lambda",
                "ClassDef",
            )
        ):
            ctx.in_annotation_return_scope = False

        # --- fstring_format_depth: count FormattedValue.format_spec ancestors ---
        if (node_type, attr) == ("FormattedValue", "format_spec"):
            ctx.fstring_format_depth += 1

        # --- fstring_value_depth: count FormattedValue.value ancestors ---
        if (node_type, attr) == ("FormattedValue", "value"):
            ctx.fstring_value_depth += 1

        # --- in_store_target: transparent through Tuple/List/Starred ---
        if (node_type, attr) in (
            ("For", "target"),
            ("AsyncFor", "target"),
            ("AnnAssign", "target"),
            ("AugAssign", "target"),
            ("Assign", "targets"),
            ("withitem", "optional_vars"),
            ("comprehension", "target"),
            ("NamedExpr", "target"),
            ("TypeAlias", "name"),
        ):
            ctx.in_store_target = True
        elif not (ctx.in_store_target and node_type in ("Tuple", "List", "Starred")):
            ctx.in_store_target = False

        if not _blocks.before(context, ctx, node, attr, index):
            raise Invalid("Compiler block limit exceeded")
        return ctx

    def context_after(
        self,
        context: Context,
        child_context: Context,
        node: NodeRef,
        attr: str,
        index: int | None,
        value,
    ) -> None:
        if (
            py310plus
            and isinstance(node.node, ast.Module)
            and attr == "body"
            and isinstance(value, ast.ImportFrom)
            and _is_future_import(value)
            and any(alias.name == "annotations" for alias in value.names)
        ):
            context.future_annotations = True
        if type(node.node).__name__ == "comprehension" and attr == "is_async" and value:
            if not _blocks.async_loop(context):
                raise Invalid("Compiler block limit exceeded")
        if not py310plus or not child_context.in_match_case_pattern:
            return

        if self._is_match_binding_identifier(node.new_child(value, attr, index)):
            if value is None:
                return
            if value not in child_context.match_required_names:
                raise Invalid(
                    f"{type(node.node).__name__}.{attr}={value!r} not in "
                    f"{child_context.match_required_names!r}"
                )
            self._add_match_used_names(child_context, (value,))

        if attr in ("pattern", "patterns", "kwd_patterns") and (
            (attr, index) in context.match_capture_slots
            or type(node.node).__name__ in ("MatchOr", "match_case")
        ):
            actual = self._pattern_bound_names(value)
            if actual != child_context.match_required_names:
                raise Invalid("Pattern does not bind its assigned capture names")
            child_context.match_used_names = actual

        context.match_required_names = (
            context.match_required_names | child_context.match_required_names
        )
        self._add_match_used_names(context, child_context.match_used_names)

    def fix(
        self, node: GeneratedValue, node_ref: NodeRef, context: Context
    ) -> GeneratedValue:
        if (
            node == "__debug__"
            and node_ref.parent_signature()
            in (
                ("FunctionDef", "name"),
                ("AsyncFunctionDef", "name"),
                ("ClassDef", "name"),
                ("arg", "arg"),
                ("alias", "asname"),
                ("ExceptHandler", "name"),
                ("keyword", "arg"),
                ("MatchAs", "name"),
                ("MatchStar", "name"),
                ("MatchMapping", "rest"),
                ("MatchClass", "kwd_attrs"),
                ("TypeVar", "name"),
                ("TypeVarTuple", "name"),
                ("ParamSpec", "name"),
            )
            and self.use()
        ):
            return "name_0"
        if (
            sys.version_info >= (3, 10)
            and isinstance(node, str)
            and node_ref.parent is not None
            and isinstance(node_ref.parent.node, ast.MatchClass)
            and node_ref.parent_attr == "kwd_attrs"
        ):
            # Resolve duplicates before their patterns receive capture budgets.
            assert node_ref.parent_attr_index is not None
            previous = node_ref.parent.node.kwd_attrs[: node_ref.parent_attr_index]
            unique = node
            suffix = 1
            while unique in previous:
                unique = f"{node}_{suffix}"
                suffix += 1
            return unique
        if not isinstance(node, ast.AST):
            return node

        p_attr = node_ref.parent_attr

        p_type = (
            type(node_ref.parent.node).__name__
            if node_ref.parent is not None and node_ref.parent.node is not None
            else ""
        )
        p_info = (p_type, p_attr)

        if context.in_pattern_value and isinstance(node, ast.Constant):
            if not _pattern_constant_allowed(node.value, node_ref) and self.use():
                raise Invalid("Invalid constant in a pattern literal")

        if p_info == ("MatchMapping", "keys"):
            # Attribute keys are resolved at runtime. Only literal values can be
            # deduplicated here; do so before allocating their captures.
            assert node_ref.parent is not None
            assert node_ref.parent_attr_index is not None
            previous_keys = getattr(node_ref.parent.node, "keys")[
                : node_ref.parent_attr_index
            ]
            previous_values = []
            for key in previous_keys:
                try:
                    previous_values.append(ast.literal_eval(key))
                except (ValueError, TypeError):
                    pass
            try:
                value = ast.literal_eval(node)
            except (ValueError, TypeError):
                pass
            else:
                if value in previous_values:
                    replacement = 0
                    while replacement in previous_values:
                        replacement += 1
                    node = ast.Constant(value=replacement)

        # type_comment fields are not preserved by ast.unparse (they are silently
        # dropped).  Any non-None value therefore makes the AST not round-trip
        # through unparse → parse, so we always force them to None.
        if hasattr(node, "type_comment"):
            setattr(node, "type_comment", None)

        if hasattr(ast, "ExtSlice") and isinstance(node, ast.ExtSlice) and self.use():
            # ExtSlice only round-trips when it has ≥2 dims AND at least one is a
            # Slice.  ast.parse(ast.unparse(…)) otherwise returns a different node
            # node kind:
            #   ExtSlice([Index(e)])        → unparse "a[e]"     → parse Index(e)
            #   ExtSlice([Slice(a,b)])      → unparse "a[a:b]"   → parse Slice(a,b)
            #   ExtSlice([Index(x),Index(y)])→ unparse "a[x, y]" → parse Index(Tuple)
            # Normalise to the canonical form so the generator never emits a tree
            # that is_valid_python would reject for this reason, and the checker
            # correctly marks such trees as invalid.
            dims = node.dims  # type: ignore[attr-defined]
            # A dim may be Index, Slice, or (illegally) a nested ExtSlice.
            # Only consider dims that are all ast.Index as "collapsible"; any
            # Slice or nested ExtSlice means we must keep the outer ExtSlice.
            all_index = all(isinstance(d, ast.Index) for d in dims)
            if len(dims) <= 1:
                # 0 dims: keep as Index(Tuple([])) → a[()]
                # 1 dim : unwrap the ExtSlice wrapper entirely
                if len(dims) == 0:
                    return ast.Index(value=ast.Tuple(elts=[], ctx=ast.Load()))  # type: ignore[attr-defined]
                return dims[0]  # Slice(…) or Index(e)
            if all_index:
                # ≥2 all-Index dims: ast.parse("a[x, y]") → Index(Tuple([x, y]))
                return ast.Index(  # type: ignore[attr-defined]
                    value=ast.Tuple(
                        elts=[d.value for d in dims],  # type: ignore[union-attr]
                        ctx=ast.Load(),
                    )
                )
            # ≥2 dims with at least one Slice (or nested ExtSlice): keep as-is.

        if isinstance(node, ast.ImportFrom):
            if self.use(node.level is None):
                # ast.parse always sets level to an int (never None); normalize
                # so the tree is stable after an unparse→parse round-trip.
                node.level = 0

            if self.use(
                node.module is None and (node.level is None or node.level == 0)
            ):
                node.level = 1

            if _is_future_import(node):
                header = p_info == ("Module", "body")
                if header:
                    assert node_ref.parent is not None
                    assert node_ref.parent_attr_index is not None
                    assert isinstance(node_ref.parent.node, ast.Module)
                    preceding_statements = node_ref.parent.node.body[
                        : node_ref.parent_attr_index
                    ]
                    for index, statement in enumerate(preceding_statements):
                        if (
                            index == 0
                            and isinstance(statement, ast.Expr)
                            and isinstance(statement.value, ast.Constant)
                            and isinstance(statement.value.value, str)
                        ):
                            continue
                        if not _is_future_import(statement):
                            header = False
                            break
                if self.use(
                    not header
                    or any(
                        alias.name not in __future__.all_feature_names
                        for alias in node.names
                    )
                ):
                    # Keep an ordinary import when it cannot be a compiler
                    # directive. Replay applies the same repair in the checker.
                    node.module = "_future"

        if sys.version_info >= (3, 15):
            if isinstance(node, (ast.ImportFrom, ast.Import)):
                if self.use():
                    node.is_lazy = int(bool(node.is_lazy))

                if self.use(node.is_lazy and not context.in_lazy_import):
                    node.is_lazy = 0

                if isinstance(node, ast.ImportFrom) and self.use(
                    node.is_lazy
                    and (
                        (not node.level and node.module == "__future__")
                        or any(alias.name == "*" for alias in node.names)
                    )
                ):
                    node.is_lazy = 0

        if isinstance(node, ast.ExceptHandler):
            if self.use(node.type is None):
                node.name = None

        if (
            isinstance(node, ast.AnnAssign)
            and not isinstance(node.target, ast.Name)
            and self.use()
        ):
            node.simple = 0

        if isinstance(node, ast.AnnAssign) and self.use():
            # ast.parse always sets simple to 0 or 1; normalize arbitrary ints
            # so the tree is stable after an unparse→parse round-trip.
            node.simple = int(bool(node.simple))

        if isinstance(node, ast.Constant):
            # Only strings can retain the legacy Unicode literal prefix.
            # Normalization must not depend on process-randomized hashes.
            if node.kind != "u" or not isinstance(node.value, str):
                node.kind = None

            if (
                not py312plus
                and context.fstring_value_depth > 0
                and isinstance(node.value, bytes)
                and "\\" in repr(node.value)
                and self.use()
            ):
                # On <3.12, backslashes are forbidden inside f-string expression
                # parts ({...}).  ast.unparse renders bytes constants via repr(),
                # which uses backslash escape sequences for non-printable or
                # non-ASCII bytes (e.g. b'\x00' → b'\x00').  Such a constant
                # inside a FormattedValue.value would produce e.g. f"{b'\x00'!s}"
                # which is a SyntaxError on <3.12.  Replace with a safe bytes
                # value whose repr() contains no backslash.
                node.value = b" "

            if (
                not py312plus
                and context.fstring_value_depth > 0
                and isinstance(node.value, str)
                and "\\" in repr(node.value)
                and self.use()
            ):
                # Same as the bytes case above, but for str constants.
                # ast.unparse renders str constants via their repr, using
                # backslash escape sequences for characters like \, \n, \t,
                # \x00, etc. (e.g. '\\' → '\\\\', '\n' → '\\n').  A string
                # constant with such a value inside a FormattedValue.value
                # produces e.g. f"{'\\\\' !s}" which is a SyntaxError on <3.12.
                # Replace with a safe string whose repr() contains no backslash.
                node.value = " "

            if (
                (
                    p_info == ("JoinedStr", "values")
                    or p_info == ("TemplateStr", "values")
                )
                and not isinstance(node.value, str)
                and self.use()
            ):
                # TODO: better format string generation
                node.value = str(node.value)

            if (
                not py312plus
                and (
                    p_info == ("JoinedStr", "values")
                    or p_info == ("TemplateStr", "values")
                )
                and isinstance(node.value, str)
                and "\\" in node.value
                # On 3.9–3.11, backslashes inside the *expression* part of
                # an f-string (`{...}`) are forbidden.  When this JoinedStr
                # is nested inside a FormattedValue.value, the backslash ends
                # up in the expression part of the outer f-string.
                and context.fstring_value_depth > 0
                and self.use()
            ):
                # Strip backslashes so the tree is always representable.
                # An empty result is handled by the next (empty → " ") block.
                node.value = node.value.replace("\\", "")

            if self.use(
                (
                    p_info == ("JoinedStr", "values")
                    or p_info == ("TemplateStr", "values")
                )
                and node.value == ""
            ):
                # An empty-string Constant inside a JoinedStr/TemplateStr is
                # silently dropped by ast.parse(ast.unparse(...)), so it does
                # not round-trip.  Replace it with a single space.
                node.value = " "

            if (
                (
                    p_info == ("JoinedStr", "values")
                    or p_info == ("TemplateStr", "values")
                )
                and node.kind is not None
                and self.use()
            ):
                # ast.parse always produces kind=None for Constant parts inside
                # a JoinedStr/TemplateStr; the kind is lost on unparse→parse.
                node.kind = None

        if isinstance(node, JoinedStrOrTemplateStr) and self.use():
            # CPython's parser merges adjacent Constant string parts when
            # round-tripping through unparse→parse (e.g. [Const("'"), Const("'")]
            # becomes [Const("''")]).  Pre-merge them here so the tree is stable.
            new_values: list[ast.expr] = []
            for v in node.values:
                if (
                    new_values
                    and isinstance(new_values[-1], ast.Constant)
                    and isinstance(v, ast.Constant)
                    and isinstance(new_values[-1].value, str)
                    and isinstance(v.value, str)
                ):
                    new_values[-1].value += v.value  # type: ignore[union-attr]
                else:
                    new_values.append(v)
            node.values = new_values
            for merged in node.values:
                if not isinstance(merged, ast.Constant) or not isinstance(
                    merged.value, str
                ):
                    continue
                mv = merged.value
                if not py312plus and "\\" in mv and context.fstring_value_depth > 0:
                    merged.value = mv = mv.replace("\\", "")

        if isinstance(node, InterpolationOrFormattedValue):
            valid_conversion = (-1, 115, 114, 97)
            if self.use(not py310plus and node.conversion is None):
                node.conversion = 5
            if self.use(node.conversion not in valid_conversion):
                # node.conversion may be None (on 3.10+ None is allowed by the
                # grammar but was not handled above) — treat None as 0 for the
                # modulo index.
                node.conversion = valid_conversion[(node.conversion or 0) % 4]

        if hasattr(node, "ctx"):
            if self.use(context.in_delete_target):
                node.ctx = ast.Del()
            elif self.use(context.in_store_target):
                node.ctx = ast.Store()
            else:
                node.ctx = ast.Load()

        if (
            isinstance(node, (ast.Name, ast.Attribute))
            and (
                isinstance(node.ctx, ast.Store)
                or (
                    isinstance(node.ctx, ast.Del)
                    and (py314plus or (py310plus and isinstance(node, ast.Name)))
                )
            )
        ):
            field = "id" if isinstance(node, ast.Name) else "attr"
            if self.use(getattr(node, field) == "__debug__"):
                setattr(node, field, "name_0")

        if isinstance(node, ast.alias) and node.asname is None:
            # With an alias, importing __debug__ is allowed. Without one,
            # the import binds its name (the first component for import a.b).
            if self.use(node.name.split(".")[0] == "__debug__"):
                node.name = "name_0" + node.name[len("__debug__") :]

        if (
            isinstance(node, (ast.List, ast.Tuple))
            and isinstance(node.ctx, ast.Store)
            and self.use()
        ):
            only_firstone(node.elts, lambda e: isinstance(e, ast.Starred))

        if (
            isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef, ast.Lambda))
            and self.use()
        ):
            # unique argument names
            seen = set()
            for args in all_args(node.args):
                for i, arg in reversed(list(enumerate(args))):
                    if arg.arg in seen:
                        del args[i]
                        if node.args.defaults:
                            del node.args.defaults[0]
                    seen.add(arg.arg)

            for arg_name in ("kwarg", "vararg"):
                arg = getattr(node.args, arg_name)
                if arg:
                    if arg.arg in seen:
                        setattr(node.args, arg_name, None)
                    seen.add(arg.arg)
            arguments = node.args
            # kwonlyargs and kw_defaults has to have the same size
            min_kw_size = min(len(arguments.kwonlyargs), len(arguments.kw_defaults))
            arguments.kwonlyargs = arguments.kwonlyargs[:min_kw_size]
            arguments.kw_defaults = arguments.kw_defaults[:min_kw_size]

        if isinstance(node, ast.AsyncFunctionDef) and self.use():
            if any(
                isinstance(n, (ast.Yield, ast.YieldFrom))
                for n in walk_function_nodes(node.body)
            ):
                for n in walk_function_nodes(node.body):
                    if isinstance(n, ast.Return):
                        n.value = None

        if isinstance(node, (ast.ClassDef, ast.Call)) and self.use():
            # unique keyword names
            seen = set()
            for i, kw in reversed(list(enumerate(node.keywords))):
                if kw.arg:
                    if kw.arg in seen:
                        del node.keywords[i]
                    seen.add(kw.arg)

        if isinstance(node, ast.Try) and self.use():
            node.handlers[:-1] = [
                handler for handler in node.handlers[:-1] if handler.type is not None
            ]
            if self.use(not node.handlers):
                node.orelse = []
            if self.use(not node.handlers and not node.finalbody):
                node.finalbody = [ast.Pass()]

        if (
            isinstance(
                node, (ast.GeneratorExp, ast.ListComp, ast.DictComp, ast.SetComp)
            )
            and self.use()
        ):
            # SyntaxError: assignment expression cannot rebind comprehension iteration variable 'name_3'
            # Guard against None targets: these can occur when an
            # invalid_option path generates a comprehension in a context where
            # all store-target options are simultaneously forbidden (e.g. inside
            # MatchValue + UnaryOp), leaving the field unset (None).
            def target_scope_names(target: ast.AST | None) -> list[ast.Name]:
                result = []
                pending = [target]
                while pending:
                    current = pending.pop()
                    if isinstance(current, ast.Name):
                        result.append(current)
                    elif isinstance(current, ast.Lambda):
                        pending.extend(
                            default
                            for default in [
                                *current.args.defaults,
                                *current.args.kw_defaults,
                            ]
                            if default is not None
                        )
                    elif isinstance(
                        current,
                        (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp),
                    ):
                        if current.generators:
                            pending.append(current.generators[0].iter)
                    elif current is not None:
                        pending.extend(ast.iter_child_nodes(current))
                return result

            binding_names = {
                n.id
                for c in node.generators
                for n in target_scope_names(c.target)
                if isinstance(n.ctx, ast.Store)
            }
            names = set(binding_names)
            use = self.use
            filter_only = False

            class Transformer(ast.NodeTransformer):
                def visit_ListComp(self, node):
                    if not filter_only:
                        return self.generic_visit(node)
                    # A nested comprehension does not mark its parent scope's
                    # names global/nonlocal. Its first iterable runs outside it.
                    if node.generators:
                        node.generators[0].iter = self.visit(node.generators[0].iter)
                    return node

                visit_SetComp = visit_ListComp
                visit_DictComp = visit_ListComp
                visit_GeneratorExp = visit_ListComp

                def visit_Lambda(self, node: ast.Lambda) -> ast.Lambda:
                    # Defaults belong to this scope; the body binds its own
                    # walrus targets independently of the comprehension.
                    node.args.defaults = [
                        self.visit(value) for value in node.args.defaults
                    ]
                    node.args.kw_defaults = [
                        self.visit(value) if value is not None else None
                        for value in node.args.kw_defaults
                    ]
                    return node

                def visit_NamedExpr(
                    self, node: ast.NamedExpr
                ) -> ast.AST | list[ast.AST] | None:
                    if use(node.target.id in names):
                        return self.visit(node.value)
                    return self.generic_visit(node)

            transformed = Transformer().visit(node)
            assert isinstance(
                transformed, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
            )
            node = transformed

            read_names: set[str] = set()

            class ReadBindingFixer(Transformer):
                depth = 0
                in_target = False

                def visit_Name(self, node: ast.Name) -> ast.Name:
                    if self.depth == 0 and self.in_target:
                        read_names.add(node.id)
                        if not py312plus:
                            names.add(node.id)
                    return node

                def visit_ListComp(self, inner):
                    if not inner.generators:
                        return inner
                    first = inner.generators[0]
                    # Only the first iterable belongs to the enclosing scope.
                    if first.iter is not None:
                        first.iter = self.visit(first.iter)
                    self.depth += 1
                    try:
                        if first.target is not None:
                            first.target = self.visit(first.target)
                        first.ifs = [self.visit(condition) for condition in first.ifs]
                        for generator in inner.generators[1:]:
                            self.visit(generator)
                        for field in ("value", "elt", "key"):
                            value = getattr(inner, field, None)
                            if value is not None:
                                setattr(inner, field, self.visit(value))
                    finally:
                        self.depth -= 1
                    return inner

                visit_SetComp = visit_ListComp
                visit_DictComp = visit_ListComp
                visit_GeneratorExp = visit_ListComp

                def visit_NamedExpr(self, node: ast.NamedExpr):
                    forbidden = node.target.id in names
                    if node.value is not None:
                        node.value = self.visit(node.value)
                    if use(forbidden):
                        return node.value
                    if self.depth == 0 and node.target.id in read_names:
                        # The first walrus adds DEF_LOCAL to a name already
                        # marked DEF_COMP_ITER by a target read. CPython
                        # rejects subsequent walruses, including nested ones.
                        names.add(node.target.id)
                    return node

            visitor = ReadBindingFixer()
            for generator in node.generators:
                visitor.in_target = True
                if generator.target is not None:
                    generator.target = visitor.visit(generator.target)
                visitor.in_target = False
                generator.ifs = [visitor.visit(condition) for condition in generator.ifs]
            # The symbol table visits a dict comprehension's value before key.
            for field in ("value", "elt", "key"):
                value = getattr(node, field, None)
                if value is not None:
                    setattr(node, field, visitor.visit(value))

            # A later target read conflicts with an earlier walrus in this
            # scope, but not one inside a nested comprehension or lambda.
            names = set(binding_names)
            filter_only = True
            for generator in reversed(node.generators):
                generator.ifs = [
                    Transformer().visit(condition) for condition in generator.ifs
                ]
                names.update(n.id for n in target_scope_names(generator.target))

        # pattern matching
        if sys.version_info >= (3, 10):

            if isinstance(node, ast.Match):
                found = False
                new_last = None
                for i, case_ in reversed(list(enumerate(node.cases))):
                    p = case_.pattern
                    if match_wildcard(p) and case_.guard is None:
                        if not found:
                            new_last = node.cases[i]
                            found = True
                        del node.cases[i]
                if new_last:
                    node.cases.append(new_last)

            if (
                isinstance(node, ast.MatchValue)
                and isinstance(node.value, ast.Constant)
                and any(node.value.value is v for v in (None, True, False))
                and isinstance(node.value.value, (type(None), bool))
            ):
                return ast.MatchSingleton(value=node.value.value)

            if isinstance(node, ast.MatchSingleton) and not any(
                node.value is v for v in (None, True, False)
            ):
                return ast.MatchValue(value=ast.Constant(value=node.value))

            if isinstance(node, ast.MatchOr):
                for i, pattern in enumerate(node.patterns):
                    if match_wildcard(pattern):
                        node.patterns = node.patterns[: i + 1]
                        break

                if len(node.patterns) == 1:
                    return node.patterns[0]

            if isinstance(node, ast.MatchSequence):
                only_firstone(node.patterns, lambda e: isinstance(e, ast.MatchStar))

            if isinstance(node, ast.MatchClass):
                node.kwd_attrs = unique_by(node.kwd_attrs, lambda e: e)
                del node.kwd_patterns[len(node.kwd_attrs) :]

        if isinstance(node, ast.comprehension):
            # is_async is logically boolean (0 = sync, 1 = async).  Any truthy
            # value other than 1 (e.g. 2) compiles identically but does not
            # round-trip through ast.unparse→ast.parse (always produces 1).
            node.is_async = int(bool(node.is_async))

        if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp)):
            if self.use(not context.in_async_context):
                for comp in node.generators:
                    comp.is_async = 0

        if isinstance(node, ast.Raise):
            if self.use(not node.exc):
                node.cause = None

        if isinstance(node, ast.Lambda) and self.use():
            # no annotation for lambda arguments
            for args in all_args(node.args):
                for arg in args:
                    arg.annotation = None

            if node.args.vararg is not None and self.use():
                node.args.vararg.annotation = None

            if node.args.kwarg is not None and self.use():
                node.args.kwarg.annotation = None

        if (
            isinstance(node, InterpolationOrFormattedValue)
            and isinstance(node.format_spec, ast.JoinedStr)
            and self.use()
        ):
            for const in node.format_spec.values:
                if isinstance(const, ast.Constant):
                    assert isinstance(const.value, str)
                    const.value = const.value.replace("{", "").replace("}", "")

        if sys.version_info >= (3, 12):

            use = self.use
            # type scopes
            if hasattr(node, "type_params") and self.use():
                node.type_params = unique_by(node.type_params, lambda p: p.name)

            def cleanup_annotation(
                annotation: ast.expr,
                stop_at_inner_scopes: bool = False,
            ) -> ast.expr:
                """Remove invalid constructs (walrus, yield, await) from an annotation.

                ``stop_at_inner_scopes=True`` prevents recursion into comprehension
                bodies (ListComp/SetComp/DictComp/GeneratorExp) and Lambda bodies.
                Use this for annotation positions (e.g. AnnAssign.annotation on
                3.14+) where walrus *inside* a comprehension or lambda is still
                valid because those inner scopes have their own function frame.
                Leave ``stop_at_inner_scopes=False`` for type-scope positions
                (TypeVar.bound, TypeAlias.value, generic-function annotations) where
                walrus is invalid even inside nested comprehensions.
                """

                class Transformer(ast.NodeTransformer):
                    if stop_at_inner_scopes:
                        # Comprehensions and lambdas create their own implicit
                        # function scope, so walrus/yield/await inside them is
                        # valid in 3.14+ annotation contexts.  Stop recursion.
                        def visit_ListComp(
                            self, node: ast.ListComp
                        ) -> ast.AST | list[ast.AST] | None:
                            return node

                        def visit_SetComp(
                            self, node: ast.SetComp
                        ) -> ast.AST | list[ast.AST] | None:
                            return node

                        def visit_DictComp(
                            self, node: ast.DictComp
                        ) -> ast.AST | list[ast.AST] | None:
                            return node

                        def visit_GeneratorExp(
                            self, node: ast.GeneratorExp
                        ) -> ast.AST | list[ast.AST] | None:
                            return node

                        def visit_Lambda(
                            self, node: ast.Lambda
                        ) -> ast.AST | list[ast.AST] | None:
                            return node

                    def visit_NamedExpr(self, node: ast.NamedExpr):
                        if not use():
                            return self.generic_visit(node)
                        return self.visit(node.value)

                    def visit_Yield(
                        self, node: ast.Yield
                    ) -> ast.AST | list[ast.AST] | None:
                        if not use():
                            return self.generic_visit(node)
                        if node.value is None:
                            return ast.Constant(value=None)
                        return self.visit(node.value)

                    def visit_YieldFrom(
                        self, node: ast.YieldFrom
                    ) -> ast.AST | list[ast.AST] | None:
                        if not use():
                            return self.generic_visit(node)
                        return self.visit(node.value)

                    def visit_Await(
                        self, node: ast.Await
                    ) -> ast.AST | list[ast.AST] | None:
                        if not use():
                            return self.generic_visit(node)
                        return self.visit(node.value)

                return Transformer().visit(annotation)  # type: ignore[return-value]

            if (
                isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.type_params
            ):
                for func_arg in [
                    *node.args.posonlyargs,
                    *node.args.args,
                    *node.args.kwonlyargs,
                    node.args.vararg,
                    node.args.kwarg,
                ]:
                    if (
                        func_arg is not None
                        and func_arg.annotation is not None
                        and self.use()
                    ):
                        func_arg.annotation = cleanup_annotation(func_arg.annotation)

                if node.returns is not None and self.use():
                    node.returns = cleanup_annotation(node.returns)

            if isinstance(node, ast.ClassDef) and node.type_params:
                node.bases = [cleanup_annotation(b) for b in node.bases]
                for kw in node.keywords:
                    if self.use():
                        kw.value = cleanup_annotation(kw.value)

                for n in ast.walk(node):
                    if isinstance(n, ast.TypeAlias) and self.use():
                        n.value = cleanup_annotation(n.value)

            if isinstance(node, ast.ClassDef):
                for n in ast.walk(node):
                    if (
                        isinstance(n, ast.TypeVar)
                        and n.bound is not None
                        and self.use()
                    ):
                        n.bound = cleanup_annotation(n.bound)

            if isinstance(node, ast.AnnAssign) and self.use():
                if py314plus:
                    # PEP 649 (3.14+): walrus/yield/await at the top level of
                    # AnnAssign.annotation are now invalid (lazy code object).
                    # However, walrus/yield/await inside a comprehension or lambda
                    # body remain valid because those inner scopes have their own
                    # implicit function frame.  Use stop_at_inner_scopes=True so
                    # cleanup_annotation does not descend into those boundaries.
                    node.annotation = cleanup_annotation(
                        node.annotation, stop_at_inner_scopes=True
                    )
                # else (3.12/3.13): walrus/yield/await are valid everywhere in
                # AnnAssign.annotation — no cleanup needed.

        if sys.version_info >= (3, 13):
            if hasattr(node, "type_params"):
                # non-default type parameter 'name_1' follows default type parameter
                # All default params must come at the end: clear defaults from any
                # param that appears (in forward order) before a non-default param.
                no_default_seen = False
                for child in reversed(node.type_params):
                    if child.default_value is None:
                        no_default_seen = True
                    elif self.use(no_default_seen):
                        child.default_value = None

        return node

    def fix_result(self, node: ast.AST) -> ast.AST:
        if sys.version_info >= (3, 14):
            for n in walk_childs_first(node):
                if isinstance(n, ast.Interpolation) and self.use():
                    if not interpolation_text_matches(n):
                        # https://github.com/python/cpython/issues/138774
                        # 3.14.0 cannot unparse Interpolation.str=None; fixed in
                        # 3.14.1 and 3.15.0a2. Keep the workaround for 3.14.0.
                        if sys.version_info[:3] == (3, 14, 0):
                            f_str = ast.JoinedStr(
                                [
                                    ast.FormattedValue(
                                        value=n.value, conversion=-1, format_spec=None
                                    )
                                ]
                            )
                            f_str_repr = unparse(f_str)
                            if f_str_repr.startswith(("f'''", 'f"""')):
                                n.str = f_str_repr[5:-4]  # strip f"""{...}"""
                            else:
                                n.str = f_str_repr[3:-2]  # strip f"{...}"
                        else:
                            setattr(n, "str", None)

                if (
                    template_not_equal_parser_bug
                    and isinstance(n, ast.Interpolation)
                    and n.format_spec is not None
                    and n.conversion == -1
                    and "!" in (n.str if isinstance(n.str, str) else unparse(n.value))
                    and self.use()
                ):
                    # CPython parser bug: when the expression text contains '!'
                    # (only possible via '!=' / NotEq) AND a format_spec is
                    # present AND there is no conversion flag, the parser
                    # misidentifies '!' as the start of a conversion flag and
                    # truncates 'str' at '!'.  Removing format_spec avoids the
                    # round-trip failure (t'{0 != 0}' round-trips correctly).
                    n.format_spec = None

        # Detect non-async FunctionDef bodies that become implicit async
        # generators: they contain both a yield/yield-from expression AND
        # an `await` inside an AnnAssign.annotation.  On pre-3.14 the
        # annotation is evaluated in the function's own scope, so the
        # compiler sees both `yield` and `await` and promotes the function
        # to an async generator — even without `async def`.  Async
        # generators do not permit `return <value>` (SyntaxError: 'return'
        # with value in async generator); strip any return value.
        # On 3.14+ (PEP 649) `await` in an annotation is already a
        # SyntaxError, so probability_try_Await never allows it there;
        # no FunctionDef can become an implicit async generator that way.
        if not py314plus:
            _func_boundaries = (
                ast.FunctionDef,
                ast.AsyncFunctionDef,
                ast.Lambda,
                ast.ClassDef,
            )
            for funcnode in ast.walk(node):
                if not isinstance(funcnode, ast.FunctionDef):
                    continue
                # Check for yield/yield-from in the direct body scope
                if not any(
                    isinstance(n, (ast.Yield, ast.YieldFrom))
                    for n in walk_until(funcnode.body, _func_boundaries)
                    if isinstance(n, ast.AST)
                ):
                    continue
                # Check for await inside any AnnAssign.annotation anywhere
                # in the direct body scope — including those nested inside
                # While/If/Try/With/etc. (annotations evaluated in function
                # scope on pre-3.14)
                if not any(
                    isinstance(n, ast.Await)
                    for stmt in walk_until(funcnode.body, _func_boundaries)
                    if isinstance(stmt, ast.AnnAssign)
                    for n in walk_until(stmt.annotation, _func_boundaries)
                    if isinstance(n, ast.AST)
                ):
                    continue
                # Implicit async generator: strip 'return <value>'
                for body_node in walk_until(funcnode.body, _func_boundaries):
                    if (
                        isinstance(body_node, ast.Return)
                        and body_node.value is not None
                        and self.use(True)
                    ):
                        body_node.value = None

        return self.fix_nonlocal(node)

    def fix_nonlocal(self, node: ast.AST) -> ast.AST:
        future_annotations = (
            py310plus
            and isinstance(node, ast.Module)
            and any(
                isinstance(statement, ast.ImportFrom)
                and _is_future_import(statement)
                and any(alias.name == "annotations" for alias in statement.names)
                for statement in node.body
            )
        )

        class NonLocalFixer(ast.NodeTransformer):
            """
            removes invalid Nonlocals from the class/function
            """

            def __init__(
                self,
                locals: Iterable[str],
                nonlocals: Iterable[str],
                globals: Iterable[str],
                type_params: Iterable[str],
                parent_globals: Iterable[str],
                is_module_scope: bool = False,
            ) -> None:
                self.locals: set[str] = set(locals)
                self.used_names: set[str] = set(locals)
                self.type_params: set[str] = set(type_params)

                # nonlocals from the parent scope
                self.nonlocals: set[str] = set(nonlocals)
                self.used_nonlocals: set[str] = set()

                # globals from the global scope
                self.globals: set[str] = set(globals)
                self.used_globals: set[str] = set()
                self.parent_globals = parent_globals
                self.is_module_scope = is_module_scope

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
                pending = [node]
                while pending:
                    current = pending.pop()
                    if isinstance(current, ast.NamedExpr):
                        self.visit(current.target)
                    if isinstance(current, ast.Lambda):
                        # Defaults use the enclosing scope; the body does not.
                        pending.extend(
                            default
                            for default in [
                                *current.args.defaults,
                                *current.args.kw_defaults,
                            ]
                            if default is not None
                        )
                    else:
                        pending.extend(ast.iter_child_nodes(current))

            def visit_GeneratorExp(
                self, node: ast.GeneratorExp
            ) -> ast.AST | list[ast.AST] | None:
                self.visit(node.generators[0].iter)
                self.search_walrus(node)
                return node

            def visit_ListComp(
                self, node: ast.ListComp
            ) -> ast.AST | list[ast.AST] | None:
                self.visit(node.generators[0].iter)
                self.search_walrus(node)
                return node

            def visit_DictComp(
                self, node: ast.DictComp
            ) -> ast.AST | list[ast.AST] | None:
                self.visit(node.generators[0].iter)
                self.search_walrus(node)
                return node

            def visit_SetComp(
                self, node: ast.SetComp
            ) -> ast.AST | list[ast.AST] | None:
                self.visit(node.generators[0].iter)
                self.search_walrus(node)
                return node

            def visit_Nonlocal(
                self, node: ast.Nonlocal
            ) -> ast.AST | list[ast.AST] | None:
                # TODO: research __class__ seems to be defined in the class scope
                # but it is also not
                # class A:
                #     print(locals()) # no __class__
                #     def f():
                #         nonlocal __class__ # is A
                node.names = [
                    name
                    for name in node.names
                    if name not in self.locals
                    and name in self.nonlocals
                    and name not in self.used_names
                    and name not in self.type_params
                    and name not in self.parent_globals
                    and name not in self.used_globals
                    or name in ("__class__",)
                ]
                self.used_nonlocals |= set(node.names)

                if not node.names:
                    return ast.Pass()

                return node

            def visit_Global(self, node: ast.Global) -> ast.AST | list[ast.AST] | None:
                node.names = [
                    name
                    for name in node.names
                    if name not in self.locals
                    and name not in self.used_names
                    and name not in self.used_nonlocals
                ]
                self.used_globals |= set(node.names)

                if not node.names:
                    return ast.Pass()

                return node

            def visit_AnnAssign(
                self, node: ast.AnnAssign
            ) -> ast.AST | list[ast.AST] | None:
                if (
                    not self.is_module_scope
                    and isinstance(node.target, ast.Name)
                    and (
                        node.target.id in self.used_globals
                        or node.target.id in self.used_nonlocals
                    )
                ):
                    if node.value:
                        return self.generic_visit(
                            ast.Assign(
                                targets=[node.target],
                                value=node.value,
                                type_comment=None,
                            )
                        )
                    else:
                        return ast.Pass()
                if py314plus or future_annotations:
                    # Lazy and postponed annotations do not evaluate reads in
                    # the enclosing scope. Names referenced only there are NOT
                    # "used" in the enclosing scope and therefore must not
                    # prevent a subsequent `global`/`nonlocal` declaration for
                    # the same name. CPython still propagates comprehension
                    # walrus bindings into the enclosing function scope.
                    self.search_walrus(node.annotation)
                    self.visit(node.target)
                    if node.value is not None:
                        self.visit(node.value)
                    return node
                return self.generic_visit(node)

            def visit_FunctionDef(
                self, node: ast.FunctionDef | ast.AsyncFunctionDef
            ) -> ast.AST | list[ast.AST] | None:
                if node.name is not None:
                    self.name_assigned(node.name)

                all_nodes = [
                    *node.args.defaults,
                    *node.args.kw_defaults,
                    *node.decorator_list,
                ]
                annotations = [
                    node.returns,
                    *[arg.annotation for arg in arguments(node)],
                ]
                if py314plus or future_annotations:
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

            def visit_Lambda(self, node: ast.Lambda) -> ast.AST | list[ast.AST] | None:
                for default in [*node.args.defaults, *node.args.kw_defaults]:
                    if default is not None:
                        self.visit(default)
                return node

            if sys.version_info < (3, 13):

                try_attrs = ("body", "orelse", "handlers", "finalbody")

                def visit_Try(self, node: ast.Try) -> ast.AST | list[ast.AST] | None:
                    # work around for https://github.com/python/cpython/issues/111123
                    args = {
                        k: [self.visit(x) for x in getattr(node, k)]
                        for k in self.try_attrs
                    }

                    assert set(self.try_attrs) == set(ast.Try._fields)

                    return ast.Try(**args)  # type: ignore

                if sys.version_info >= (3, 11):

                    def visit_TryStar(
                        self, node: ast.TryStar
                    ) -> ast.AST | list[ast.AST] | None:
                        # work around for https://github.com/python/cpython/issues/111123
                        args = {
                            k: [self.visit(x) for x in getattr(node, k)]
                            for k in self.try_attrs
                        }

                        assert set(self.try_attrs) == set(ast.TryStar._fields)

                        return ast.TryStar(**args)  # type: ignore

        class FunctionTransformer(ast.NodeTransformer):
            """
            - transformes a class/function
            """

            def __init__(
                self,
                nonlocals: Iterable[str],
                globals: Iterable[str],
                type_params: Iterable[str],
                parent_globals: Iterable[str],
            ) -> None:
                self.nonlocals = set(nonlocals)
                self.globals = set(globals)
                self.type_params = type_params
                self.parent_globals = parent_globals

            def visit_FunctionDef(
                self, node: ast.FunctionDef
            ) -> ast.AST | list[ast.AST] | None:
                return self.handle_function(node)

            def visit_AsyncFunctionDef(
                self, node: ast.AsyncFunctionDef
            ) -> ast.AST | list[ast.AST] | None:
                return self.handle_function(node)

            def visit_Lambda(self, node: ast.Lambda) -> ast.AST | list[ast.AST] | None:
                # there are no globals/nonlocals/functiondefs in lambdas
                return node

            def visit_ClassDef(
                self, node: ast.ClassDef
            ) -> ast.AST | list[ast.AST] | None:
                type_params = set(self.type_params)
                if sys.version_info >= (3, 12):
                    type_params |= {typ.name for typ in node.type_params}  # type: ignore

                fixer = NonLocalFixer(
                    [], self.nonlocals, self.globals, type_params, self.parent_globals
                )
                node.body = [fixer.visit(stmt) for stmt in node.body]

                ft = FunctionTransformer(
                    self.nonlocals, self.globals, type_params, self.parent_globals
                )
                node.body = [ft.visit(stmt) for stmt in node.body]

                return node

            def handle_function(
                self, node: ast.FunctionDef | ast.AsyncFunctionDef
            ) -> ast.AST | list[ast.AST] | None:
                names = {arg.arg for arg in arguments(node)}

                type_params = set(self.type_params)
                if sys.version_info >= (3, 12):
                    type_params |= {typ.name for typ in node.type_params}  # type: ignore

                fixer = NonLocalFixer(
                    names,
                    self.nonlocals,
                    self.globals,
                    type_params,
                    self.parent_globals,
                )
                node.body = [fixer.visit(stmt) for stmt in node.body]

                ft = FunctionTransformer(
                    fixer.locals | self.nonlocals,
                    self.globals,
                    type_params,
                    fixer.used_globals,
                )
                node.body = [ft.visit(stmt) for stmt in node.body]

                return node

        fixer = NonLocalFixer([], [], [], [], [], is_module_scope=True)
        node = fixer.visit(node)

        node = FunctionTransformer([], [], [], []).visit(node)
        return node

    def attr_length_provider(
        self, parent_node: NodeRef, context: Context | None = None
    ):
        attr_length = super().attr_length_provider(parent_node, context)
        node_type = type(parent_node.node).__name__

        def wrapped_attr_length(attr_name, stop):
            length = attr_length(attr_name, stop)
            if context is None or not self._remaining_pattern_names(context):
                return length
            if (node_type, attr_name) in (
                ("MatchSequence", "patterns"),
                ("MatchMapping", "keys"),
                ("MatchMapping", "patterns"),
                ("MatchClass", "patterns"),
                ("MatchClass", "kwd_attrs"),
                ("MatchClass", "kwd_patterns"),
            ):
                return max(1, length)
            return length

        return wrapped_attr_length

    def min_attr_length(self, node_type: str, attr_name: str) -> int:
        attr = f"{node_type}.{attr_name}"
        if node_type == "Module" and attr_name == "body":
            return 0
        if attr_name == "body":
            return 1
        if node_type == "MatchOr" and attr_name == "patterns":
            return 2
        if node_type == "BoolOp" and attr_name == "values":
            return 2
        if node_type == "BinOp" and attr_name == "values":
            return 1
        if node_type == "Import" and attr_name == "names":
            return 1
        if node_type == "ImportFrom" and attr_name == "names":
            return 1
        if node_type in ("With", "AsyncWith") and attr_name == "items":
            return 1
        if node_type == "TryStar" and attr_name == "handlers":
            return 1
        if node_type == "Delete" and attr_name == "targets":
            return 1
        if node_type == "Match" and attr_name == "cases":
            return 1
        if node_type == "ExtSlice" and attr_name == "dims":
            return 2
        if node_type == "Set" and attr_name == "elts":
            # An empty set literal does not exist in Python syntax: {} parses as a
            # dict, so Set.elts must always have at least one element.
            return 1
        if node_type == "Compare" and attr_name in ("ops", "comparators"):
            return 1
        if attr_name == "generators":
            return 1

        if attr == "Assign.targets":
            return 1

        return 0

    def attr_length_bounds(
        self, node: NodeRef, attr_name: str, context: Context | None
    ) -> tuple[int, int | None]:
        minimum, maximum = super().attr_length_bounds(node, attr_name, context)
        if context is not None:
            maximum = _blocks.length_max(node, attr_name, context)
        return minimum, maximum

    def none_allowed(self, child: NodeRef) -> bool:
        if (
            sys.version_info >= (3, 10)
            and child.parent_attr == "name"
            and isinstance(child.parent.node, ast.MatchAs)  # type: ignore[union-attr]
            and child.parent.node.pattern is not None  # type: ignore[union-attr]
        ):
            return False
        # ExceptHandler.type must not be None when ExceptHandler is inside TryStar.handlers
        if (
            child.parent_attr == "type"
            and type(child.parent.node).__name__ == "ExceptHandler"  # type: ignore[union-attr]
            and child.parent.parent is not None  # type: ignore[union-attr]
            and child.parent.parent_attr == "handlers"  # type: ignore[union-attr]
            and type(child.parent.parent.node).__name__ == "TryStar"  # type: ignore[union-attr]
        ):
            return False
        return True

    def attr_order(self, ast_type_name: str, field_names: list[str]) -> list[str]:
        if ast_type_name in ("Try", "TryStar"):
            return ["finalbody", "handlers", "body", "orelse"]
        if ast_type_name in comprehensions:
            return ["generators"] + [name for name in field_names if name != "generators"]
        if ast_type_name == "comprehension":
            return ["is_async"] + [name for name in field_names if name != "is_async"]
        if ast_type_name == "AnnAssign":
            # Generate 'value' before 'target' so that context_before for
            # AnnAssign.target can inspect node.node.value and know whether
            # Starred in a subscript slice is valid (it is when value is not None).
            result = [n for n in field_names if n != "value"]
            result.insert(result.index("target"), "value")
            return result
        if (
            ast_type_name in ("FunctionDef", "AsyncFunctionDef", "ClassDef")
            and "type_params" in field_names
        ):
            # Generate 'type_params' before 'args', 'returns', 'bases', 'keywords' so
            # that context_before for those attrs can inspect node.node.type_params and
            # know whether comprehensions/lambdas in annotation positions are forbidden
            # (3.12 only, "Cannot use comprehension/lambda in annotation scope within
            # class scope").
            return ["type_params"] + [n for n in field_names if n != "type_params"]
        return field_names

    def same_length(self) -> dict[str, list[str]]:
        return {
            "MatchClass": ["kwd_attrs", "kwd_patterns"],
            "MatchMapping": ["patterns", "keys"],
            "arguments": ["kw_defaults", "kwonlyargs"],
            "Compare": ["ops", "comparators"],
            "Dict": ["keys", "values"],
        }


StdGenerator._child_dispatch = {
    name[len("probability_try_") :]: func
    for name, func in vars(StdGenerator).items()
    if name.startswith("probability_try_")
}
