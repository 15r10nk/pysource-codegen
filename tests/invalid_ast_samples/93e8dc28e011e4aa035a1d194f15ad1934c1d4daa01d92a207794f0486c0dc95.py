import ast
from ast import MatchMapping

tree = ast.parse("match x:\n    case {1 + 2j: _}: pass")
key = tree.body[0].cases[0].pattern.keys[0]
key.right = ast.UnaryOp(op=ast.USub(), operand=key.right)
