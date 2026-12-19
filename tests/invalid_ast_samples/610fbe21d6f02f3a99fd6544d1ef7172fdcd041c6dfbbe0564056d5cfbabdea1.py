from ast import Constant, Expr, Module

tree = Module(body=[Expr(value=Constant(value=-1))], type_ignores=[])
