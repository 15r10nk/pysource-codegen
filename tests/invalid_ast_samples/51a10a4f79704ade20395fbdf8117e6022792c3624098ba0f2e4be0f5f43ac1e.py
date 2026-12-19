# Before PEP 701 the expression cannot contain the required Unicode escape.
from ast import Constant
from ast import Expr
from ast import FormattedValue
from ast import JoinedStr
from ast import Module

field = FormattedValue(value=Constant(value="\ud800"), conversion=-1)
tree = Module(body=[Expr(value=JoinedStr(values=[field]))], type_ignores=[])
