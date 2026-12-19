import ast
from ast import Interpolation  # noqa: F401 - requires template AST nodes

tree = ast.parse('t"{x}"')
node = tree.body[0].value.values[0]
node.str = "x!r"
