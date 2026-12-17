from __future__ import annotations

import ast
import sys

from pysource_codegen._codegen_rules import StdGenerator
from pysource_codegen._generator import Context
from pysource_codegen._generator import GeneratedValue
from pysource_codegen._generator import Invalid
from pysource_codegen._generator import NodeRef
from pysource_codegen._generator import Placement
from pysource_codegen._utils import equal_ast
from pysource_codegen.types import BuiltinNodeType
from pysource_codegen.types import Field


class AstChecker(StdGenerator):
    replay_names = True

    def check(self, tree: ast.AST, print=lambda *a: None) -> bool:
        try:
            new_tree = self.generate(type(tree).__name__, target=tree)
        except (Invalid, AttributeError, IndexError):
            return False
        return equal_ast(tree, new_tree, print)

    @property
    def rand(self):
        assert False

    def context_before(
        self, context: Context, child: NodeRef, field: Field
    ) -> Context:
        # Follow the same edge in the input once, including for deferred bodies.
        assert child.parent is not None
        value = getattr(child.parent.target, child.position[1])
        index = child.parent_attr_index
        child.target = value if index is None else value[index]
        return super().context_before(context, child, field)

    def _planned_match_case_names(self, node: NodeRef) -> frozenset[str]:
        if sys.version_info < (3, 10) or not isinstance(node.target, ast.match_case):
            raise Invalid
        # Record the requested names once per case. The shared allocation
        # rules reject duplicates and require every OR arm to bind all names.
        self._captures: dict[ast.AST, frozenset[str]] = {}
        return self._collect_captures(node.target.pattern)

    def _collect_captures(self, pattern: ast.AST) -> frozenset[str]:
        if sys.version_info < (3, 10):
            raise Invalid
        names: set[str] = set()
        name = None
        if isinstance(pattern, (ast.MatchAs, ast.MatchStar)):
            name = pattern.name
        elif isinstance(pattern, ast.MatchMapping):
            name = pattern.rest
        if name is not None:
            if not isinstance(name, str):
                raise Invalid
            names.add(name)
        for child in ast.iter_child_nodes(pattern):
            if isinstance(child, ast.pattern):
                names.update(self._collect_captures(child))
        captures = frozenset(names)
        self._captures[pattern] = captures
        return captures

    def _choose_match_names(
        self,
        child: NodeRef,
        remaining: set[str],
        minimum: int,
        maximum: int,
    ) -> frozenset[str]:
        value = child.target
        if value is None:
            return frozenset()
        if isinstance(value, str):
            return frozenset({value})
        if not isinstance(value, ast.AST) or value not in self._captures:
            raise Invalid
        return self._captures[value]

    def choose_child_type(self, child, info, stop, context):
        chosen = type(child.target).__name__
        # Validate the known choice using the same grammar and rules as generation.
        allowed = self.allowed_child_types(child, info.name, context)
        if chosen not in info.options or not self.child_allowed(
            child, allowed, chosen, context
        ):
            raise Invalid

        return chosen

    def choose_list_length(
        self,
        node: NodeRef,
        attrs: tuple[str, ...],
        context: Context,
        minimum: int,
        maximum: int | None,
    ) -> int:
        length = None
        for attr in attrs:
            values = getattr(node.target, attr)
            if not isinstance(values, list):
                raise Invalid("Expected an AST list field")
            if length is not None and len(values) != length:
                raise Invalid("Linked fields must have the same length")
            length = len(values)
        assert length is not None
        return length

    def choose_placement(self, child: NodeRef, context: Context) -> Placement:
        placement = Placement.NONE if child.target is None else Placement.CHILD
        if placement not in self.allowed_placements(child, context):
            raise Invalid
        return placement

    def choose_builtin(
        self, child: NodeRef, info: BuiltinNodeType, context: Context
    ) -> GeneratedValue:
        target_value = child.target
        # Optional None values are handled by choose_placement before replay.
        # A constant may itself be None; the other builtin kinds require values.
        if (
            info.kind in ("identifier", "string")
            and not isinstance(target_value, str)
        ) or (info.kind == "int" and not isinstance(target_value, int)):
            raise Invalid
        values = self.builtin_values(child, context)
        if values is not None and not values.accepts(target_value):
            raise Invalid
        return target_value
