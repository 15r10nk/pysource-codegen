from __future__ import annotations

import __future__
import ast
import sys
from collections.abc import Sequence
from math import log1p
from typing import Any
from typing import Callable
from typing import ClassVar

from . import _blocks
from .ast_info import comprehensions, deferred_definitions
from ._declarations import ScopeDeclarations
from ._values import available_identifiers
from ._values import encodable_as_utf8
from ._values import identifier_pool
from ._values import sample_constant
from ._values import StringValues
from ._values import EscapeFreeConstants
from ._values import FiniteValues
from ._values import PatternKind
from ._values import PatternValues
from ._values import Values
from ._scopes import COMPREHENSIONS
from ._scopes import resolve_walrus_targets
from ._limits import f_string_expr_limit
from ._limits import f_string_format_limit
from ._limits import format_spec_trailing_empty_text
from ._limits import template_not_equal_parser_bug
from ._utils import arguments
from ._utils import interpolation_text_matches
from ._utils import unparse
from .types import BuiltinNodeType
from .types import Field
from pysource_codegen._generator import AstGenerator
from pysource_codegen._generator import Context
from pysource_codegen._generator import FunctionState
from pysource_codegen._generator import GeneratedValue
from pysource_codegen._generator import Invalid
from pysource_codegen._generator import NodeRef
from pysource_codegen._generator import Placement
from pysource_codegen._generator import TypeParameterState

py310plus = (3, 10) <= sys.version_info
py311plus = (3, 11) <= sys.version_info
py312plus = (3, 12) <= sys.version_info
py313plus = (3, 13) <= sys.version_info
py314plus = (3, 14) <= sys.version_info
py315plus = (3, 15) <= sys.version_info

# The restriction on shadowing the implicit class dictionary cell was
# backported to 3.12.10 and 3.13.3.
_reserved_classdict = sys.version_info >= (3, 13, 3) or (
    (3, 12, 10) <= sys.version_info < (3, 13)
)
_class_cells = {"__class__", "__classdict__"} if py312plus else {"__class__"}
if py314plus:
    _class_cells.add("__conditional_annotations__")
_type_parameter_nodes = ("TypeVar", "TypeVarTuple", "ParamSpec")

_annotation_owners = {
    "FunctionDef",
    "AsyncFunctionDef",
    "ClassDef",
    "arg",
    "AnnAssign",
    "TypeAlias",
    *_type_parameter_nodes,
}
_match_bindings = {("MatchAs", "name"), ("MatchStar", "name"), ("MatchMapping", "rest")}
_annotation_fields = {
    ("AnnAssign", "annotation"),
    ("arg", "annotation"),
    ("FunctionDef", "returns"),
    ("AsyncFunctionDef", "returns"),
}
_type_scope_fields = {
    ("TypeAlias", "value"),
    ("TypeVar", "bound"),
    ("TypeVar", "default_value"),
    ("TypeVarTuple", "default_value"),
    ("ParamSpec", "default_value"),
}


def _is_format_spec(node: NodeRef) -> bool:
    return node.parent is not None and node.position in (
        ("FormattedValue", "format_spec"),
        ("Interpolation", "format_spec"),
    )


def _identifier_names(position: tuple[str, str], context: Context) -> set[str] | None:
    if position == ("keyword", "arg"):
        return None if context.in_omitted_annotation else context.keyword_names
    if position == ("arg", "arg"):
        return context.argument_names
    if position == ("MatchClass", "kwd_attrs"):
        return context.keyword_names
    if position[0] in _type_parameter_nodes and position[1] == "name":
        return context.type_parameters.names
    return None


def _star_import_allowed(alias: NodeRef, context: Context) -> bool:
    owner = alias.parent
    assert isinstance(alias.node, ast.alias)
    return (
        context.scope_kind == "module"
        and owner is not None
        and isinstance(owner.node, ast.ImportFrom)
        and owner.lengths["names"] == 1
        and alias.node.asname is None
    )


def _is_future_import(node: ast.AST) -> bool:
    # Before 3.13 CPython also treats relative __future__ imports as directives.
    return (
        isinstance(node, ast.ImportFrom)
        and node.module == "__future__"
        and (not py313plus or node.level == 0)
    )


def _future_import_position(node: NodeRef) -> bool:
    assert isinstance(node.node, ast.ImportFrom)
    if node.parent is None or node.position != ("Module", "body"):
        return False
    assert isinstance(node.parent.node, ast.Module)
    index = node.parent_attr_index
    assert index is not None
    if index:
        # Earlier directives have already checked their predecessors.
        previous = node.parent.node.body[index - 1]
        if not _is_future_import(previous) and not (
            index == 1
            and isinstance(previous, ast.Expr)
            and isinstance(previous.value, ast.Constant)
            and isinstance(previous.value.value, str)
        ):
            return False
    return True


def _minimum_import_level(node: ast.ImportFrom) -> int:
    # A missing module requires at least one leading dot.
    return 1 if node.module is None else 0


def _separate_annotation_scope(context: Context) -> bool:
    # On 3.9 even postponed annotations count as reads in the enclosing scope.
    return py314plus or (py310plus and context.future_annotations)


def _is_generic_annotation(node: NodeRef, position: tuple[str, str]) -> bool:
    if position == ("arg", "annotation"):
        arguments = node.parent
        function = arguments.parent if arguments is not None else None
        return function is not None and bool(getattr(function.node, "type_params", ()))
    return position in (
        ("FunctionDef", "returns"),
        ("AsyncFunctionDef", "returns"),
        ("ClassDef", "bases"),
        ("ClassDef", "keywords"),
    ) and bool(getattr(node.node, "type_params", ()))


_names_with_debug = (*identifier_pool(), "__debug__")
_reserved_bindings = {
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
}


def _binds_debug(child: NodeRef, context: Context) -> bool:
    # Before 3.14 this restriction was enforced during bytecode generation.
    if context.in_unevaluated_annotation:
        return False
    target = child.parent
    assert target is not None
    if child.position == ("Attribute", "attr"):
        # Older compilers permitted augmented assignments to this attribute.
        if target.position == ("AugAssign", "target") and not py314plus:
            return False
        return context.expr_context is ast.Store or (
            py314plus and context.expr_context is ast.Del
        )
    if child.position == ("Name", "id"):
        if py314plus and target.position == ("AnnAssign", "target"):
            # A parenthesized annotation without a value no longer binds
            # its name. Check simple annotations once the flag is known.
            assert target.parent is not None
            assignment = target.parent.node
            assert isinstance(assignment, ast.AnnAssign)
            return assignment.value is not None
        return context.expr_context is ast.Store or (
            py310plus and context.expr_context is ast.Del
        )
    return child.position in _reserved_bindings


_single_target_types = frozenset({"Name", "Attribute", "Subscript"})
_field_child_types = {
    ("JoinedStr", "values"): frozenset({"Constant", "FormattedValue"}),
    ("FormattedValue", "format_spec"): frozenset({"JoinedStr"}),
    ("AnnAssign", "target"): _single_target_types,
    ("AugAssign", "target"): _single_target_types,
    ("NamedExpr", "target"): frozenset({"Name"}),
}
if py312plus:
    _field_child_types["TypeAlias", "name"] = frozenset({"Name"})
