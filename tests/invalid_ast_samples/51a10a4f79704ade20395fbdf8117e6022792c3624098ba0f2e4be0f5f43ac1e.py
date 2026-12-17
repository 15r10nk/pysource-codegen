# Before PEP 701 the expression cannot contain the required Unicode escape.
from ast import Constant, Expr, FormattedValue, JoinedStr, Module

field = FormattedValue(value=Constant(value="\ud800"), conversion=-1)
tree = Module(body=[Expr(value=JoinedStr(values=[field]))], type_ignores=[])
