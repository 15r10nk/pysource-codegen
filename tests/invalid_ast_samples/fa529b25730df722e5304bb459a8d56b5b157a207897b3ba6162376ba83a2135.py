import ast

tree = ast.parse('from .__future__ import annotations')
tree.body[0].is_lazy = 1
