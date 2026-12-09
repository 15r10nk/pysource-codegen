import ast
from ast import TypeVar  # noqa: F401 - requires type-parameter AST nodes

tree = ast.parse('class C[T, U]: pass')
tree.body[0].type_params[1].name = "T"
