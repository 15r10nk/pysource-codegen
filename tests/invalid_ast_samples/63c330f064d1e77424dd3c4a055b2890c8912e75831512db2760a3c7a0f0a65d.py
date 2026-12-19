from ast import And
from ast import BoolOp
from ast import Constant
from ast import MatchMapping
from ast import parse

tree = parse("match subject:\n    case {0: _}:\n        pass")
tree.body[0].cases[0].pattern.keys = [
    BoolOp(op=And(), values=[Constant(value=0), Constant(value=1)])
]
assert isinstance(tree.body[0].cases[0].pattern, MatchMapping)
