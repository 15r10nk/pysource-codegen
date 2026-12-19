import ast
from ast import Interpolation  # noqa: F401 - requires template AST nodes

tree = ast.parse('t"{x + 1!r:>10}"')
tree.body[0].value.values[0].str = None
