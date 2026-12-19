import ast
from ast import TypeVar  # noqa: F401 - requires type-parameter AST nodes

tree = ast.parse('type A[T, U] = tuple[T, U]')
tree.body[0].type_params[1].name = "T"
