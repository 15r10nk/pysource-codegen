from ast import Constant, Expr, Module

tree = Module(body=[Expr(value=Constant(value=-0.0))], type_ignores=[])
