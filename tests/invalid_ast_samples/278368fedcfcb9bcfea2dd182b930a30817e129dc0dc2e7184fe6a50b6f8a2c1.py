import ast
from ast import MatchStar  # noqa: F401

tree = ast.parse("match subject:\n case [*a, b]: pass")
tree.body[0].cases[0].pattern.patterns[1] = MatchStar(name="b")
