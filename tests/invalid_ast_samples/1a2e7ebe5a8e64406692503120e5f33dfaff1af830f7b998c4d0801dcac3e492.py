import ast
from ast import Interpolation  # noqa: F401 - requires template AST nodes

tree = ast.parse('t"{old}"')
tree.body[0].value.values[0].value = ast.Name(id="current", ctx=ast.Load())
tree.body[0].value.values[0].str = None
