import ast
from ast import TypeVar  # noqa: F401 - requires type-parameter AST nodes

tree = ast.parse('def f[T, U, V](): pass')
tree.body[0].type_params[2].name = "T"
