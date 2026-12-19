import ast
from ast import TypeVar

if "default_value" not in TypeVar._fields:
    raise ImportError("Type-parameter defaults require Python 3.13+")

tree = ast.parse('type A[T=int, U=str] = tuple[T, U]')
tree.body[0].type_params[1].default_value = None
