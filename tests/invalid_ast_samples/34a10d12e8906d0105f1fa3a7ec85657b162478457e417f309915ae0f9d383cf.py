import ast
from ast import TypeVar

if "default_value" not in TypeVar._fields:
    raise ImportError("Type-parameter defaults require Python 3.13+")

tree = ast.parse('def f[*Ts=*tuple[int], *Us=*tuple[str]](): pass')
tree.body[0].type_params[1].default_value = None
