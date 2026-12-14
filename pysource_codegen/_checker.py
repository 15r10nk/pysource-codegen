import ast

from pysource_codegen._codegen_rules import StdGenerator
from pysource_codegen._generator import Invalid
from pysource_codegen._generator import NodeRef
from pysource_codegen._generator import Placement
from pysource_codegen._utils import equal_ast


class _InvalidTree(Exception):
    pass


class AstChecker(StdGenerator):
    replay_names = True

    def check(self, tree: ast.AST, print=lambda *a: None) -> bool:
        if not self._has_required_runtime_fields(tree):
            return False
        self.target = tree
        try:
            new_tree = self.generate(type(tree).__name__)
        except (_InvalidTree, AttributeError, IndexError, Invalid):
            return False
        return equal_ast(tree, new_tree, print)

    def _has_required_runtime_fields(self, tree: ast.AST) -> bool:
        for node in ast.walk(tree):
            if isinstance(node, ast.keyword) and "arg" not in node.__dict__:
                return False
        return True

    @property
    def rand(self):
        assert False

    def _planned_match_case_names(self, node):
        target_case = node.relocate(self.target).node
        return self._pattern_bound_names(target_case.pattern)

    def _choose_match_names(self, node, attr, index, remaining, minimum, maximum):
        target = node.relocate(self.target).node
        value = getattr(target, attr)
        if index is not None:
            value = value[index]
        if attr in ("name", "rest"):
            return frozenset() if value is None else frozenset({value})
        return self._pattern_bound_names(value)

    def generate_UnionNodeType(
        self, place, parent_node, info, ast_type_name, depth, stop, context
    ):
        target = parent_node.relocate(self.target).node
        chosen = type(target).__name__
        # Validate the known choice using the same grammar and rules as generation.
        if (
            chosen not in info.options
            or self.child_probability(parent_node, ast_type_name, chosen, context) <= 0
        ):
            raise _InvalidTree()

        self.generate_impl(place, parent_node, chosen, depth, context)

    def attr_length_provider(self, parent_node: NodeRef, context=None):
        target_parent = parent_node.relocate(self.target)
        node_type = type(target_parent.node).__name__
        same_length = self.same_length()
        lengths: dict = {}

        def attr_length(attr_name, stop):
            if attr_name in lengths:
                return lengths[attr_name]
            # Enforce same_length: linked attrs must have the same count
            if node_type in same_length:
                attrs = same_length[node_type]
                if attr_name in attrs[1:]:
                    length = attr_length(attrs[0], stop)
                    lengths[attr_name] = length
                    return length
            length = len(getattr(target_parent.node, attr_name))
            minimum, maximum = self.attr_length_bounds(parent_node, attr_name, context)
            if length < minimum or (maximum is not None and length > maximum):
                raise _InvalidTree()
            lengths[attr_name] = length
            return length

        return attr_length

    def _should_place_none(self, child_parent_node, quantity, new_node, context=None):
        if "?" not in quantity:
            return False
        target_is_none = child_parent_node.relocate(self.target).node is None
        placement = Placement.NONE if target_is_none else Placement.CHILD
        if placement not in self.allowed_placements(
            child_parent_node, quantity, context
        ):
            raise _InvalidTree()
        return target_is_none

    def generate_BuiltinNodeType(
        self, place, parent_node, info, ast_type_name, depth, stop, context
    ):
        target_node = parent_node.relocate(self.target)
        # Optional None values are handled by _should_place_none before replay.
        # A constant may itself be None; the other builtin kinds require values.
        if (
            info.kind in ("identifier", "string")
            and not isinstance(target_node.node, str)
        ) or (info.kind == "int" and not isinstance(target_node.node, int)):
            raise _InvalidTree()
        choices = self.builtin_choices(parent_node, context)
        if choices is not None and target_node.node not in choices:
            raise _InvalidTree()
        values = self.builtin_values(parent_node, context)
        if values is not None and not values.accepts(target_node.node):
            raise _InvalidTree()
        place(target_node.node)
