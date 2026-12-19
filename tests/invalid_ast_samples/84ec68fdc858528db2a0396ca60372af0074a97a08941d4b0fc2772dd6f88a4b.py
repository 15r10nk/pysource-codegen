import ast
from ast import ParamSpec  # noqa: F401 - skip when this AST node is unavailable

tree = ast.parse('def f[**P](): pass')
tree.body[0].type_params[0].name = "__debug__"
