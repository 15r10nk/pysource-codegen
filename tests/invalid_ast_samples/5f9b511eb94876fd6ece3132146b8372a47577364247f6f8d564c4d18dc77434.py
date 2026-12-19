import ast
from ast import MatchValue

tree = ast.parse("match subject:\n case 0: pass")
tree.body[0].cases[0].pattern = MatchValue(value=ast.Constant(value=False))
