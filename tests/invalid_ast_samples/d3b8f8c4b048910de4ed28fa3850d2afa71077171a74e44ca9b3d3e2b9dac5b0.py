from ast import Expr
from ast import Module

# A required expression cannot be None.
tree = Module(body=[Expr(value=None)], type_ignores=[])
