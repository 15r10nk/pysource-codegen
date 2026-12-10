import ast
from ast import MatchSingleton

tree = ast.parse("match subject:\n case 0: pass")
tree.body[0].cases[0].pattern = MatchSingleton(value='text')
