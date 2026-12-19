from ast import Constant
from ast import Expr
from ast import Module

tree = Module(body=[Expr(value=Constant(value=(1, 2)))], type_ignores=[])
