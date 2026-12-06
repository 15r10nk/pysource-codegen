import ast
from ast import MatchStar  # noqa: F401 - skip when this AST node is unavailable

tree = ast.parse('match value:\n    case [*x]:\n        pass')
tree.body[0].cases[0].pattern.patterns[0].name = "__debug__"
