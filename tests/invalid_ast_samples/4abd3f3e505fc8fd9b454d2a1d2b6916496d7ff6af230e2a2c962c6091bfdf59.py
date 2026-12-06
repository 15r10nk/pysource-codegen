import ast
from ast import MatchClass  # noqa: F401 - skip when this AST node is unavailable

tree = ast.parse('match value:\n    case C(x=target):\n        pass')
tree.body[0].cases[0].pattern.kwd_attrs[0] = "__debug__"
