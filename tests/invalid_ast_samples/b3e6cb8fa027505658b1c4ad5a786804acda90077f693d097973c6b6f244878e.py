from ast import Add, BinOp, Constant, Match, MatchValue, Module, Pass, match_case

# The real part is a valid integer but cannot be converted to a double.
value = BinOp(left=Constant(value=1 << 1024), op=Add(), right=Constant(value=1j))
case = match_case(pattern=MatchValue(value=value), guard=None, body=[Pass()])
tree = Module(body=[Match(subject=Constant(value=0), cases=[case])], type_ignores=[])