if py314plus:
    _field_child_types["TemplateStr", "values"] = frozenset(
        {"Constant", "Interpolation"}
    )
    _field_child_types["Interpolation", "format_spec"] = frozenset({"JoinedStr"})

_delete_target_types = frozenset({"Name", "Attribute", "Subscript", "List", "Tuple"})
_target_types: dict[type[ast.expr_context], frozenset[str]] = {
    ast.Del: _delete_target_types,
    ast.Store: _delete_target_types | {"Starred"},
}

_minimum_list_lengths = {
    ("Module", "body"): 0,
    ("MatchOr", "patterns"): 2,
    ("BoolOp", "values"): 2,
    ("Import", "names"): 1,
    ("ImportFrom", "names"): 1,
    ("With", "items"): 1,
    ("AsyncWith", "items"): 1,
    ("TryStar", "handlers"): 1,
    ("Delete", "targets"): 1,
    ("Match", "cases"): 1,
    ("Set", "elts"): 1,  # An empty set has no set literal syntax.
    ("Compare", "ops"): 1,
    ("Assign", "targets"): 1,
}

# Expressions inside patterns are literals or dotted names.
_pattern_literals = frozenset({"Attribute", "Constant", "UnaryOp", "BinOp"})
_dotted_names = frozenset({"Attribute", "Name"})
_pattern_children = {
    ("MatchValue", "value"): _pattern_literals,
    ("MatchMapping", "keys"): _pattern_literals,
    ("MatchClass", "cls"): _dotted_names,
    ("Attribute", "value"): _dotted_names,
    ("UnaryOp", "op"): frozenset({"USub", "UAdd"} if py315plus else {"USub"}),
    ("UnaryOp", "operand"): frozenset({"Constant"}),
    ("BinOp", "left"): frozenset({"Constant", "UnaryOp"}),
    ("BinOp", "op"): frozenset({"Add", "Sub"}),
    ("BinOp", "right"): frozenset({"Constant"}),
}
_no_child_types: frozenset[str] = frozenset()
_pattern_singletons = FiniteValues((None, True, False))
_string_kind = FiniteValues(("u",))
_conversions = FiniteValues((-1, ord("s"), ord("r"), ord("a")))
_optional = (Placement.NONE, Placement.CHILD)
_none_only = (Placement.NONE,)
_child_only = (Placement.CHILD,)
# ASDL docstrings mark these integer fields optional, but the canonical
# representation always contains an integer.
_required_integers = {
    ("FormattedValue", "conversion"),
    ("Interpolation", "conversion"),
    ("ImportFrom", "level"),
    ("Import", "is_lazy"),
    ("ImportFrom", "is_lazy"),
}
_flag = FiniteValues((0, 1))
_zero = FiniteValues((0,))


def _pattern_values(node: NodeRef, context: Context) -> PatternValues:
    position = node.position
    kind: PatternKind
    key = node
    offset: int | float = 0
    sign = 1
    if position == ("UnaryOp", "operand"):
        assert node.parent is not None
        key = node.parent
        assert isinstance(key.node, ast.UnaryOp)
        sign = -1 if isinstance(key.node.op, ast.USub) else 1
        position = node.parent.position
        kind = "number"
    else:
        kind = "literal" if position[0] == "MatchValue" else "key"
    if position == ("BinOp", "left"):
        kind = "real"
    elif position == ("BinOp", "right"):
        kind = "imaginary"
        assert key.parent is not None
        key = key.parent
        assert isinstance(key.node, ast.BinOp)
        # A source probe can bypass the real-literal rule on the left.
        try:
            real = ast.literal_eval(key.node.left)
            if type(real) not in (int, float):
                raise Invalid("Expected a real literal in a complex pattern")
            # Folding a complex literal converts the real part to a double.
            offset = float(real)
        except (ValueError, TypeError, OverflowError) as error:
            raise Invalid("Invalid real part in a complex pattern") from error
        if isinstance(key.node.op, ast.Sub):
            sign = -sign
    # The key is registered only after its value has been chosen and checked.
    excluded = context.pattern_keys if key.position == ("MatchMapping", "keys") else ()
    return PatternValues(kind, excluded, offset, sign)


if sys.version_info >= (3, 14):
    JoinedStrOrTemplateStr: tuple[type[ast.JoinedStr] | type[ast.TemplateStr], ...] = (
        ast.JoinedStr,
        ast.TemplateStr,
    )
else:
    JoinedStrOrTemplateStr = (ast.JoinedStr,)


def _scope_statement(node: NodeRef) -> ast.AST:
    """Find the statement in the current module, function or class body."""
    while node.parent is not None:
        if node.position[1] == "body" and isinstance(
            node.parent.node, (ast.Module, deferred_definitions)
        ):
            break
        node = node.parent
    assert isinstance(node.node, ast.AST)
    return node.node


