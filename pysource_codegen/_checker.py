from __future__ import annotations

import ast
import sys

from pysource_codegen._codegen_rules import StdGenerator
from pysource_codegen._generator import Context
from pysource_codegen._generator import Invalid
from pysource_codegen._generator import NodeRef
from pysource_codegen._generator import Placement
from pysource_codegen._utils import equal_ast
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

    def _planned_match_case_names(self, node):
        return self._pattern_bound_names(node.target.pattern)

    def _choose_match_names(self, node, attr, index, remaining, minimum, maximum):
        value = getattr(node.target, attr)
        if index is not None:
            value = value[index]
        if attr in ("name", "rest"):
            return frozenset() if value is None else frozenset({value})
        return self._pattern_bound_names(value)

    def choose_child_type(self, child, info, stop, context):
        chosen = type(child.target).__name__
        # Validate the known choice using the same grammar and rules as generation.
        if (
            chosen not in info.options
            or not self.child_allowed(child, info.name, chosen, context)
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

    def generate_BuiltinNodeType(self, child, info, context):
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
        child.place(target_value)
