from ast import Expr
from ast import Module
from ast import Pass

# A statement cannot occupy an expression field.
tree = Module(body=[Expr(value=Pass())], type_ignores=[])
