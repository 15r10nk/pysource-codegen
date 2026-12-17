from ast import Constant, Expr, Module

tree = Module(body=[Expr(value=Constant(value=(1, 2)))], type_ignores=[])
