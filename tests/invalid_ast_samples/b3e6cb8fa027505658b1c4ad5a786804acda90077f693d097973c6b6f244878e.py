from ast import Add
from ast import BinOp
from ast import Constant
from ast import Match
from ast import match_case
from ast import MatchValue
from ast import Module
from ast import Pass

# The real part is a valid integer but cannot be converted to a double.
value = BinOp(left=Constant(value=1 << 1024), op=Add(), right=Constant(value=1j))
case = match_case(pattern=MatchValue(value=value), guard=None, body=[Pass()])
tree = Module(body=[Match(subject=Constant(value=0), cases=[case])], type_ignores=[])
