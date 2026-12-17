from __future__ import annotations

import ast

from pysource_codegen._codegen_rules import StdGenerator
from pysource_codegen._generator import Context
from pysource_codegen._generator import Invalid
from pysource_codegen._generator import NodeRef
from pysource_codegen._generator import Placement
from pysource_codegen._utils import equal_ast


class _InvalidTree(Exception):
    pass


class AstChecker(StdGenerator):
    replay_names = True

    def check(self, tree: ast.AST, print=lambda *a: None) -> bool:
        try:
            new_tree = self.generate(type(tree).__name__, target=tree)
        except (_InvalidTree, AttributeError, IndexError, Invalid):
            return False
        return equal_ast(tree, new_tree, print)

    @property
    def rand(self):
        assert False

    def context_before(self, context: Context, child: NodeRef) -> Context:
        # Follow the same edge in the input once, including for deferred bodies.
        assert child.parent is not None
        value = getattr(child.parent.target, child.position[1])
        index = child.parent_attr_index
        child.target = value if index is None else value[index]
        return super().context_before(context, child)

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
            raise _InvalidTree()

        return chosen

    def choose_list_length(
        self,
        node: NodeRef,
        attr: str,
        context: Context,
        stop: bool,
        minimum: int,
        maximum: int | None,
    ) -> int:
        return len(getattr(node.target, attr))

    def _should_place_none(self, child: NodeRef, context: Context) -> bool:
        target_is_none = child.target is None
        placement = Placement.NONE if target_is_none else Placement.CHILD
        if placement not in self.allowed_placements(child, context):
            raise _InvalidTree()
        return target_is_none

    def generate_BuiltinNodeType(self, child, info, context):
        target_value = child.target
        # Optional None values are handled by _should_place_none before replay.
        # A constant may itself be None; the other builtin kinds require values.
        if (
            info.kind in ("identifier", "string")
            and not isinstance(target_value, str)
        ) or (info.kind == "int" and not isinstance(target_value, int)):
            raise _InvalidTree()
        values = self.builtin_values(child, context)
        if values is not None and not values.accepts(target_value):
            raise _InvalidTree()
        child.place(target_value)
