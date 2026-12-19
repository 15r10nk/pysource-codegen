import ast
from ast import MatchClass  # noqa: F401

tree = ast.parse("match subject:\n case C(x=a, y=b): pass")
tree.body[0].cases[0].pattern.kwd_attrs[1] = "x"