class StdGenerator(AstGenerator):
    replaying = False

    def _planned_match_case_names(self, node: NodeRef) -> set[str]:
        names = list(identifier_pool())
        self.rand.shuffle(names)
        return set(names[: self.rand.randint(0, len(names))])

    def _annotation_suspends_function(self, context: Context) -> bool:
        return context.in_unevaluated_annotation and (
            py311plus or context.comprehension is None
        )

    def _suspension_allowed(self, node_type: str, context: Context) -> bool:
        state = context.function
        if state is None or not state.has_value_return:
            return True
        if node_type == "Yield":
            return not self.use(state.is_async or state.has_annotation_await)
        return not self.use(
            not state.is_async
            and state.has_yield
            and self._annotation_suspends_function(context)
        )

    def prepare_optional_child(self, child: NodeRef, context: Context) -> bool:
        if self.choose_placement(child, context) is Placement.NONE:
            return False
        if child.position == ("Return", "value") and context.function is not None:
            context.function.has_value_return = True
        return True

    def prepare_node(
        self,
        node: NodeRef,
        context: Context,
    ) -> None:
        kind = node.info.name
        if kind in _blocks.PREPARE_NODES and not _blocks.prepare(
            node, kind, context, self.attr_length
        ):
            raise Invalid("Compiler block limit exceeded")
        prepare = self._preparations.get(kind)
        if prepare is not None:
            prepare(self, node, context)

    def _prepare_definition(self, node: NodeRef, context: Context) -> None:
        if isinstance(node.node, ast.ClassDef):
            context.keyword_names = set()
        if py312plus:
            context.type_parameters = TypeParameterState()

    def _prepare_suspension(self, node: NodeRef, context: Context) -> None:
        if isinstance(node.node, ast.Await):
            self._record_await(context)
        elif context.function is not None:
            context.function.has_yield = True

    def _record_await(self, context: Context) -> None:
        if not py311plus and context.comprehension is not None:
            context.comprehension.is_async = True
        state = context.function
        if (
            state is not None
            and not state.is_async
            and self._annotation_suspends_function(context)
        ):
            state.has_annotation_await = True

    def _prepare_arguments(self, node: NodeRef, context: Context) -> None:
        context.argument_names = set()

    def _prepare_call(self, node: NodeRef, context: Context) -> None:
        context.keyword_names = set()

    def _prepare_pattern(self, node: NodeRef, context: Context) -> None:
        if sys.version_info < (3, 10):
            return
        value = node.node
        if isinstance(value, ast.MatchClass):
            context.keyword_names = set()
            # Positional and keyword patterns share the same captures.
            self.attr_length(node, "patterns", context)
            self.attr_length(node, "kwd_patterns", context)
        elif isinstance(value, ast.MatchMapping):
            context.pattern_keys = set()

    _preparations: ClassVar[
        dict[str, Callable[[StdGenerator, NodeRef, Context], None]]
    ] = {
        "FunctionDef": _prepare_definition,
        "AsyncFunctionDef": _prepare_definition,
        "ClassDef": _prepare_definition,
        "TypeAlias": _prepare_definition,
        "Yield": _prepare_suspension,
        "YieldFrom": _prepare_suspension,
        "Await": _prepare_suspension,
        "arguments": _prepare_arguments,
        "Call": _prepare_call,
        "MatchMapping": _prepare_pattern,
        "MatchClass": _prepare_pattern,
    }

    def _choose_match_names(
        self,
        child: NodeRef,
        remaining: set[str],
        minimum: int,
        maximum: int,
    ) -> set[str]:
        """Return a fresh set for the child to consume after shared validation."""
        count = minimum if minimum == maximum else self.rand.randint(minimum, maximum)
        if count == len(remaining):
            return remaining.copy()
        if count == 0:
            return set()
        return set(self.rand.sample(sorted(remaining), count))

    def _split_required_match_names(self, context: Context, child: NodeRef) -> set[str]:
        """Allocate captures without leaving later children unable to finish."""
        node = child.parent
        assert node is not None
        _, attr = child.position
        index = child.parent_attr_index
        remaining = context.pending_captures
        count = len(remaining)
        if attr in ("name", "rest"):
            minimum, maximum = count, min(1, count)
        elif attr == "pattern":
            # MatchAs must keep one name for its own binding.
            minimum = maximum = max(0, count - 1)
        elif attr in ("patterns", "kwd_patterns"):
            assert index is not None
            last = index == self.attr_length(node, attr, context) - 1
            if node.info.name == "MatchClass" and attr == "patterns":
                last = last and not node.lengths["kwd_attrs"]
            # The last subpattern must finish, except for a possible **rest.
            reserve = 1 if node.info.name == "MatchMapping" else 0
            minimum = max(0, count - reserve) if last else 0
            maximum = count
        else:
            return set()
        if minimum > maximum:
            raise Invalid("Too many captures for the remaining fields")
        names = self._choose_match_names(child, remaining, minimum, maximum)
        if not names <= remaining or not minimum <= len(names) <= maximum:
            raise Invalid("Capture allocation cannot satisfy the remaining fields")
        remaining.difference_update(names)
        return names

    def allowed_placements(
        self, child: NodeRef, context: Context
    ) -> tuple[Placement, ...]:
        assert child.parent is not None
        parent = child.parent.node
        position = child.position
        kind, attr = position
        if attr == "type_comment":
            # The source round-trip uses the default parser without type comments.
            if self.use():
                return _none_only
        elif position in _required_integers:
            if self.use():
                return _child_only
        elif position == ("Return", "value"):
            if context.function is not None and self.use(
                context.function.is_async_generator
            ):
                return _none_only
        elif attr == "format_spec":
            allowed = self.allowed_child_types(child, "expr", context)
            if self.use(not self.child_allowed(child, allowed, "JoinedStr", context)):
                return _none_only
            # Early template parsers misread '!' in expression text when a
            # format spec follows without an explicit conversion.
            if (
                sys.version_info >= (3, 14)
                and isinstance(parent, ast.Interpolation)
                and template_not_equal_parser_bug
                and parent.conversion == -1
            ):
                text = (
                    parent.str if isinstance(parent.str, str) else unparse(parent.value)
                )
                if self.use("!" in text):
                    return _none_only
        elif attr == "default_value" and kind in _type_parameter_nodes:
            if self.use(context.type_parameters.default_seen):
                return _child_only
        elif position == ("ExceptHandler", "name"):
            assert isinstance(parent, ast.ExceptHandler)
            if self.use(parent.type is None) or not _blocks.handler_name_allowed(
                context
            ):
                return _none_only
        elif position == ("Raise", "cause"):
            assert isinstance(parent, ast.Raise)
            if self.use(parent.exc is None):
                return _none_only
        elif position == ("Constant", "kind"):
            assert isinstance(parent, ast.Constant)
            if self.use(
                not isinstance(parent.value, str)
                or child.parent.position
                in (("JoinedStr", "values"), ("TemplateStr", "values"))
            ):
                return _none_only
        elif position == ("arg", "annotation"):
            arguments_ref = child.parent.parent
            if self.use(
                arguments_ref is not None
                and arguments_ref.parent is not None
                and isinstance(arguments_ref.parent.node, ast.Lambda)
            ):
                return _none_only
        elif position == ("ExceptHandler", "type"):
            handler = child.parent
            if handler.position == ("TryStar", "handlers"):
                return _child_only
            if handler.position == ("Try", "handlers"):
                assert handler.parent is not None
                if handler.parent_attr_index != handler.parent.lengths["handlers"] - 1:
                    return _child_only
        elif position in _match_bindings:
            if context.pending_captures:
                return _child_only
            if (
                position == ("MatchAs", "name")
                and getattr(parent, "pattern") is not None
            ):
                raise Invalid("A capture name is required after a nested pattern")
            return _none_only
        elif position == ("MatchAs", "pattern"):
            if not context.allow_irrefutable_pattern and self.use():
                return _child_only
            if context.pending_captures:
                return _child_only
            # Without an enclosing capture name only a wildcard is possible.
            if not context.match_as_has_name:
                return _none_only
        return _optional

    def builtin_values(
        self, child: NodeRef, context: Context
    ) -> Values[GeneratedValue] | None:
        position = child.position
        if position == ("Constant", "kind"):
            return _string_kind
        if position in (
            ("FormattedValue", "conversion"),
            ("Interpolation", "conversion"),
        ):
            return _conversions
        if position == ("AnnAssign", "simple"):
            assert child.parent is not None
            assert isinstance(child.parent.node, ast.AnnAssign)
            return _flag if isinstance(child.parent.node.target, ast.Name) else _zero
        if position == ("comprehension", "is_async"):
            if (
                context.can_await
                and _blocks.async_loop(context, apply=False)
                and self._suspension_allowed("Await", context)
            ):
                return _flag
            return _zero
        if py315plus and position in (("Import", "is_lazy"), ("ImportFrom", "is_lazy")):
            assert child.parent is not None
            node = child.parent.node
            if not context.in_lazy_import:
                return _zero
            if isinstance(node, ast.ImportFrom) and (
                _is_future_import(node)
                or any(alias.name == "*" for alias in node.names)
            ):
                return _zero
            return _flag

        if position == ("MatchSingleton", "value"):
            return _pattern_singletons
        if position != ("Constant", "value"):
            return None

        constant = child.parent
        assert constant is not None
        if context.in_pattern_expression:
            return _pattern_values(constant, context)
        if constant.position in (("JoinedStr", "values"), ("TemplateStr", "values")):
            assert constant.parent is not None
            text = constant.parent
            assert isinstance(text.node, JoinedStrOrTemplateStr)
            index = constant.parent_attr_index
            in_spec = _is_format_spec(text)
            empty_tail = (
                format_spec_trailing_empty_text
                and in_spec
                and index is not None
                and index == text.lengths["values"] - 1
                and index > 0
                and isinstance(text.node.values[index - 1], ast.FormattedValue)
            )
            legacy_depth = 0 if py312plus else context.fstring_value_depth
            return StringValues(
                nonempty=not empty_tail,
                nested_format_spec=in_spec and legacy_depth > 0,
                legacy_depth=legacy_depth,
            )
        if not py312plus and context.fstring_value_depth > 0:
            return EscapeFreeConstants(context.fstring_value_depth)
        return None

    def _module_name(self) -> str:
        names = identifier_pool()
        name = self.rand.choice(names)
        if self.rand.choice((False, True)):
            name += "." + self.rand.choice(names)
        return name

    def _import_name(self, alias: NodeRef, context: Context) -> str:
        owner = alias.parent
        if owner is not None and isinstance(owner.node, ast.ImportFrom):
            if owner.node.module == "__future__":
                return self.rand.choice(("annotations", "division"))
            if _star_import_allowed(alias, context) and self.rand.choice((False, True)):
                return "*"
            return self.rand.choice(identifier_pool())
        return self._module_name()

    def choose_builtin(
        self, child: NodeRef, info: BuiltinNodeType, context: Context
    ) -> GeneratedValue:
        position = child.position
        if info.kind == "identifier":
            if position in _match_bindings:
                if len(context.pending_captures) != 1:
                    raise Invalid("Expected one capture name")
                (name,) = context.pending_captures
                return name
            if position == ("ImportFrom", "module"):
                assert child.parent is not None
                if _future_import_position(child.parent) and self.rand.choice(
                    (False, True)
                ):
                    return "__future__"
                return self._module_name()
            if position == ("alias", "name"):
                assert child.parent is not None
                return self._import_name(child.parent, context)
            if position == ("Name", "id") and context.expr_context is ast.Load:
                return self.rand.choice(_names_with_debug)
            used_names = _identifier_names(position, context)
            names = (
                available_identifiers(used_names)
                if used_names is not None and self.use()
                else identifier_pool()
            )
            if context.in_unevaluated_annotation and (
                used_names is None or "__debug__" not in used_names
            ):
                return self.rand.choice((*names, "__debug__"))
            return self.rand.choice(names)
        if position == ("Interpolation", "str") and self.use():
            # Derive expression text when unparsing, including after scope changes.
            return None
        if position == ("ImportFrom", "level"):
            assert child.parent is not None
            node = child.parent.node
            assert isinstance(node, ast.ImportFrom)
            if node.module == "__future__":
                return 0
            minimum = _minimum_import_level(node)
            if minimum and not self.use():
                minimum = 0
            return self.rand.randint(minimum, 5)

        values = self.builtin_values(child, context)
        if values is not None and self.use():
            value = values.generate(self.rand)
            assert values.accepts(value), "Value generator violated its own constraints"
            return value
        if info.kind == "int":
            return self.rand.randint(0, 5)
        if info.kind == "string":
            return self.rand.choice(("some text", ""))
        assert info.kind == "constant"
        return sample_constant(self.rand)

    def allowed_child_types(
        self, node: NodeRef, ast_type_name: str, context: Context
    ) -> frozenset[str] | None:
        if context.in_pattern_expression and ast_type_name in (
            "expr",
            "unaryop",
            "operator",
        ):
            return _pattern_children.get(node.position, _no_child_types)
        if ast_type_name != "expr":
            return None

        allowed = _field_child_types.get(node.position)
        if context.expr_context is ast.Load:
            return allowed
        targets = _target_types[context.expr_context]
        return targets if allowed is None else allowed & targets

    def check_child(self, node: NodeRef, child_name: str, context: Context) -> None:
        par = node.parent
        assert par is not None

        if (
            py312plus
            and not py313plus
            and (child_name in comprehensions or child_name == "Lambda")
            and context.in_type_scope
            and context.scope_kind == "class"
            # 3.12 skips this bytecode check for postponed method annotations.
            and not context.in_omitted_annotation
        ):
            raise Invalid("Cannot use this expression in a class annotation scope")

        check = self._child_checks.get(child_name)
        if check is not None:
            check(self, node, par, context)
        if child_name in _blocks.CHECK_NODES and not _blocks.allowed(
            child_name, context
        ):
            raise Invalid("Compiler block limit exceeded")

    def _check_loop_control(
        self, node: NodeRef, par: NodeRef, context: Context
    ) -> None:
        if not context.in_loop:
            raise Invalid

    def _check_constant(self, node: NodeRef, par: NodeRef, context: Context) -> None:
        if node.position in (
            ("JoinedStr", "values"),
            ("TemplateStr", "values"),
        ) and isinstance(par.node, JoinedStrOrTemplateStr):
            if self.use(
                bool(par.node.values) and isinstance(par.node.values[-1], ast.Constant)
            ):
                raise Invalid("Adjacent string text parts do not round-trip")
            if (
                format_spec_trailing_empty_text
                and _is_format_spec(par)
                and node.parent_attr_index == par.lengths["values"] - 2
                and self.use()
            ):
                # Leave an expression slot before the mandatory trailing text.
                raise Invalid("A format-spec text tail needs a preceding expression")

    def _check_async_statement(
        self, node: NodeRef, par: NodeRef, context: Context
    ) -> None:
        if not context.can_await:
            raise Invalid

    def _check_await(self, node: NodeRef, par: NodeRef, context: Context) -> None:
        if not context.can_await:
            raise Invalid
        if not self._suspension_allowed("Await", context):
            raise Invalid("Async generators cannot return a value")

    def _check_formatted_value(
        self, node: NodeRef, par: NodeRef, context: Context
    ) -> None:
        if type(par.node) is not ast.JoinedStr:
            # TODO: doc says this should be valid, maybe a bug in the python doc
            # see https://github.com/python/cpython/issues/111257
            raise Invalid
        if context.fstring_format_depth > f_string_format_limit:
            raise Invalid("Format-spec replacement fields nested too deeply")
        if (
            format_spec_trailing_empty_text
            and _is_format_spec(par)
            and node.parent_attr_index == par.lengths["values"] - 1
        ):
            raise Invalid("This parser requires a trailing format-spec text part")

    def _check_interpolation(
        self, node: NodeRef, par: NodeRef, context: Context
    ) -> None:
        if sys.version_info >= (3, 14) and type(par.node) is not ast.TemplateStr:
            raise Invalid

    def _check_joined_str(self, node: NodeRef, par: NodeRef, context: Context) -> None:
        if context.fstring_value_depth >= f_string_expr_limit:
            raise Invalid

    def _check_match_star(self, node: NodeRef, par: NodeRef, context: Context) -> None:
        if sys.version_info < (3, 10):
            raise Invalid
        if not isinstance(par.node, ast.MatchSequence):
            raise Invalid
        # Removing another star later could discard its assigned captures.
        if any(isinstance(pattern, ast.MatchStar) for pattern in par.node.patterns):
            raise Invalid
        if len(context.pending_captures) > 1:
            raise Invalid

    def _check_literal_pattern(
        self, node: NodeRef, par: NodeRef, context: Context
    ) -> None:
        if context.pending_captures:
            raise Invalid

    def _check_match_as(self, node: NodeRef, par: NodeRef, context: Context) -> None:
        if not context.allow_irrefutable_pattern and not context.pending_captures:
            raise Invalid("A refutable pattern cannot be a bare wildcard")

    def _check_named_expr(self, node: NodeRef, par: NodeRef, context: Context) -> None:
        if context.in_comprehension_iter or context.in_comprehension_target:
            raise Invalid
        if context.comprehension is not None and context.scope_kind == "class":
            # SyntaxError: assignment expression within a comprehension cannot be used in a class body
            raise Invalid
        if context.in_type_scope:
            raise Invalid("Assignment expression in a type scope")
        if context.in_restricted_annotation:
            raise Invalid

    def _check_nonlocal(self, node: NodeRef, par: NodeRef, context: Context) -> None:
        if context.scope_kind == "module" or self.use(
            context.scope.bound <= context.scope.type_params
        ):
            raise Invalid

    def _check_return(self, node: NodeRef, par: NodeRef, context: Context) -> None:
        if context.scope_kind != "function":
            raise Invalid
        if context.in_trystar_handler:
            # SyntaxError: 'break', 'continue' and 'return' cannot appear in an except* block
            raise Invalid

    def _check_slice(self, node: NodeRef, par: NodeRef, context: Context) -> None:
        p_info = node.position
        if not (
            p_info == ("Subscript", "slice")
            or (
                p_info == ("Tuple", "elts")
                and par.parent is not None
                and par.position == ("Subscript", "slice")
            )
        ):
            raise Invalid

    def _check_starred(self, node: NodeRef, par: NodeRef, context: Context) -> None:
        p_info = node.position
        if sys.version_info < (3, 9, 1) and context.expr_context is ast.Store:
            # bpo-41979 added unpacking to with-item targets in Python 3.9.1.
            target = par
            while target.position in (("Tuple", "elts"), ("List", "elts")):
                assert target.parent is not None
                target = target.parent
            if target.position == ("withitem", "optional_vars"):
                raise Invalid("Starred with-item target requires Python 3.9.1")
        if context.in_omitted_annotation:
            if context.expr_context is ast.Store and p_info != ("Starred", "value"):
                return
            # PEP 701 parses a lone star in a replacement field. Only
            # bytecode generation rejects it in an evaluated expression.
            if py312plus and p_info in (
                ("FormattedValue", "value"),
                ("Interpolation", "value"),
            ):
                return
        # py311+: *args can have a TypeVarTuple annotation: def f(*x: *Ts)
        if (
            py311plus
            and p_info == ("arg", "annotation")
            and par.position == ("arguments", "vararg")
        ):
            return
        # py3.13+: TypeVarTuple default_value is a Starred expression: def f[*Ts = *int]()
        if py313plus and p_info == ("TypeVarTuple", "default_value"):
            return
        # py3.15+: starred expressions are allowed as comprehension elements
        # (e.g. {*x for x in y}, [*x for x in y], (*x for x in y)) — but NOT
        # in DictComp.key or DictComp.value.
        if py315plus and p_info in (
            ("SetComp", "elt"),
            ("ListComp", "elt"),
            ("GeneratorExp", "elt"),
        ):
            return
        if p_info not in (
            ("Tuple", "elts"),
            ("Call", "args"),
            ("List", "elts"),
            ("Set", "elts"),
            ("ClassDef", "bases"),
        ):
            raise Invalid
        if (
            context.expr_context is ast.Store
            and isinstance(par.node, (ast.List, ast.Tuple))
            and any(isinstance(element, ast.Starred) for element in par.node.elts)
        ):
            # Only prior direct siblings have been placed here. Nested targets
            # have their own sequence; expression unpacking has no such limit.
            raise Invalid("Multiple starred targets in one unpacking sequence")
        if p_info != ("Tuple", "elts"):
            return
        if not py311plus and par.position == ("Subscript", "slice"):
            # Unpacking directly in a subscript requires Python 3.11.
            raise Invalid

        # A bare annotation such as a[*xs]: T forbids starred indices even
        # through nested tuples. A list or other expression ends the index.
        while par.position == ("Tuple", "elts") and par.parent is not None:
            par = par.parent
        subscript = par.parent
        if (
            par.position == ("Subscript", "slice")
            and subscript is not None
            and subscript.position == ("AnnAssign", "target")
            and subscript.parent is not None
            and isinstance(subscript.parent.node, ast.AnnAssign)
            and subscript.parent.node.value is None
        ):
            raise Invalid("Starred index in an annotated assignment without a value")

    def _check_yield(self, node: NodeRef, par: NodeRef, context: Context) -> None:
        # Python 3.9 allows yield in postponed annotations even at module
        # and class scope. Comprehension restrictions still apply.
        if context.scope_kind != "function" and not context.in_unevaluated_annotation:
            raise Invalid
        if context.comprehension is not None:
            # SyntaxError: 'yield' inside list comprehension
            raise Invalid
        if context.in_type_scope:
            # SyntaxError in type scopes (TypeAlias.value, TypeVar.bound, type-param
            # default_value): no generator function frame exists to yield from.
            raise Invalid
        if context.in_restricted_annotation:
            # Lazy (3.14+) and postponed annotations forbid yield directly in
            # arg.annotation / returns / AnnAssign.annotation.
            # ClassDef.bases/keywords are still eagerly evaluated, so yield is allowed.
            raise Invalid
        if not self._suspension_allowed("Yield", context):
            raise Invalid("Async generators cannot return a value")

    def _check_yield_from(self, node: NodeRef, par: NodeRef, context: Context) -> None:
        # Unevaluated local annotations can contain yield from even in
        # an async function. All other restrictions are shared with yield.
        if context.can_await and not context.in_unevaluated_annotation:
            raise Invalid
        self._check_yield(node, par, context)

    _child_checks: ClassVar[
        dict[str, Callable[[StdGenerator, NodeRef, NodeRef, Context], None]]
    ] = {
        "AsyncFor": _check_async_statement,
        "AsyncWith": _check_async_statement,
        "Await": _check_await,
        "Break": _check_loop_control,
        "Constant": _check_constant,
        "Continue": _check_loop_control,
        "FormattedValue": _check_formatted_value,
        "Interpolation": _check_interpolation,
        "JoinedStr": _check_joined_str,
        "MatchAs": _check_match_as,
        "MatchSingleton": _check_literal_pattern,
        "MatchStar": _check_match_star,
        "MatchValue": _check_literal_pattern,
        "NamedExpr": _check_named_expr,
        "Nonlocal": _check_nonlocal,
        "Return": _check_return,
        "Slice": _check_slice,
        "Starred": _check_starred,
        "Yield": _check_yield,
        "YieldFrom": _check_yield_from,
    }

    def _prepare_pattern_child(
        self,
        context: Context,
        ctx: Context,
        child: NodeRef,
    ) -> None:
        node = child.parent
        assert node is not None
        position = child.position
        node_type, _ = position
        if node_type == "MatchAs":
            ctx.match_as_has_name = bool(context.pending_captures)

        if position == ("match_case", "pattern"):
            owner = node.parent
            last_case = True
            if owner is not None:
                last_case = node.parent_attr_index == owner.lengths["cases"] - 1
            ctx.allow_irrefutable_pattern = (
                getattr(node.node, "guard") is not None or last_case
            )
            ctx.pending_captures = self._planned_match_case_names(node)
            ctx.in_match_case_pattern = True
        elif context.in_match_case_pattern:
            if position == ("MatchOr", "patterns"):
                last = child.parent_attr_index == node.lengths["patterns"] - 1
                ctx.allow_irrefutable_pattern = (
                    context.allow_irrefutable_pattern and last
                )
                # Every alternative must consume all the same names. Only
                # the final one consumes the parent's set directly.
                if not last:
                    ctx.pending_captures = context.pending_captures.copy()
            elif node_type in (
                "MatchAs",
                "MatchStar",
                "MatchMapping",
                "MatchSequence",
                "MatchClass",
            ):
                if node_type != "MatchAs":
                    # A wildcard inside a container does not make the entire
                    # sequence, mapping or class pattern irrefutable.
                    ctx.allow_irrefutable_pattern = True
                ctx.pending_captures = self._split_required_match_names(context, child)

    @staticmethod
    def _enter_body(ctx: Context, kind: str) -> None:
        ctx.function = (
            FunctionState(is_async=kind == "AsyncFunctionDef")
            if kind in ("FunctionDef", "AsyncFunctionDef")
            else None
        )
        ctx.scope_kind = "class" if kind == "ClassDef" else "function"
        _blocks.enter_body(ctx)
        ctx.can_await = kind == "AsyncFunctionDef" or ctx.in_unevaluated_annotation
        ctx.in_loop = False
        ctx.in_comprehension_target = False
        ctx.in_type_scope = False
        ctx.in_restricted_annotation = False
        if ctx.scope_kind == "function":
            ctx.in_trystar_handler = False
        if kind != "Lambda":
            ctx.in_lazy_import = False

    def _enter_comprehension_scope(self, ctx: Context, generator: bool) -> None:
        # Results, targets, filters and later iterables share the same scope.
        # Only the first iterable belongs to the enclosing scope.
        if generator:
            ctx.function = None
        if generator or ctx.in_unevaluated_annotation:
            ctx.can_await = True
        elif not py311plus:
            # Generation needs an existing suspension. Replay can encounter
            # one later, so check the enclosing scope again on completion.
            plan = ctx.comprehension
            assert plan is not None
            if plan.enclosing is not None:
                ctx.can_await = self.replaying or plan.enclosing.is_async
        ctx.in_comprehension_target = False
        ctx.in_restricted_annotation = False

    def _comprehension_context(self, ctx: Context, kind: str, attr: str) -> None:
        if attr != "generators":
            _blocks.enter_result(ctx)
            self._enter_comprehension_scope(ctx, kind == "GeneratorExp")

    def _clause_context(self, ctx: Context, node: NodeRef, attr: str) -> None:
        if attr == "iter":
            _blocks.enter_iterable(ctx, node.parent_attr_index)
            ctx.in_comprehension_iter = True
            if node.parent_attr_index == 0:
                return
        assert node.parent is not None
        self._enter_comprehension_scope(
            ctx, isinstance(node.parent.node, ast.GeneratorExp)
        )
        ctx.in_comprehension_target = attr == "target"

    @staticmethod
    def _annotation_context(
        ctx: Context, node: NodeRef, position: tuple[str, str]
    ) -> None:
        # Generic defaults still execute in the defining function. Enter
        # the type scope at each annotation, never at the arguments node.
        type_scope = position in _type_scope_fields or (
            py312plus and _is_generic_annotation(node, position)
        )
        if type_scope:
            ctx.in_type_scope = True
            ctx.can_await = False
        if position in _annotation_fields:
            ctx.in_restricted_annotation = _separate_annotation_scope(ctx)
            if ctx.in_restricted_annotation:
                ctx.function = None
            local = (
                position == ("AnnAssign", "annotation") and ctx.scope_kind == "function"
            )
            if py314plus:
                ctx.can_await = False
                # Non-simple annotations are also validated in an evaluated
                # position by the sample runner.
                ctx.in_omitted_annotation = (local or ctx.future_annotations) and (
                    not isinstance(node.node, ast.AnnAssign) or bool(node.node.simple)
                )
            elif ctx.future_annotations:
                # On CPython 3.9 only simple names get postponed annotations at
                # module and class scope, even with the future directive.
                if (
                    not py310plus
                    and isinstance(node.node, ast.AnnAssign)
                    and not node.node.simple
                    and ctx.scope_kind != "function"
                ):
                    return
                ctx.in_unevaluated_annotation = True
                ctx.can_await = not py310plus
            elif local:
                ctx.in_unevaluated_annotation = True
                ctx.can_await = True
            if not py314plus:
                ctx.in_omitted_annotation = ctx.in_unevaluated_annotation

        if type_scope or (py314plus and position in _annotation_fields):
            ctx.function = None
            _blocks.enter_annotation(ctx)

    def context_before(self, context: Context, child: NodeRef, field: Field) -> Context:
        position = child.position
        kind, attr = position
        # Leaf values read their owner's context. Captures need a share of the
        # pattern names and is_async belongs to its comprehension's scope.
        if (
            isinstance(field.info, BuiltinNodeType)
            and not context.in_match_case_pattern
            and kind != "comprehension"
        ):
            return context

        node = child.parent
        assert node is not None
        ctx = context.copy()
        if position == ("Lambda", "body"):
            self._enter_body(ctx, kind)
        elif kind in comprehensions:
            self._comprehension_context(ctx, kind, attr)
        elif kind == "comprehension":
            self._clause_context(ctx, node, attr)
        elif kind in ("Try", "TryStar"):
            ctx.in_lazy_import = False
            if position == ("TryStar", "handlers"):
                ctx.in_loop = False
                ctx.in_trystar_handler = True
        elif attr == "body" and kind in ("For", "While", "AsyncFor"):
            ctx.in_loop = True

        if kind in _annotation_owners:
            self._annotation_context(ctx, node, position)

        if py310plus and (
            position == ("match_case", "pattern")
            or kind == "MatchAs"
            or context.in_match_case_pattern
        ):
            self._prepare_pattern_child(context, ctx, child)
        if position in (
            ("MatchValue", "value"),
            ("MatchMapping", "keys"),
            ("MatchClass", "cls"),
        ):
            ctx.in_pattern_expression = True

        # A new literal starts its own format-spec nesting count.
        if kind in ("JoinedStr", "TemplateStr") and not _is_format_spec(node):
            ctx.fstring_format_depth = 0
        elif attr == "format_spec" and kind in ("FormattedValue", "Interpolation"):
            ctx.fstring_format_depth += 1
        elif position == ("FormattedValue", "value"):
            ctx.fstring_value_depth += 1

        if field.expr_context is not None:
            ctx.expr_context = field.expr_context
        if kind in _blocks.STATEMENT_NODES and not _blocks.enter_statement(
            ctx, node, position
        ):
            raise Invalid("Compiler block limit exceeded")
        return ctx

    def _record_identifier(self, child: NodeRef, context: Context, value: str) -> None:
        kind, attr = child.position
        node = child.parent
        assert node is not None
        parent = node.node
        if attr == "name" and isinstance(parent, ast.alias):
            if value == "*" and not _star_import_allowed(node, context):
                raise Invalid(
                    "Expected a single unaliased star in a module-level from import"
                )
            if parent.asname is None and self.use(
                value.partition(".")[0] == "__debug__"
            ):
                raise Invalid("Import binds __debug__ without an alias")
            return
        if (
            value == "__classdict__"
            and _reserved_classdict
            and kind in _type_parameter_nodes
        ):
            raise Invalid("Reserved type parameter name")
        used_names = _identifier_names(child.position, context)
        if used_names is not None:
            # Parameter names are local symbols. Call keywords and
            # class-pattern attributes keep their spelling.
            # A class provides its own prefix after its name is known.
            private = kind == "arg" or (
                kind in _type_parameter_nodes and node.position[0] != "ClassDef"
            )
            name = context.scope.mangle(value) if private else value
            if name in used_names:
                raise Invalid("Duplicate parameter, keyword or pattern attribute")
            used_names.add(name)

    def _record_mapping_key(self, context: Context, value: ast.AST) -> None:
        try:
            key = ast.literal_eval(value)
        except (ValueError, TypeError):
            return  # Attribute keys are resolved at runtime.
        try:
            duplicate = key in context.pattern_keys
        except TypeError as error:
            # The valid-source probe can bypass the key-type rule.
            raise Invalid("Unhashable literal key in mapping pattern") from error
        if self.use(duplicate):
            raise Invalid("Duplicate literal key in mapping pattern")
        context.pattern_keys.add(key)

    def context_after(
        self, context: Context, child_context: Context, child: NodeRef
    ) -> None:
        kind, attr = child.position

        node = child.parent
        assert node is not None
        parent = node.node
        value: Any = child.node
        if not py311plus and isinstance(value, COMPREHENSIONS):
            plan = child_context.comprehension
            assert plan is not None
            if plan.needs_async and not plan.is_async:
                raise Invalid("Async comprehension in a synchronous comprehension")
            if (
                plan.is_async
                and plan.enclosing is not None
                and not isinstance(value, ast.GeneratorExp)
                and not child_context.in_unevaluated_annotation
            ):
                plan.enclosing.needs_async = True
        if value == "__debug__" and self.use(_binds_debug(child, context)):
            raise Invalid("Cannot bind __debug__ at this position")
        if attr in ("arg", "name", "kwd_attrs") and isinstance(value, str):
            self._record_identifier(child, context, value)
        elif (
            attr == "format_spec"
            and sys.version_info >= (3, 14)
            and isinstance(parent, ast.Interpolation)
            and self.use(parent.str is not None)
            and not interpolation_text_matches(parent)
        ):
            raise Invalid("Interpolation text does not match its expression")
        elif attr == "names" and kind == "Global" and context.function is not None:
            assert context.function.global_names is not None
            context.function.global_names.add(context.scope.mangle(value))
        elif attr == "target" and kind == "NamedExpr" and context.function is not None:
            names = context.function.global_names
            if (
                names
                and context.scope.mangle(value.id) in names
                and not _blocks.binding_cleanup(context, apply=True)
            ):
                raise Invalid("Global walrus exceeds compiler block limit")
        # A declaration may precede an annotation of the same name.
        elif attr == "simple" and value and isinstance(parent, ast.AnnAssign):
            if isinstance(parent.target, ast.Name):
                if parent.target.id == "__debug__":
                    raise Invalid("Cannot annotate __debug__")
                context.scope.annotated_names.add(
                    context.scope.mangle(parent.target.id)
                )
        elif attr == "type_params" and py313plus and value.default_value is not None:
            context.type_parameters.default_seen = True
        elif attr == "level" and isinstance(parent, ast.ImportFrom):
            if not isinstance(value, int) or value < _minimum_import_level(parent):
                raise Invalid("Invalid relative import level")
            if self.use(
                _is_future_import(parent)
                and (
                    not _future_import_position(node)
                    or any(
                        a.name not in __future__.all_feature_names for a in parent.names
                    )
                )
            ):
                raise Invalid("Invalid future import position or feature")
        elif (
            attr == "body"
            and isinstance(parent, ast.Module)
            and isinstance(value, ast.ImportFrom)
            and _is_future_import(value)
            and any(alias.name == "annotations" for alias in value.names)
        ):
            context.future_annotations = True
        elif attr == "is_async" and value and isinstance(parent, ast.comprehension):
            self._record_await(child_context)
            if not _blocks.async_loop(context, apply=True):
                raise Invalid("Compiler block limit exceeded")
        elif attr == "keys" and kind == "MatchMapping":
            self._record_mapping_key(context, value)

        if not py310plus or not child_context.in_match_case_pattern:
            return

        if child.position in (("MatchClass", "cls"), ("MatchValue", "value")):
            # At the start of a pattern, _ is a wildcard. Mapping keys
            # and attributes after a dot allow it as an ordinary name.
            while isinstance(value, ast.Attribute):
                value = value.value
            if isinstance(value, ast.Name) and value.id == "_":
                raise Invalid("A wildcard cannot start a class or value pattern")
        elif child.position in _match_bindings:
            if value == "_":
                raise Invalid("The wildcard cannot bind a capture name")
            expected = set() if value is None else {value}
            if child_context.pending_captures != expected:
                raise Invalid("Binding does not match the assigned capture")
        elif attr in ("pattern", "patterns", "kwd_patterns"):
            if child_context.pending_captures:
                raise Invalid("Pattern does not bind its assigned capture names")

    def _choose_declaration_names(self, names: Sequence[str]) -> list[str]:
        return self.rand.sample(names, self.rand.randint(1, min(len(names), 6)))

    def _choose_walrus_name(self, allowed: Callable[[str], bool]) -> str:
        # Keep the ordinary identifier pool when possible, extending it when
        # every usual name is taken by iteration targets.
        candidates = identifier_pool()
        available = [name for name in candidates if allowed(name)]
        if self.use(len(available) != len(candidates)):
            if not available:
                index = len(candidates)
                while not allowed(f"name_{index}"):
                    index += 1
                available = [f"name_{index}"]
            return self.rand.choice(available)
        return self.rand.choice(candidates)

    def defer_field(
        self,
        node: NodeRef,
        field: Field,
        context: Context,
        depth: int,
    ) -> bool:
        _, attr = field.position
        if attr == "body":
            context.scope.bodies.append((node, field, context, depth))
            return True
        if attr == "names":
            context.scope.has_declarations = True
            if (
                not self.replaying
                and isinstance(node.node, ast.Global)
                and context.function is not None
            ):
                context.function.global_names = None
            return not self.replaying

        assert attr == "id" and isinstance(node.node, ast.Name)
        if node.position != ("NamedExpr", "target") or context.comprehension is None:
            return False
        context.scope.walrus_targets[node.node] = _scope_statement(node)
        if self.replaying:
            return False
        # Keep the partial tree printable for the template format-spec rule.
        node.node.id = "_pending_walrus"
        return True

    def finish_generation(self, result: ast.AST, context: Context) -> ast.AST:
        return self._finish_scope(result, context)

    def _finish_scope(
        self,
        tree: ast.AST,
        context: Context,
        owner: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef | None = None,
    ) -> ast.AST:
        # Each completed body is wrapped in a Module. Since 3.13 CPython
        # converts its leading docstring to UTF-8 when cleaning indentation.
        if py313plus and isinstance(tree, ast.Module):
            docstring = ast.get_docstring(tree, clean=False)
            if docstring and not encodable_as_utf8(docstring):
                raise Invalid("Docstring cannot be encoded as UTF-8")

        inherited = context.scope
        if inherited.walrus_targets:
            resolve_walrus_targets(
                inherited, self._choose_walrus_name, replaying=self.replaying
            )

        params = getattr(owner, "type_params", ())
        if params:
            symbols = {inherited.mangle(param.name) for param in params}
            if len(symbols) != len(params):
                raise Invalid("Duplicate type parameter")
            inherited.bound |= symbols
            inherited.type_params |= symbols

        # A class local can shadow a type parameter without adding a
        # closure binding. Otherwise only functions need a scan for locals.
        if inherited.has_declarations or (
            inherited.bodies
            and owner is not None
            and (inherited.type_params or not isinstance(owner, ast.ClassDef))
        ):
            tree = self._resolve_declarations(tree, context, owner)

        if isinstance(owner, ast.ClassDef) and inherited.bodies:
            inherited.bound |= _class_cells

        if owner is not None:
            assert isinstance(tree, ast.Module)
            owner.body = tree.body

        # Nested bodies inherit the completed bindings of this scope.
        for node, field, enclosing, depth in inherited.bodies:
            definition = node.node
            assert isinstance(definition, deferred_definitions)
            body_context = enclosing.copy()
            body_context.scope = inherited.nested(definition)
            # All statements share one function state and block budget.
            self._enter_body(body_context, node.info.name)
            self.generate_field(node, field, body_context, depth)
            body = ast.Module(body=definition.body, type_ignores=[])
            self._finish_scope(body, body_context, definition)
        inherited.bodies.clear()
        return tree

    def _resolve_declarations(
        self,
        tree: ast.AST,
        context: Context,
        owner: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef | None,
    ) -> ast.AST:
        inherited = context.scope
        parameters = (
            {inherited.mangle(arg.arg) for arg in arguments(owner)}
            if isinstance(owner, (ast.FunctionDef, ast.AsyncFunctionDef))
            else set()
        )
        declarations = ScopeDeclarations(
            parameters=parameters,
            scope=inherited,
            is_module_scope=owner is None,
            separate_annotations=_separate_annotation_scope(context),
            choose_names=self._choose_declaration_names,
        )
        if isinstance(owner, ast.ClassDef) and getattr(owner, "type_params", None):
            # CPython binds this attribute before visiting the class body.
            declarations.name_assigned("__type_params__")
        tree = declarations.visit(tree)
        if inherited.bodies:
            if inherited.type_params:
                inherited.type_params -= declarations.locals - declarations.used_globals
            if isinstance(owner, (ast.FunctionDef, ast.AsyncFunctionDef)):
                inherited.bound = (
                    inherited.bound | declarations.locals
                ) - declarations.used_globals
        return tree

    def choose_list_length(
        self,
        node: NodeRef,
        attrs: tuple[str, ...],
        minimum: int,
        maximum: int | None,
    ) -> int:
        if node.info.name == "arguments" and attrs[0] == "defaults":
            # Keep every number of trailing positional defaults equally likely.
            assert maximum is not None
            return self.rand.randint(minimum, maximum)
        if node.stop or maximum == minimum:
            return minimum

        if node.info.name == "Module" and attrs[0] == "body":
            # The module still has 20 statements on average.
            stop_probability = 1 / 21
        else:
            stop_probability = min(0.30 + 0.03 * node.depth(), 0.60)
        # Draw the number of additions before the first stop.
        extra = int(log1p(-self.rand.random()) / log1p(-stop_probability))
        length = minimum + extra
        return length if maximum is None else min(length, maximum)

    def attr_length_bounds(
        self, node: NodeRef, attr_name: str, context: Context
    ) -> tuple[int, int | None]:
        owner = node.node
        kind = node.info.name
        default = 1 if attr_name in ("body", "generators") else 0
        minimum = _minimum_list_lengths.get((kind, attr_name), default)
        if context.pending_captures:
            # Mapping **rest can bind one name. Class patterns need a
            # keyword slot only if there are no positional subpatterns.
            if kind == "MatchSequence" and attr_name == "patterns":
                minimum = 1
            elif kind == "MatchMapping" and attr_name == "patterns":
                minimum = int(len(context.pending_captures) > 1)
            elif kind == "MatchClass" and attr_name == "kwd_attrs":
                minimum = int(not node.lengths["patterns"])
        if isinstance(owner, ast.arguments) and attr_name == "defaults":
            return minimum, len(owner.posonlyargs) + len(owner.args)
        if (
            isinstance(owner, ast.JoinedStr)
            and attr_name == "values"
            and _is_format_spec(node)
            and context.fstring_format_depth > f_string_format_limit
        ):
            return minimum, 1
        if kind in ("Try", "TryStar"):
            if attr_name == "handlers" and not getattr(owner, "finalbody", ()):
                minimum = 1
            elif attr_name == "orelse" and not getattr(owner, "handlers", ()):
                return minimum, 0
            elif (
                attr_name == "finalbody"
                and kind == "Try"
                and _blocks.length_max(node, "handlers", context) == 0
            ):
                # With no room for an except handler, finally is mandatory.
                minimum = 1
        return minimum, _blocks.length_max(node, attr_name, context)
